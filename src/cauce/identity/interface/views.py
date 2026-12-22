"""Vistas de acceso y de cuenta. Solo traducen: validan, llaman al caso de uso y responden."""

from datetime import datetime, timedelta
from uuid import UUID

from django.conf import settings
from django.contrib.auth import login, logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods, require_POST

from cauce.identity.application import authentication, password, registration
from cauce.identity.application import second_factor as two_factor
from cauce.identity.domain.accounts import Account
from cauce.identity.domain.errors import (
    AccountExistsError,
    InvalidCredentialsError,
    InvalidSecondFactorError,
    NotHumanError,
    SecondFactorAlreadyEnabledError,
    TooManyAttemptsError,
)
from cauce.identity.infrastructure import turnstile
from cauce.identity.infrastructure.models import User
from cauce.identity.infrastructure.qr import qr_svg
from cauce.identity.interface import deps
from cauce.identity.interface.forms import (
    ChangePasswordForm,
    CodeForm,
    LoginForm,
    PasswordConfirmForm,
    SignupForm,
)
from cauce.shared.interface.request_meta import client_ip
from cauce.shared.interface.security import allow_sources

PENDING_KEY = "_pending_second_factor"
PENDING_LIFETIME = timedelta(minutes=5)
NEW_CODES_KEY = "_new_backup_codes"
NOTICES = {
    "contrasena-cambiada": ("ok", "Guardamos tu contraseña nueva."),
    "verificacion-activada": ("ok", "La verificación en dos pasos está activa."),
    "verificacion-desactivada": ("info", "Desactivaste la verificación en dos pasos."),
    "codigos-nuevos": ("ok", "Generamos códigos de respaldo nuevos; los anteriores ya no sirven."),
    "contrasena-incorrecta": ("err", "La contraseña no es correcta. No cambiamos nada."),
    "demasiados-intentos": ("err", TooManyAttemptsError.title),
}


def _now() -> datetime:
    return timezone.now()


def _status(error: str) -> int:
    return 429 if error == TooManyAttemptsError.title else 422 if error else 200


def _start_session(request: HttpRequest, user_id: UUID) -> None:
    login(request, User.objects.get(id=user_id), backend=settings.AUTHENTICATION_BACKENDS[0])


def _next_url(request: HttpRequest) -> str:
    target = request.POST.get("next") or request.GET.get("next") or ""
    if url_has_allowed_host_and_scheme(
        target, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return target
    return str(settings.LOGIN_REDIRECT_URL)


def _account_notice(code: str) -> HttpResponse:
    return redirect(f"{reverse('identity:account')}?aviso={code}")


def _account(request: HttpRequest) -> Account:
    account = deps.accounts.get_active(UUID(str(request.user.pk)))
    if account is None:  # La cuenta se desactivó con la sesión abierta.
        raise Http404
    return account


# Alta, inicio y cierre de sesión


@never_cache
@sensitive_post_parameters()
@require_http_methods(["GET", "POST"])
def sign_up(request: HttpRequest) -> HttpResponse:
    if request.user.is_authenticated:
        return redirect(_next_url(request))
    form = SignupForm(request.POST or None)
    error = ""
    if request.method == "POST" and form.is_valid():
        ip = client_ip(request)
        try:
            account = registration.register(
                form.cleaned_data["email"],
                form.cleaned_data["full_name"],
                form.cleaned_data["password1"],
                ip=ip,
                now=_now(),
                accounts=deps.accounts,
                is_human=lambda: deps.is_human(request.POST.get(turnstile.FIELD, ""), ip),
            )
        except (AccountExistsError, NotHumanError, TooManyAttemptsError) as failure:
            error = failure.detail
        else:
            _start_session(request, account.id)
            return redirect(_next_url(request))
    elif request.method == "POST":
        error = "Revisa los campos marcados."
    site_key = settings.TURNSTILE_SITE_KEY
    context = {"form": form, "error": error, "next": _next_url(request), "site_key": site_key}
    response = render(request, "identity/signup.html", context, status=_status(error))
    if site_key:
        allow_sources(response, script_src=turnstile.ORIGIN, frame_src=turnstile.ORIGIN)
    return response


@never_cache
@sensitive_post_parameters()
@require_http_methods(["GET", "POST"])
def sign_in(request: HttpRequest) -> HttpResponse:
    if request.user.is_authenticated:
        return redirect(_next_url(request))
    form = LoginForm(request.POST or None)
    error = ""
    if request.method == "POST" and form.is_valid():
        try:
            result = authentication.sign_in(
                form.cleaned_data["email"],
                form.cleaned_data["password"],
                ip=client_ip(request),
                now=_now(),
                accounts=deps.accounts,
            )
        except (InvalidCredentialsError, TooManyAttemptsError) as failure:
            error = failure.detail
        else:
            if result.needs_second_factor:
                request.session.cycle_key()
                request.session[PENDING_KEY] = {
                    "user_id": str(result.account.id),
                    "until": (_now() + PENDING_LIFETIME).isoformat(),
                    "next": _next_url(request),
                }
                return redirect("identity:second_factor")
            _start_session(request, result.account.id)
            return redirect(_next_url(request))
    elif request.method == "POST":
        error = "Escribe tu correo y tu contraseña."
    context = {"form": form, "error": error, "next": _next_url(request)}
    return render(request, "identity/login.html", context, status=_status(error))


@never_cache
@sensitive_post_parameters()
@require_http_methods(["GET", "POST"])
def second_factor(request: HttpRequest) -> HttpResponse:
    pending = request.session.get(PENDING_KEY)
    if not pending or datetime.fromisoformat(pending["until"]) < _now():
        request.session.pop(PENDING_KEY, None)
        return redirect("identity:login")
    form = CodeForm(request.POST or None)
    error = ""
    if request.method == "POST" and form.is_valid():
        try:
            account = authentication.verify_second_factor(
                UUID(pending["user_id"]),
                form.cleaned_data["code"],
                ip=client_ip(request),
                now=_now(),
                accounts=deps.accounts,
                factors=deps.second_factors,
            )
        except (InvalidSecondFactorError, TooManyAttemptsError) as failure:
            error = failure.detail
        else:
            request.session.pop(PENDING_KEY, None)
            _start_session(request, account.id)
            return redirect(pending["next"])
    elif request.method == "POST":
        error = "Escribe el código."
    return render(request, "identity/second_factor.html", {"error": error}, status=_status(error))


@never_cache
@require_POST
def sign_out(request: HttpRequest) -> HttpResponse:
    if request.user.is_authenticated:
        authentication.record_logout(UUID(str(request.user.pk)), ip=client_ip(request))
    logout(request)
    return redirect("identity:login")


# Cuenta: contraseña y verificación en dos pasos


@login_required
@never_cache
def account(request: HttpRequest) -> HttpResponse:
    current = _account(request)
    context = {
        "account": current,
        "backup_codes_left": deps.second_factors.remaining_backup_codes(current.id),
        "new_codes": request.session.pop(NEW_CODES_KEY, None),
        "notice": NOTICES.get(request.GET.get("aviso", "")),
    }
    return render(request, "identity/account.html", context)


@login_required
@never_cache
@sensitive_post_parameters()
@require_http_methods(["GET", "POST"])
def change_password(request: HttpRequest) -> HttpResponse:
    current = _account(request)
    form = ChangePasswordForm(
        request.POST or None, email=current.email, full_name=current.full_name
    )
    error = ""
    if request.method == "POST" and form.is_valid():
        try:
            password.change_password(
                current,
                form.cleaned_data["current"],
                form.cleaned_data["password1"],
                ip=client_ip(request),
                now=_now(),
                accounts=deps.accounts,
            )
        except (InvalidCredentialsError, TooManyAttemptsError) as failure:
            error = failure.detail
        else:
            # Mantiene esta sesión abierta; las demás quedan invalidadas por el hash nuevo.
            update_session_auth_hash(request, User.objects.get(id=current.id))
            return _account_notice("contrasena-cambiada")
    elif request.method == "POST":
        error = "Revisa los campos marcados."
    context = {"form": form, "error": error}
    return render(request, "identity/change_password.html", context, status=_status(error))


@login_required
@never_cache
@sensitive_post_parameters()
@require_http_methods(["GET", "POST"])
def enable_second_factor(request: HttpRequest) -> HttpResponse:
    current = _account(request)
    try:
        secret, uri = two_factor.start_enrollment(
            current, issuer="Cauce", factors=deps.second_factors
        )
    except SecondFactorAlreadyEnabledError:
        return redirect("identity:account")
    form = CodeForm(request.POST or None)
    error = ""
    if request.method == "POST" and form.is_valid():
        try:
            codes = two_factor.confirm_enrollment(
                current,
                form.cleaned_data["code"],
                ip=client_ip(request),
                now=_now(),
                factors=deps.second_factors,
            )
        except InvalidSecondFactorError as failure:
            error = failure.detail
        else:
            request.session[NEW_CODES_KEY] = codes
            return _account_notice("verificacion-activada")
    elif request.method == "POST":
        error = "Escribe el código."
    context = {"secret": secret, "qr": qr_svg(uri), "error": error}
    return render(request, "identity/enable_second_factor.html", context, status=_status(error))


@login_required
@never_cache
@sensitive_post_parameters()
@require_POST
def disable_second_factor(request: HttpRequest) -> HttpResponse:
    current = _account(request)
    form = PasswordConfirmForm(request.POST)
    try:
        if not form.is_valid():
            raise InvalidCredentialsError
        two_factor.disable(
            current,
            form.cleaned_data["password"],
            ip=client_ip(request),
            now=_now(),
            accounts=deps.accounts,
            factors=deps.second_factors,
        )
    except InvalidCredentialsError:
        return _account_notice("contrasena-incorrecta")
    except TooManyAttemptsError:
        return _account_notice("demasiados-intentos")
    return _account_notice("verificacion-desactivada")


@login_required
@never_cache
@sensitive_post_parameters()
@require_POST
def regenerate_backup_codes(request: HttpRequest) -> HttpResponse:
    current = _account(request)
    form = PasswordConfirmForm(request.POST)
    try:
        if not form.is_valid():
            raise InvalidCredentialsError
        codes = two_factor.regenerate_backup_codes(
            current,
            form.cleaned_data["password"],
            ip=client_ip(request),
            now=_now(),
            accounts=deps.accounts,
            factors=deps.second_factors,
        )
    except (InvalidCredentialsError, InvalidSecondFactorError):
        return _account_notice("contrasena-incorrecta")
    except TooManyAttemptsError:
        return _account_notice("demasiados-intentos")
    request.session[NEW_CODES_KEY] = codes
    return _account_notice("codigos-nuevos")
