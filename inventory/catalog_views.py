from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import IntegrityError, transaction
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods

from .views import _require_org


@login_required
def supplier_list(request):
    organization = _require_org(request)
    return render(request, "inventory/supplier_list.html", {
        "suppliers": organization.suppliers.all(),
    })


@login_required
@require_http_methods(["GET", "POST"])
def edit_catalog_entry(request, form_class, list_url, pk=None):
    organization = _require_org(request)
    if not request.membership.can_manage:
        return HttpResponseForbidden("Workspace management access is required.")

    model = form_class.Meta.model
    entries = model.objects.filter(organization=organization)
    entry = get_object_or_404(entries, pk=pk) if pk is not None else None
    form = form_class(organization, request.POST if request.method == "POST" else None, instance=entry)
    label = model._meta.verbose_name
    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                form.save()
        except IntegrityError:
            if not entries.filter(name=form.cleaned_data["name"]).exclude(pk=pk).exists():
                raise
            form.add_error("name", "This name already exists in this workspace.")
        else:
            messages.success(request, f"{label.capitalize()} saved.")
            return redirect(list_url)

    return render(request, "inventory/workspace_form.html", {
        "form": form,
        "heading": f"Edit {label}" if pk is not None else f"Add {label}",
        "submit_label": f"Save {label}",
        "back_url": reverse(list_url),
    })
