from datetime import timedelta
from io import StringIO
from urllib.parse import urlsplit

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .models import Item, Location, Membership, Organization, StaffInvitation, Supplier


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class WorkspaceTests(TestCase):
    def setUp(self):
        self.organization = Organization.objects.create(name="Alpha Lab", slug="alpha")
        self.other = Organization.objects.create(name="Beta Lab", slug="beta")
        self.admin = self.create_member(self.organization, "client-admin", Membership.Role.ADMIN)
        self.admin_membership = self.admin.memberships.get()
        self.client.force_login(self.admin)

    def create_member(self, organization, username, role):
        user = get_user_model().objects.create_user(username, email=f"{username}@example.com")
        Membership.objects.create(organization=organization, user=user, role=role)
        return user

    def create_invitation(self, email, role=Membership.Role.TECHNICIAN):
        response = self.client.post(reverse("staff_invite"), {"email": email, "role": role})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Referrer-Policy"], "no-referrer")
        return urlsplit(response.context["invite_url"]).path

    def test_provisioning_is_retryable_and_never_grants_platform_access(self):
        account = get_user_model().objects.create_user("first-admin")
        arguments = ("First Lab", "--slug", "first-lab", "--admin", account.username)
        for _ in range(2):
            call_command("provision_workspace", *arguments, stdout=StringIO())

        workspace = Organization.objects.get(slug="first-lab")
        self.assertEqual(workspace.memberships.get(user=account).role, Membership.Role.ADMIN)
        self.assertFalse(account.is_staff)
        self.assertFalse(account.is_superuser)
        with self.assertRaises(CommandError):
            call_command("provision_workspace", "Different Lab", "--slug", "first-lab", "--admin", self.admin.username)
        self.assertEqual(workspace.memberships.count(), 1)

    def test_branding_and_warning_settings_follow_workspace_and_role(self):
        url = reverse("settings")
        self.assertRedirects(self.client.post(url, {
            "name": "Alpha Diagnostics", "theme": "blue", "expiry_warning_days": 45,
        }), url)
        dashboard = self.client.get(reverse("dashboard"))
        self.assertContains(dashboard, 'class="theme-blue"')
        self.assertContains(dashboard, "Alpha Diagnostics")
        self.assertContains(dashboard, "Expiry warnings (45 days)")
        self.assertEqual(self.other.theme, Organization.Theme.TEAL)

        storekeeper = self.create_member(self.organization, "storekeeper", Membership.Role.STOREKEEPER)
        self.client.force_login(storekeeper)
        self.assertRedirects(self.client.post(url, {
            "name": "Changed by storekeeper", "theme": "plum", "expiry_warning_days": 50,
        }), url)
        response = self.client.post(url, {"expiry_warning_days": 99999})
        self.assertFormError(response.context["form"], "expiry_warning_days", "Ensure this value is less than or equal to 3650.")
        self.organization.refresh_from_db()
        self.assertEqual(self.organization.name, "Alpha Diagnostics")
        self.assertEqual(self.organization.theme, Organization.Theme.BLUE)
        self.assertEqual(self.organization.expiry_warning_days, 50)

    def test_switching_requires_csrf_and_membership_and_rejects_stale_forms(self):
        switch_url = reverse("switch_org", args=[self.other.pk])
        self.assertEqual(self.client.get(switch_url).status_code, 405)
        self.assertEqual(self.client.post(switch_url).status_code, 403)
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.admin)
        self.assertEqual(csrf_client.post(switch_url).status_code, 403)
        Membership.objects.create(user=self.admin, organization=self.other, role=Membership.Role.ADMIN)
        self.assertRedirects(self.client.post(switch_url), reverse("dashboard"))
        response = self.client.post(reverse("location_create"), {
            "_workspace": self.organization.pk, "name": "Stale location", "is_active": "on",
        })
        self.assertEqual(response.status_code, 409)
        self.assertFalse(Location.objects.exists())

    def test_catalog_supports_first_receipt_and_rejects_cross_workspace_ids(self):
        self.assertRedirects(self.client.post(reverse("location_create"), {
            "name": "Fridge", "is_active": "on",
        }), reverse("location_list"))
        self.assertRedirects(self.client.post(reverse("supplier_create"), {
            "name": "Local Supply", "lead_time_days": 7,
        }), reverse("supplier_list"))
        location = self.organization.locations.get()
        supplier = self.organization.suppliers.get()
        other_location = Location.objects.create(organization=self.other, name="Fridge")
        other_supplier = Supplier.objects.create(organization=self.other, name="External Supply")
        data = {
            "name": "Storage box", "category": Item.Category.CONSUMABLE, "unit": "box",
            "minimum_level": 1, "is_active": "on",
        }
        url = reverse("item_create")
        response = self.client.post(url, {
            **data, "default_location": other_location.pk, "preferred_supplier": other_supplier.pk,
        })
        self.assertEqual(set(response.context["form"].errors), {"default_location", "preferred_supplier"})
        self.assertEqual(self.client.get(reverse("supplier_edit", args=[other_supplier.pk])).status_code, 404)
        self.assertNotContains(self.client.get(reverse("supplier_list")), other_supplier.name)
        self.assertRedirects(self.client.post(url, {
            **data, "default_location": location.pk, "preferred_supplier": supplier.pk,
        }), reverse("item_list"))
        item = self.organization.items.get()
        self.assertEqual(item.preferred_supplier, supplier)
        self.assertEqual(item.default_location, location)
        response = self.client.post(url, data)
        self.assertIn("name", response.context["form"].errors)
        self.assertRedirects(self.client.post(reverse("receive"), {
            "item": item.pk, "location": location.pk, "supplier": supplier.pk, "quantity": 3,
            "lot_number": "A1", "manufacturer_expiry": timezone.localdate() + timedelta(days=30),
            "reason": "Delivery",
        }), reverse("lot_list"))
        self.assertEqual(item.lots.get().supplier, supplier)
        self.assertEqual(item.on_hand_quantity(), 3)

    def test_catalog_and_staff_controls_require_their_respective_roles(self):
        viewer = self.create_member(self.organization, "viewer", Membership.Role.VIEWER)
        self.client.force_login(viewer)
        self.assertEqual(self.client.post(reverse("settings"), {"expiry_warning_days": 10}).status_code, 403)
        self.assertEqual(self.client.get(reverse("item_create")).status_code, 403)
        self.assertEqual(self.client.post(reverse("supplier_create"), {"name": "Test"}).status_code, 403)
        self.assertNotContains(self.client.get(reverse("dashboard")), "Add a stock location")
        storekeeper = self.create_member(self.organization, "storekeeper", Membership.Role.STOREKEEPER)
        self.client.force_login(storekeeper)
        self.assertEqual(self.client.get(reverse("staff_invite")).status_code, 403)
        self.assertEqual(
            self.client.post(reverse("staff_edit", args=[viewer.memberships.get().pk]), {"role": "admin"}).status_code,
            403,
        )

    def test_invitation_creates_workspace_only_account_and_cannot_be_reused(self):
        path = self.create_invitation("new-tech@example.com")
        invitee = Client(enforce_csrf_checks=True)
        page = invitee.get(path, secure=True)
        self.assertContains(page, "Join Alpha Lab")
        self.assertEqual(page["Referrer-Policy"], "same-origin")
        data = {
            "username": "new-tech", "password1": "user-Test-Pass-47", "password2": "user-Test-Pass-47",
            "csrfmiddlewaretoken": str(page.context["csrf_token"]),
        }
        self.assertEqual(invitee.post(path, data, secure=True, HTTP_ORIGIN="null").status_code, 403)
        self.assertRedirects(
            invitee.post(path, data, secure=True, HTTP_REFERER=f"https://testserver{path}"),
            reverse("dashboard"),
        )
        account = get_user_model().objects.get(username="new-tech")
        membership = account.memberships.get()
        self.assertEqual(membership.organization, self.organization)
        self.assertEqual(membership.role, Membership.Role.TECHNICIAN)
        self.assertEqual(account.email, "new-tech@example.com")
        self.assertFalse(account.is_staff)
        self.assertEqual(invitee.get(path, secure=True).status_code, 410)

    def test_existing_account_requires_matching_email_and_keeps_existing_role(self):
        invitee = self.create_member(self.other, "existing", Membership.Role.VIEWER)
        path = self.create_invitation(invitee.email, Membership.Role.STOREKEEPER)
        self.assertEqual(self.client.post(path).status_code, 403)
        signing_up = Client().post(path, {
            "username": "duplicate-account", "password1": "user-Test-Pass-47", "password2": "user-Test-Pass-47",
        })
        self.assertContains(signing_up, "Sign in with the account for existing@example.com")
        self.assertFalse(get_user_model().objects.filter(username="duplicate-account").exists())
        other_client = Client()
        other_client.force_login(invitee)
        self.assertRedirects(other_client.post(path), reverse("dashboard"))
        self.assertEqual(invitee.memberships.get(organization=self.organization).role, Membership.Role.STOREKEEPER)
        duplicate = self.create_invitation(invitee.email, Membership.Role.ADMIN)
        self.assertRedirects(other_client.post(duplicate), reverse("dashboard"))
        self.assertEqual(invitee.memberships.get(organization=self.organization).role, Membership.Role.STOREKEEPER)

    def test_revoked_replaced_and_expired_invitations_are_unavailable(self):
        original = self.create_invitation("new-tech@example.com")
        replacement = self.create_invitation("NEW-TECH@example.com")
        self.assertEqual(Client().get(original).status_code, 410)
        invite = StaffInvitation.objects.get(closed_at__isnull=True)
        self.assertRedirects(self.client.post(reverse("staff_revoke_invite", args=[invite.pk])), reverse("settings"))
        self.assertEqual(Client().get(replacement).status_code, 410)
        expired = self.create_invitation("new-tech@example.com")
        StaffInvitation.objects.filter(closed_at__isnull=True).update(expires_at=timezone.now())
        self.assertEqual(Client().get(expired).status_code, 410)

    def test_last_admin_retains_access_and_other_workspaces_cannot_be_edited(self):
        url = reverse("staff_edit", args=[self.admin_membership.pk])
        response = self.client.post(url, {"role": Membership.Role.VIEWER})
        self.assertContains(response, "Keep at least one active workspace administrator.")
        self.admin_membership.refresh_from_db()
        self.assertTrue(self.admin_membership.is_active)
        self.assertEqual(self.admin_membership.role, Membership.Role.ADMIN)
        other_user = self.create_member(self.other, "other-admin", Membership.Role.ADMIN)
        self.assertEqual(self.client.get(reverse("staff_edit", args=[other_user.memberships.get().pk])).status_code, 404)

    def test_signed_in_user_without_workspace_can_reach_onboarding(self):
        account = get_user_model().objects.create_user("unassigned")
        self.client.force_login(account)
        self.assertContains(self.client.get(reverse("dashboard")), "Join your lab’s workspace")
        self.assertEqual(self.client.get(reverse("item_list")).status_code, 404)

    def test_marketing_page_connects_staff_sign_in_to_the_workspace_dashboard(self):
        self.client.logout()
        self.admin.set_password("test-login-Password-49")
        self.admin.save(update_fields=["password"])
        self.assertRedirects(self.client.post(reverse("login"), {
            "username": self.admin.username, "password": "test-login-Password-49",
        }), reverse("dashboard"))
        landing = self.client.get(reverse("landing"))
        self.assertContains(landing, f'href="{reverse("dashboard")}"')
        self.assertContains(landing, "Open workspace")
