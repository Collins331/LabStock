from django.urls import path

from . import catalog_views, views, workspace_views
from .forms import ItemForm, LocationForm, SupplierForm

urlpatterns = [
    path("dashboard/", views.dashboard, name="dashboard"),
    path("items/", views.item_list, name="item_list"),
    path(
        "items/new/", catalog_views.edit_catalog_entry,
        {"form_class": ItemForm, "list_url": "item_list"}, name="item_create",
    ),
    path("items/<int:pk>/", views.item_detail, name="item_detail"),
    path(
        "items/<int:pk>/edit/", catalog_views.edit_catalog_entry,
        {"form_class": ItemForm, "list_url": "item_list"}, name="item_edit",
    ),
    path("locations/", views.location_list, name="location_list"),
    path(
        "locations/new/", catalog_views.edit_catalog_entry,
        {"form_class": LocationForm, "list_url": "location_list"}, name="location_create",
    ),
    path(
        "locations/<int:pk>/edit/", catalog_views.edit_catalog_entry,
        {"form_class": LocationForm, "list_url": "location_list"}, name="location_edit",
    ),
    path("suppliers/", catalog_views.supplier_list, name="supplier_list"),
    path(
        "suppliers/new/", catalog_views.edit_catalog_entry,
        {"form_class": SupplierForm, "list_url": "supplier_list"}, name="supplier_create",
    ),
    path(
        "suppliers/<int:pk>/edit/", catalog_views.edit_catalog_entry,
        {"form_class": SupplierForm, "list_url": "supplier_list"}, name="supplier_edit",
    ),
    path("lots/", views.lot_list, name="lot_list"),
    path("opened/", views.opened_list, name="opened_list"),
    path("receive/", views.receive_stock, name="receive"),
    path("issue/", views.issue_stock, name="issue"),
    path("open/", views.open_container, name="open_container"),
    path("adjust/", views.adjust_stock, name="adjust"),
    path("counts/", views.count_list, name="count_list"),
    path("counts/new/", views.count_create, name="count_create"),
    path("counts/<int:pk>/", views.count_detail, name="count_detail"),
    path("movements/", views.movement_list, name="movement_list"),
    path("reports/", views.reports, name="reports"),
    path("settings/", workspace_views.settings_view, name="settings"),
    path("settings/team/<int:pk>/", workspace_views.staff_edit, name="staff_edit"),
    path("settings/invitations/new/", workspace_views.staff_invite, name="staff_invite"),
    path("settings/invitations/<int:pk>/email/", workspace_views.staff_email_invite, name="staff_email_invite"),
    path("settings/invitations/<int:pk>/revoke/", workspace_views.staff_revoke_invite, name="staff_revoke_invite"),
    path("invitations/<slug:token>/", workspace_views.accept_invitation, name="accept_invitation"),
    path("switch-org/<int:org_id>/", views.switch_organization, name="switch_org"),
]
