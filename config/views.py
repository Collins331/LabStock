import re
from urllib.parse import quote

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.shortcuts import redirect, render
from django.templatetags.static import static
from django.urls import reverse
from django.views.decorators.http import require_http_methods, require_safe

from inventory.emails import send_contact_inquiry_email
from inventory.forms import ContactInquiryForm


def _international_number(value):
    number = re.sub(r"[\s().-]", "", value)
    return number if re.fullmatch(r"\+[1-9][0-9]{6,14}", number) else ""


@require_http_methods(["GET", "HEAD", "POST"])
def landing(request):
    homepage = reverse("landing")
    form = ContactInquiryForm(request.POST if request.method == "POST" else None, label_suffix="")
    inquiry_received = False
    if request.method == "POST":
        if form.is_valid():
            if not form.cleaned_data["website"]:
                inquiry_id = form.save().pk
                transaction.on_commit(lambda: send_contact_inquiry_email(inquiry_id), robust=True)
            request.session["contact_inquiry_received"] = True
            return redirect(f"{homepage}#contact")
    elif request.method == "GET":
        inquiry_received = request.session.pop("contact_inquiry_received", False)

    demo_email = settings.LABSTOCK_DEMO_EMAIL
    if demo_email:
        try:
            validate_email(demo_email)
        except ValidationError:
            demo_email = ""
    phone = _international_number(settings.LABSTOCK_CONTACT_PHONE)
    whatsapp = _international_number(settings.LABSTOCK_CONTACT_WHATSAPP)

    return render(
        request,
        "landing.html",
        {
            "contact_form": form,
            "inquiry_received": inquiry_received,
            "demo_email": demo_email,
            "demo_email_uri": quote(demo_email, safe="@+"),
            "contact_phone": settings.LABSTOCK_CONTACT_PHONE if phone else "",
            "contact_phone_uri": phone,
            "contact_whatsapp": whatsapp.removeprefix("+"),
            "canonical_url": request.build_absolute_uri(homepage),
            "social_image_url": request.build_absolute_uri(static("images/labstock-social-preview.jpg")),
        },
    )


@require_safe
def favicon(request):
    return redirect(static("images/favicons/favicon.ico"))
