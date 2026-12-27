import os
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


class PublicLandingTests(SimpleTestCase):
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
