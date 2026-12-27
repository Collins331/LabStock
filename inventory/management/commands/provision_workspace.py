from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.core.validators import validate_slug
from django.db import transaction

from inventory.models import Membership, Organization


class Command(BaseCommand):
    help = "Create a client workspace and assign its first administrator."

    def add_arguments(self, parser):
        parser.add_argument("name")
        parser.add_argument("--slug", required=True)
        parser.add_argument("--admin", required=True, help="Username of an existing active account.")

    @transaction.atomic
    def handle(self, *args, **options):
        name = options["name"].strip()
        slug = options["slug"].strip()
        if not name or len(name) > Organization._meta.get_field("name").max_length:
            raise CommandError("The workspace name must be between 1 and 200 characters.")
        try:
            validate_slug(slug)
        except ValidationError as exc:
            raise CommandError(exc.messages[0]) from exc
        if len(slug) > Organization._meta.get_field("slug").max_length:
            raise CommandError("Use a workspace slug with at most 50 characters.")

        user = get_user_model().objects.filter(username=options["admin"], is_active=True).first()
        if user is None:
            raise CommandError("Create an active account for the workspace administrator first.")

        organization, created = Organization.objects.get_or_create(slug=slug, defaults={"name": name})
        if not created:
            if Membership.objects.filter(
                organization=organization, user=user, role=Membership.Role.ADMIN, is_active=True
            ).exists():
                self.stdout.write(f"{organization.name} already has {user.username} as an administrator.")
                return
            raise CommandError("That workspace slug is already in use.")

        Membership.objects.create(organization=organization, user=user, role=Membership.Role.ADMIN)
        self.stdout.write(self.style.SUCCESS(f"Created {organization.name} for {user.username}."))
