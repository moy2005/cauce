from django.conf import settings
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from cauce.demo.application.demo import LIFETIME, open_demo
from cauce.identity.api import allow_turnstile, is_human, start_session
from cauce.shared.api import DomainError
from cauce.shared.interface.request_meta import client_ip


@never_cache
@require_http_methods(["GET", "POST"])
def demo(request: HttpRequest) -> HttpResponse:
    if not settings.DEMO_ENABLED:
        raise Http404
    if request.user.is_authenticated:
        return redirect("workspaces:list")
    error, status = "", 200
    if request.method == "POST":
        try:
            account, slug = open_demo(
                ip=client_ip(request), now=timezone.now(), is_human=lambda: is_human(request)
            )
        except DomainError as failure:
            error, status = failure.detail, failure.status
        else:
            start_session(request, account.id, lifetime=LIFETIME)
            return redirect("insights:dashboard", slug=slug)
    context = {"error": error, "site_key": settings.TURNSTILE_SITE_KEY}
    return allow_turnstile(render(request, "demo/start.html", context, status=status))
