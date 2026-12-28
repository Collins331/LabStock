import logging

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.mail import EmailMessage, EmailMultiAlternatives
from django.core.validators import validate_email
from django.db import transaction
from django.template.loader import render_to_string
from django.utils import timezone

from .models import ContactInquiry

logger = logging.getLogger(__name__)


def send_contact_inquiry_email(inquiry_id):
    recipient = settings.LABSTOCK_INQUIRY_EMAIL
    if not settings.RESEND_EMAIL_ENABLED or not recipient:
        return False

    try:
        validate_email(recipient)
    except ValidationError:
        logger.warning("LABSTOCK_INQUIRY_EMAIL is not a valid email address.")
        return False

    with transaction.atomic():
        inquiry = ContactInquiry.objects.select_for_update().filter(pk=inquiry_id).first()
        if inquiry is None:
            return False
        if inquiry.email_sent_at is not None:
            return True

        message = EmailMessage(
            subject="New inquiry from the LabStock website",
            body=render_to_string("emails/contact_inquiry.txt", {"inquiry": inquiry}),
            to=[recipient],
            reply_to=[inquiry.email],
            headers={
                "Resend-Idempotency-Key": f"labstock-inquiry/{inquiry.pk}/{inquiry.created_at.isoformat()}",
            },
        )
        try:
            if message.send() != 1:
                return False
        except (OSError, ValueError) as error:
            logger.warning("Inquiry %s email failed (%s).", inquiry.pk, type(error).__name__)
            return False

        inquiry.email_sent_at = timezone.now()
        inquiry.save(update_fields=["email_sent_at"])
        return True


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
