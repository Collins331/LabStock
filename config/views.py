from django.conf import settings
from django.shortcuts import redirect, render
from django.templatetags.static import static
from django.urls import reverse
from django.views.decorators.http import require_safe


@require_safe
def landing(request):
    return render(request, "landing.html", {
        "demo_email": settings.LABSTOCK_DEMO_EMAIL,
        "canonical_url": request.build_absolute_uri(reverse("landing")),
        "social_image_url": request.build_absolute_uri(static("images/labstock-social-preview.jpg")),
    })


@require_safe
def favicon(request):
    return redirect(static("images/favicons/favicon.ico"))
