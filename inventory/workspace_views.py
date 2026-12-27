import hashlib
import logging
import secrets
from datetime import timedelta

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model, login
from django.contrib.auth.decorators import login_required
from django.db import IntegrityError, transaction
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST

from .emails import send_invitation_email
from .forms import InvitedAccountForm, MembershipForm, StaffInvitationForm, WorkspaceSettingsForm
from .models import Membership, Organization, StaffInvitation, StockMovement
from .views import _require_org

logger = logging.getLogger(__name__)


def _token_digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def _is_workspace_admin(request):
    return request.membership and request.membership.can_administer


def _lock_workspace_as_admin(request):
    organization = Organization.objects.select_for_update().get(pk=request.organization.pk)
    return organization.memberships.filter(
        user=request.user, role=Membership.Role.ADMIN, is_active=True
    ).exists()


def _invitation_page(request, context=None, *, status=200):
    response = render(request, "registration/accept_invitation.html", context, status=status)
    # Preserve same-origin form submissions without sending the token URL to other sites.
    response["Referrer-Policy"] = "same-origin"
    return response


def _invitation_link_page(request, invitation, token, invite_url):
    can_email = settings.RESEND_EMAIL_ENABLED and invitation.is_open and not invitation.email_sent_at
    response = render(request, "inventory/invitation_link.html", {
        "invitation": invitation,
        "invite_token": token,
        "invite_url": invite_url,
        "can_email": can_email,
    })
    response["Referrer-Policy"] = "same-origin" if can_email else "no-referrer"
    return response


@login_required
@require_http_methods(["GET", "POST"])
def settings_view(request):
    organization = _require_org(request)
    if request.method == "POST":
        with transaction.atomic():
            organization = Organization.objects.select_for_update().get(pk=organization.pk)
            membership = organization.memberships.filter(user=request.user, is_active=True).first()
            if membership is None or not membership.can_manage:
                return HttpResponseForbidden("Workspace management access is required.")
            form = WorkspaceSettingsForm(organization, membership.can_administer, request.POST)
            if form.is_valid():
                Organization.objects.filter(pk=organization.pk).update(**form.cleaned_data)
                messages.success(request, "Workspace settings saved.")
                return redirect("settings")
    else:
        form = WorkspaceSettingsForm(
            organization, request.membership.can_administer
        ) if request.membership.can_manage else None

    return render(request, "inventory/settings.html", {
        "form": form,
        "memberships": organization.memberships.select_related("user"),
        "user_memberships": request.user.memberships.filter(is_active=True).select_related("organization"),
        "pending_invitations": organization.staff_invitations.filter(
            closed_at__isnull=True, expires_at__gt=timezone.now()
        ).order_by("expires_at") if _is_workspace_admin(request) else (),
        "recent_audit": StockMovement.objects.filter(organization=organization)
        .select_related("item", "performed_by")[:25],
    })


@login_required
@require_http_methods(["GET", "POST"])
def staff_edit(request, pk):
    organization = _require_org(request)
    if not _is_workspace_admin(request):
        return HttpResponseForbidden("Workspace administrator access is required.")

    member = get_object_or_404(organization.memberships.select_related("user"), pk=pk)
    if request.method == "POST":
        with transaction.atomic():
            if not _lock_workspace_as_admin(request):
                return HttpResponseForbidden("Workspace administrator access is required.")
            member.refresh_from_db()
            was_admin = member.is_active and member.user.is_active and member.can_administer
            form = MembershipForm(request.POST, instance=member)
            if form.is_valid():
                keeps_admin_access = member.is_active and member.can_administer
                if was_admin and not keeps_admin_access and not organization.memberships.filter(
                    role=Membership.Role.ADMIN, is_active=True, user__is_active=True
                ).exclude(pk=member.pk).exists():
                    form.add_error(None, "Keep at least one active workspace administrator.")
                else:
                    form.save()
                    messages.success(request, "Workspace access updated.")
                    return redirect("settings")
    else:
        form = MembershipForm(instance=member)
    return render(request, "inventory/workspace_form.html", {
        "form": form,
        "heading": f"Edit access for {member.user.get_username()}",
        "submit_label": "Save access",
        "back_url": reverse("settings"),
    })


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def staff_invite(request):
    organization = _require_org(request)
    if not _is_workspace_admin(request):
        return HttpResponseForbidden("Workspace administrator access is required.")

    form = StaffInvitationForm(request.POST if request.method == "POST" else None, initial={
        "role": Membership.Role.TECHNICIAN,
    })
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            if not _lock_workspace_as_admin(request):
                return HttpResponseForbidden("Workspace administrator access is required.")
            invitation = form.save(commit=False)
            now = timezone.now()
            organization.staff_invitations.filter(
                email__iexact=invitation.email, closed_at__isnull=True
            ).update(closed_at=now)
            token = secrets.token_urlsafe(32)
            invitation.organization = organization
            invitation.token_digest = _token_digest(token)
            invitation.expires_at = now + timedelta(days=7)
            invitation.save()
        invite_url = request.build_absolute_uri(reverse("accept_invitation", args=[token]))
        return _invitation_link_page(request, invitation, token, invite_url)

    return render(request, "inventory/workspace_form.html", {
        "form": form,
        "heading": "Invite a team member",
        "submit_label": "Create invitation link",
        "back_url": reverse("settings"),
    })


@login_required
@never_cache
@require_POST
def staff_email_invite(request, pk):
    organization = _require_org(request)
    if not _is_workspace_admin(request):
        return HttpResponseForbidden("Workspace administrator access is required.")
    if not settings.RESEND_EMAIL_ENABLED:
        return HttpResponseForbidden("Invitation email is unavailable.")

    token = request.POST.get("token", "")
    with transaction.atomic():
        invitation = get_object_or_404(
            organization.staff_invitations.select_for_update(),
            pk=pk,
            token_digest=_token_digest(token),
        )
        if not invitation.is_open:
            messages.error(request, "This invitation is closed or has expired.")
            return redirect("settings")

        invite_url = request.build_absolute_uri(reverse("accept_invitation", args=[token]))
        if invitation.email_sent_at is None:
            try:
                sent = send_invitation_email(invitation, invite_url)
            except (OSError, ValueError) as exc:
                logger.warning("Invitation %s email failed (%s).", invitation.pk, type(exc).__name__)
                sent = False

            if sent:
                invitation.email_sent_at = timezone.now()
                invitation.save(update_fields=["email_sent_at"])
            else:
                messages.error(request, "The email could not be sent. Try again or share the link directly.")

    return _invitation_link_page(request, invitation, token, invite_url)


@login_required
@require_POST
@transaction.atomic
def staff_revoke_invite(request, pk):
    organization = _require_org(request)
    if not _is_workspace_admin(request) or not _lock_workspace_as_admin(request):
        return HttpResponseForbidden("Workspace administrator access is required.")

    invitation = get_object_or_404(organization.staff_invitations, pk=pk)
    if invitation.is_open:
        invitation.closed_at = timezone.now()
        invitation.save(update_fields=["closed_at"])
    messages.success(request, "Invitation closed.")
    return redirect("settings")


@never_cache
@require_http_methods(["GET", "POST"])
def accept_invitation(request, token):
    invitation = StaffInvitation.objects.filter(
        token_digest=_token_digest(token)
    ).select_related("organization").first()
    if invitation is None or not invitation.is_open:
        return _invitation_page(request, status=410)

    user = request.user
    form = None
    email_matches = user.is_authenticated and user.email.casefold() == invitation.email.casefold()
    email_registered = not user.is_authenticated and get_user_model().objects.filter(
        email__iexact=invitation.email
    ).exists()
    if not user.is_authenticated and not email_registered:
        form = InvitedAccountForm(request.POST if request.method == "POST" else None)
        form.instance.email = invitation.email

    if request.method == "POST" and (email_matches or (form is not None and form.is_valid())):
        with transaction.atomic():
            Organization.objects.select_for_update().get(pk=invitation.organization_id)
            invitation.refresh_from_db()
            if not invitation.is_open:
                return _invitation_page(request, status=410)
            if form is not None:
                if get_user_model().objects.filter(email__iexact=invitation.email).exists():
                    return _invitation_page(request, {"invitation": invitation})
                try:
                    with transaction.atomic():
                        user = form.save()
                except IntegrityError:
                    if not get_user_model().objects.filter(username=form.cleaned_data["username"]).exists():
                        raise
                    form.add_error("username", "This username is already in use.")
            if form is None or not form.errors:
                member, _ = Membership.objects.get_or_create(
                    organization_id=invitation.organization_id, user=user,
                    defaults={"role": invitation.role},
                )
                if not member.is_active:
                    return _invitation_page(request, {
                        "invitation": invitation, "access_inactive": True,
                    }, status=403)
                invitation.closed_at = timezone.now()
                invitation.save(update_fields=["closed_at"])
        if form is None or not form.errors:
            if not request.user.is_authenticated:
                login(request, user)
            request.session["active_organization_id"] = invitation.organization_id
            return redirect("dashboard")

    return _invitation_page(request, {
        "invitation": invitation,
        "form": form,
        "email_matches": email_matches,
    }, status=403 if request.method == "POST" and user.is_authenticated and not email_matches else 200)
