from django.http import HttpResponse

from .models import Membership


class TenantMiddleware:
    """Attach the active organization membership to the request."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.membership = None
        request.organization = None

        if request.user.is_authenticated:
            org_id = request.session.get("active_organization_id")
            memberships = (
                Membership.objects.filter(user=request.user, is_active=True)
                .select_related("organization")
                .order_by("organization__name", "organization_id")
            )
            membership = memberships.filter(organization_id=org_id).first() if org_id else None
            if membership is None:
                membership = memberships.first()
                if membership:
                    request.session["active_organization_id"] = membership.organization_id
                else:
                    request.session.pop("active_organization_id", None)
            request.membership = membership
            request.organization = membership.organization if membership else None

        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        if request.method == "POST" and "_workspace" in request.POST:
            workspace = request.organization
            if workspace is None or request.POST["_workspace"] != str(workspace.pk):
                return HttpResponse(
                    "Your active workspace changed. Reload the page before submitting again.",
                    status=409,
                    content_type="text/plain",
                )
