from datetime import timedelta
from email import policy
from email.parser import BytesParser
from io import StringIO
from smtplib import SMTPException
from unittest.mock import ANY, call, patch
from urllib.parse import urlsplit

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core import mail
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client, TestCase, override_settings
from django.urls import resolve, reverse
from django.utils import timezone

from .models import Item, Location, Membership, Organization, StaffInvitation, Supplier


@override_settings(
    PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"],
    RESEND_EMAIL_ENABLED=False,
)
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
        self.assertEqual(
            response["Referrer-Policy"],
            "same-origin" if settings.RESEND_EMAIL_ENABLED else "no-referrer",
        )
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

    @override_settings(
        RESEND_EMAIL_ENABLED=True,
        DEFAULT_FROM_EMAIL="LabStock <invitations@example.com>",
        EMAIL_BACKEND="django.core.mail.backends.smtp.EmailBackend",
        EMAIL_HOST="smtp.resend.com",
        EMAIL_PORT=587,
        EMAIL_HOST_USER="resend",
        EMAIL_HOST_PASSWORD="test-only-key",
        EMAIL_USE_TLS=True,
        EMAIL_TIMEOUT=8,
    )
    @patch("django.core.mail.backends.smtp.smtplib.SMTP")
    def test_invitation_email_uses_resend_and_does_not_send_twice(self, smtp_class):
        sender = Client(enforce_csrf_checks=True)
        sender.force_login(self.admin)
        create_url = reverse("staff_invite")
        form = sender.get(create_url, secure=True)
        page = sender.post(create_url, {
            "email": "new-tech@example.com", "role": Membership.Role.TECHNICIAN,
            "csrfmiddlewaretoken": str(form.context["csrf_token"]),
        }, secure=True, HTTP_ORIGIN="https://testserver")
        self.assertContains(page, "Email invitation")
        self.assertEqual(page["Referrer-Policy"], "same-origin")
        invitation = StaffInvitation.objects.get()
        url = reverse("staff_email_invite", args=[invitation.pk])
        data = {
            "token": page.context["invite_token"],
            "csrfmiddlewaretoken": str(page.context["csrf_token"]),
        }
        self.assertContains(
            sender.post(url, data, secure=True, HTTP_ORIGIN="https://testserver"),
            "Invitation email sent to new-tech@example.com.",
        )
        sender.post(url, data, secure=True, HTTP_ORIGIN="https://testserver")
        smtp_class.assert_called_once_with("smtp.resend.com", 587, timeout=8, local_hostname=ANY)
        smtp = smtp_class.return_value
        smtp.assert_has_calls([call.starttls(context=ANY), call.login("resend", "test-only-key")])
        smtp.sendmail.assert_called_once()
        envelope_sender, recipients, raw_message = smtp.sendmail.call_args.args
        self.assertEqual(envelope_sender, "LabStock <invitations@example.com>")
        self.assertEqual(recipients, ["new-tech@example.com"])
        message = BytesParser(policy=policy.default).parsebytes(raw_message)
        self.assertEqual(message["From"].addresses[0].addr_spec, "invitations@example.com")
        self.assertIn(page.context["invite_url"], message.get_body(preferencelist=("plain",)).get_content())
        self.assertEqual(
            message["Resend-Idempotency-Key"], f"labstock-invitation/{invitation.token_digest}"
        )
        invitation.refresh_from_db()
        self.assertIsNotNone(invitation.email_sent_at)

    @override_settings(RESEND_EMAIL_ENABLED=True, DEFAULT_FROM_EMAIL="invitations@example.com")
    def test_failed_invitation_email_can_retry_the_same_link(self):
        path = self.create_invitation("new-tech@example.com")
        invitation = StaffInvitation.objects.get()
        url = reverse("staff_email_invite", args=[invitation.pk])
        data = {"token": resolve(path).kwargs["token"]}
        with patch("inventory.workspace_views.send_invitation_email", side_effect=SMTPException):
            with self.assertLogs("inventory.workspace_views", "WARNING"):
                failed = self.client.post(url, data)
        self.assertContains(failed, "The email could not be sent.")
        self.assertEqual(urlsplit(failed.context["invite_url"]).path, path)
        self.assertIsNone(StaffInvitation.objects.get().email_sent_at)
        self.assertContains(self.client.post(url, data), "Invitation email sent")
        self.assertEqual(len(mail.outbox), 1)

    def test_email_requires_resend_and_an_open_invitation_in_the_active_workspace(self):
        path = self.create_invitation("new-tech@example.com")
        invitation = StaffInvitation.objects.get()
        url = reverse("staff_email_invite", args=[invitation.pk])
        data = {"token": resolve(path).kwargs["token"]}
        self.assertEqual(self.client.post(url, data).status_code, 403)

        other_admin = self.create_member(self.other, "other-admin", Membership.Role.ADMIN)
        with override_settings(RESEND_EMAIL_ENABLED=True):
            self.client.force_login(other_admin)
            self.assertEqual(self.client.post(url, data).status_code, 404)
            self.client.force_login(self.admin)
            self.assertEqual(self.client.post(url, {"token": "invalid"}).status_code, 404)
            self.client.post(reverse("staff_revoke_invite", args=[invitation.pk]))
            self.assertRedirects(self.client.post(url, data), reverse("settings"))
        self.assertFalse(mail.outbox)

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
