from django.contrib import admin
from django.urls import include, path

from inventory.views import LabLoginView, LabLogoutView, health

from .views import favicon, landing

urlpatterns = [
    path("", landing, name="landing"),
    path("favicon.ico", favicon, name="favicon"),
    path("healthz/", health, name="health"),
    path("admin/", admin.site.urls),
    path("login/", LabLoginView.as_view(), name="login"),
    path("logout/", LabLogoutView.as_view(), name="logout"),
    path("", include("inventory.urls")),
]
