"""Settings for a deployment behind an HTTPS reverse proxy."""

import os

from django.core.exceptions import ImproperlyConfigured
from django.http.request import split_domain_port

from .settings import *

DEBUG = False
ENABLE_DEMO_SEED = False

if SECRET_KEY == DEVELOPMENT_SECRET_KEY or len(SECRET_KEY) < 50:
    vercel_environment = os.environ.get("VERCEL_TARGET_ENV") or os.environ.get("VERCEL_ENV")
    target = f"the Vercel {vercel_environment} environment" if vercel_environment else "the deployment environment"
    raise ImproperlyConfigured(
        f"Set DJANGO_SECRET_KEY in {target} to a random value of at least 50 characters."
    )

ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS")
if os.environ.get("VERCEL") == "1":
    for name in ("VERCEL_URL", "VERCEL_BRANCH_URL", "VERCEL_PROJECT_PRODUCTION_URL"):
        hostname = os.environ.get(name, "").strip()
        if hostname and hostname not in ALLOWED_HOSTS:
            ALLOWED_HOSTS.append(hostname)

host_parts = [split_domain_port(host) for host in ALLOWED_HOSTS]
if not host_parts or any(not domain or port for domain, port in host_parts):
    raise ImproperlyConfigured("Set DJANGO_ALLOWED_HOSTS to your deployment hostnames.")

database = DATABASES["default"]
if database["ENGINE"] != "django.db.backends.postgresql":
    raise ImproperlyConfigured("Configure PostgreSQL with DATABASE_URL or POSTGRES_DB.")
database.setdefault("OPTIONS", {}).setdefault("sslmode", "require")
database["CONN_HEALTH_CHECKS"] = True

SECURE_SSL_REDIRECT = True
SECURE_HSTS_SECONDS = 31536000
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True

# Enable only behind a proxy that strips and sets X-Forwarded-Proto.
if os.environ.get("DJANGO_TRUST_PROXY_HTTPS", "0") == "1":
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

MIDDLEWARE = [MIDDLEWARE[0], "whitenoise.middleware.WhiteNoiseMiddleware", *MIDDLEWARE[1:]]
WHITENOISE_MIMETYPES = {".webmanifest": "application/manifest+json"}
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}
