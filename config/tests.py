import os
from pathlib import Path
from runpy import run_path
from unittest.mock import patch

from django.templatetags.static import static
from django.test import SimpleTestCase, override_settings
from django.urls import reverse

import manage


class SettingsSelectionTests(SimpleTestCase):
    @patch("django.core.management.execute_from_command_line")
    def test_management_commands_select_the_expected_settings(self, execute):
        cases = (
            ({}, "config.settings"),
            ({"VERCEL": "1", "VERCEL_ENV": "development"}, "config.settings"),
            ({"VERCEL": "1", "VERCEL_ENV": "preview"}, "config.production"),
            ({"VERCEL": "1", "VERCEL_ENV": "production"}, "config.production"),
            ({"VERCEL": "1", "DJANGO_SETTINGS_MODULE": "custom.settings"}, "custom.settings"),
        )
        for environment, expected_module in cases:
            with self.subTest(environment=environment), patch.dict(os.environ, environment, clear=True):
                execute.reset_mock()
                manage.main()
                self.assertEqual(os.environ["DJANGO_SETTINGS_MODULE"], expected_module)
                execute.assert_called_once()

    def test_local_hosts_work_with_debug_off_and_a_legacy_allowlist(self):
        with patch.dict(os.environ, {
            "PYTHON_DOTENV_DISABLED": "1",
            "DJANGO_DEBUG": "0",
            "DJANGO_ALLOWED_HOSTS": "['*']",
            "DATABASE_URL": "",
            "POSTGRES_DB": "",
        }):
            local_settings = run_path(str(Path(__file__).with_name("settings.py")))

        with self.settings(DEBUG=local_settings["DEBUG"], ALLOWED_HOSTS=local_settings["ALLOWED_HOSTS"]):
            self.assertEqual(self.client.get("/", HTTP_HOST="127.0.0.1:8000").status_code, 200)
            self.assertEqual(self.client.get("/favicon.ico", HTTP_HOST="localhost:8000").status_code, 302)
            self.assertEqual(self.client.get("/", HTTP_HOST="unlisted.example.com").status_code, 400)


class PublicLandingTests(SimpleTestCase):
    @override_settings(DEBUG=False, STATIC_ROOT=None)
    def test_local_static_assets_are_served_with_debug_disabled(self):
        assets = {
            "css/landing.css": "text/css",
            "css/brand.css": "text/css",
            "images/labstock-orbital-flask.png": "image/png",
            "images/labstock-lab-inventory.jpg": "image/jpeg",
            "images/favicons/site.webmanifest": "application/manifest+json",
        }
        for asset, content_type in assets.items():
            with self.subTest(asset=asset):
                response = self.client.get(static(asset))
                try:
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response["Content-Type"].split(";", 1)[0], content_type)
                finally:
                    response.close()

    @override_settings(LABSTOCK_DEMO_EMAIL="")
    def test_landing_is_public_and_links_to_the_tour_and_sign_in(self):
        response = self.client.get(reverse("landing"))
        self.assertContains(response, "Lab inventory,")
        self.assertContains(response, 'href="#product-tour"')
        self.assertContains(response, 'id="product-tour"')
        self.assertContains(response, f'href="{reverse("login")}"')
        self.assertNotContains(response, "Request a demo")

    @override_settings(LABSTOCK_DEMO_EMAIL="sales@example.com")
    def test_configured_email_enables_demo_requests(self):
        self.assertContains(
            self.client.get(reverse("landing")),
            'href="mailto:sales@example.com?subject=LabStock%20demo%20request"',
        )

    def test_dashboard_remains_protected(self):
        dashboard = reverse("dashboard")
        self.assertRedirects(self.client.get(dashboard), f"{reverse('login')}?next={dashboard}")

    @override_settings(ALLOWED_HOSTS=["inventory.example.com"])
    def test_homepage_social_previews_use_absolute_canonical_urls(self):
        origin = "https://inventory.example.com"
        homepage = reverse("landing")
        response = self.client.get(
            f"{homepage}?utm_source=social", secure=True, HTTP_HOST="inventory.example.com"
        )
        image_url = f"{origin}{static('images/labstock-social-preview.jpg')}"
        self.assertContains(response, f'<link rel="canonical" href="{origin}{homepage}">')
        self.assertContains(response, f'<meta property="og:url" content="{origin}{homepage}">')
        self.assertContains(response, f'<meta property="og:image" content="{image_url}">')
        self.assertContains(response, '<meta name="twitter:card" content="summary_large_image">')
        self.assertContains(response, f'<meta name="twitter:image" content="{image_url}">')

    def test_favicons_are_linked_on_homepage_and_sign_in(self):
        directory = "images/favicons"
        for name in ("landing", "login"):
            with self.subTest(page=name):
                response = self.client.get(reverse(name))
                self.assertContains(response, f'href="{static(f"{directory}/favicon-32x32.png")}"')
                self.assertContains(response, f'href="{static(f"{directory}/apple-touch-icon.png")}"')
                self.assertContains(response, f'href="{static(f"{directory}/site.webmanifest")}"')
        self.assertRedirects(
            self.client.get(reverse("favicon")),
            static(f"{directory}/favicon.ico"),
            fetch_redirect_response=False,
        )
