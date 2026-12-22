"""Vistas de acceso y de cuenta. Solo traducen: validan, llaman al caso de uso y responden."""

from datetime import datetime, timedelta
from uuid import UUID

from django.conf import settings
from django.contrib.auth import logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods, require_POST

from cauce.identity.application import authentication, password, recovery, registration
from cauce.identity.application import second_factor as two_factor
from cauce.identity.application.authentication import SignInResult
from cauce.identity.domain.accounts import Account
from cauce.identity.domain.errors import (
    AccountExistsError,
    InvalidCredentialsError,
    InvalidLinkError,
    InvalidSecondFactorError,
    NotHumanError,
    SecondFactorAlreadyEnabledError,
    TooManyAttemptsError,
)
from cauce.identity.infrastructure.models import User
from cauce.identity.infrastructure.qr import qr_svg
from cauce.identity.interface import deps
from cauce.identity.interface.forms import (
    ChangePasswordForm,
    CodeForm,
    EmailForm,
    LoginForm,
    PasswordConfirmForm,
    ResetPasswordForm,
    SignupForm,
)
from cauce.identity.interface.session import allow_turnstile, is_human, start_session
from cauce.shared.interface.request_meta import client_ip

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
    "correo-enviado": ("ok", "Te enviamos un enlace. Ábrelo para confirmar tu correo."),
    "demasiados-correos": ("err", "Ya te enviamos varios enlaces. Revisa tu correo no deseado."),
}


def _now() -> datetime:
    return timezone.now()


def _status(error: str) -> int:
    return 429 if error == TooManyAttemptsError.title else 422 if error else 200


def _enter(request: HttpRequest, result: SignInResult) -> HttpResponse:
    if result.needs_second_factor:
        request.session.cycle_key()
        request.session[PENDING_KEY] = {
            "user_id": str(result.account.id),
            "until": (_now() + PENDING_LIFETIME).isoformat(),
            "next": _next_url(request),
        }
        return redirect("identity:second_factor")
    start_session(request, result.account.id)
    return redirect(_next_url(request))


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
    # Quien está en la demostración sí puede: al registrarse cambia a su cuenta nueva.
    if request.user.is_authenticated and not getattr(request.user, "expires_at", None):
        return redirect(_next_url(request))
    form = SignupForm(request.POST or None)
    error = ""
    if request.method == "POST" and form.is_valid():
        try:
            account = registration.register(
                form.cleaned_data["email"],
                form.cleaned_data["full_name"],
                form.cleaned_data["password1"],
                ip=client_ip(request),
                now=_now(),
                accounts=deps.accounts,
                is_human=lambda: is_human(request),
            )
        except (AccountExistsError, NotHumanError, TooManyAttemptsError) as failure:
            error = failure.detail
        else:
            _send_verification(request, account)
            start_session(request, account.id)
            return redirect(_next_url(request))
    elif request.method == "POST":
        error = "Revisa los campos marcados."
    site_key = settings.TURNSTILE_SITE_KEY
    context = {"form": form, "error": error, "next": _next_url(request), "site_key": site_key}
    return allow_turnstile(render(request, "identity/signup.html", context, status=_status(error)))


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
            return _enter(request, result)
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
            start_session(request, account.id)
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


# Correo: recuperar la contraseña y verificar la dirección


def _send_verification(request: HttpRequest, account: Account) -> None:
    if settings.EMAIL_ENABLED:
        recovery.request_verification(
            account,
            ip=client_ip(request),
            now=_now(),
            tokens=deps.mail_tokens,
            mailer=deps.mailer,
        )


@never_cache
@require_http_methods(["GET", "POST"])
def forgot_password(request: HttpRequest) -> HttpResponse:
    if not settings.EMAIL_ENABLED:
        raise Http404
    form = EmailForm(request.POST or None)
    error, sent = "", False
    if request.method == "POST" and form.is_valid():
        try:
            recovery.request_reset(
                form.cleaned_data["email"],
                ip=client_ip(request),
                now=_now(),
                accounts=deps.accounts,
                tokens=deps.mail_tokens,
                mailer=deps.mailer,
            )
            sent = True
        except TooManyAttemptsError:
            error = "Ya pediste varios enlaces. Revisa tu correo o espera una hora."
    elif request.method == "POST":
        error = "Escribe un correo válido."
    context = {"form": form, "error": error, "sent": sent}
    status = 429 if error.startswith("Ya") else 422 if error else 200
    return render(request, "identity/forgot_password.html", context, status=status)


@never_cache
@sensitive_post_parameters()
@require_http_methods(["GET", "POST"])
def reset_password(request: HttpRequest, token: str) -> HttpResponse:
    try:
        account = recovery.reset_account(token, tokens=deps.mail_tokens)
    except InvalidLinkError as failure:
        broken = {"error": failure.detail}
        return render(request, "identity/reset_password.html", broken, status=404)
    form = ResetPasswordForm(request.POST or None, email=account.email, full_name=account.full_name)
    error = ""
    if request.method == "POST" and form.is_valid():
        result = recovery.reset_password(
            token,
            form.cleaned_data["password1"],
            ip=client_ip(request),
            now=_now(),
            accounts=deps.accounts,
            tokens=deps.mail_tokens,
            mailer=deps.mailer,
        )
        logout(request)  # Si había otra cuenta abierta en este navegador.
        return _enter(request, result)
    if request.method == "POST":
        error = "Revisa los campos marcados."
    context = {"form": form, "account": account, "error": error}
    return render(request, "identity/reset_password.html", context, status=_status(error))


@login_required
@never_cache
@require_POST
def resend_verification(request: HttpRequest) -> HttpResponse:
    if not settings.EMAIL_ENABLED:
        raise Http404
    try:
        _send_verification(request, _account(request))
    except TooManyAttemptsError:
        return _account_notice("demasiados-correos")
    return _account_notice("correo-enviado")


@never_cache
@require_http_methods(["GET", "POST"])
def verify_email(request: HttpRequest, token: str) -> HttpResponse:
    """Abrir el enlace solo muestra un botón: los filtros de correo visitan los enlaces solos
    y confirmarían direcciones que nadie revisó."""
    error, done = "", False
    if request.method == "POST":
        try:
            recovery.verify_email(
                token,
                ip=client_ip(request),
                now=_now(),
                accounts=deps.accounts,
                tokens=deps.mail_tokens,
            )
            done = True
        except InvalidLinkError as failure:
            error = failure.detail
    context = {"error": error, "done": done}
    return render(request, "identity/verify_email.html", context, status=_status(error))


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
