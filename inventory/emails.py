from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string


def send_invitation_email(invitation, invite_url):
    context = {"invitation": invitation, "invite_url": invite_url}
    message = EmailMultiAlternatives(
        subject="Join your LabStock workspace",
        body=render_to_string("emails/staff_invitation.txt", context),
        to=[invitation.email],
        headers={"Resend-Idempotency-Key": f"labstock-invitation/{invitation.token_digest}"},
    )
    message.attach_alternative(
        render_to_string("emails/staff_invitation.html", context), "text/html"
    )
    return message.send() == 1
