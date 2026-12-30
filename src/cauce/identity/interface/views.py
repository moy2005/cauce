"""Vistas de acceso y de cuenta. Solo traducen: validan, llaman al caso de uso y responden."""

from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from django.conf import settings
from django.contrib.auth import logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpRequest, HttpResponse, JsonResponse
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
from cauce.identity.domain import codes as mail_codes
from cauce.identity.domain.accounts import Account
from cauce.identity.domain.errors import (
    AccountExistsError,
    CodesBlockedError,
    InvalidCredentialsError,
    InvalidLinkError,
    InvalidSecondFactorError,
    NotHumanError,
    SecondFactorAlreadyEnabledError,
    SpentCodeError,
    TooManyAttemptsError,
    WrongCodeError,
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
MAIL_CODE_KEY = "_mail_code"
RESEND_AFTER = 30  # segundos; solo evita pedir otro por impaciencia, el límite real va aparte
NOTICES = {
    "contrasena-cambiada": ("ok", "Guardamos tu contraseña nueva."),
    "verificacion-activada": ("ok", "La verificación en dos pasos está activa."),
    "verificacion-desactivada": ("info", "Desactivaste la verificación en dos pasos."),
    "codigos-nuevos": ("ok", "Generamos códigos de respaldo nuevos; los anteriores ya no sirven."),
    "contrasena-incorrecta": ("err", "La contraseña no es correcta. No cambiamos nada."),
    "demasiados-intentos": ("err", TooManyAttemptsError.title),
    "correo-confirmado": ("ok", "Confirmamos tu correo."),
    "demasiados-correos": ("err", "Ya te enviamos varios códigos. Revisa tu correo no deseado."),
}


def _now() -> datetime:
    return timezone.now()


def _status(error: str) -> int:
    waits = {TooManyAttemptsError.title, CodesBlockedError.title}
    return 429 if error in waits else 422 if error else 200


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


# Códigos de seis dígitos: la página los envía sola y espera JSON; sin JavaScript, un formulario


def _code_page(
    request: HttpRequest, template: str, context: dict[str, Any], *, error: str = "", spent: bool
) -> HttpResponse:
    status = _status(error)
    if error and request.headers.get("Accept") == "application/json":
        return JsonResponse({"error": error, "spent": spent}, status=status)
    return render(request, template, {**context, "error": error, "spent": spent}, status=status)


def _code_accepted(request: HttpRequest, url: str) -> HttpResponse:
    if request.headers.get("Accept") == "application/json":
        return JsonResponse({"next": url})
    return redirect(url)


def _remember_code(
    request: HttpRequest, purpose: str, code_id: UUID, email: str, next_url: str = ""
) -> None:
    before = _pending_code(request, purpose)
    request.session[MAIL_CODE_KEY] = {
        "id": str(code_id),
        "purpose": purpose,
        "email": email,
        "sent": _now().isoformat(),
        "again": bool(before and before["email"] == email),
        "next": next_url,
    }


def _pending_code(request: HttpRequest, purpose: str) -> dict[str, Any] | None:
    pending = request.session.get(MAIL_CODE_KEY)
    return pending if pending and pending["purpose"] == purpose else None


def _mail_code_page(
    request: HttpRequest, pending: dict[str, Any], *, error: str = "", spent: bool = False
) -> HttpResponse:
    elapsed = (_now() - datetime.fromisoformat(pending["sent"])).total_seconds()
    context = {
        "pending": pending,
        "wait": 0 if spent else max(0, round(RESEND_AFTER - elapsed)),
        "minutes": int(mail_codes.LIFETIME.total_seconds() // 60),
    }
    template = f"identity/{pending['purpose']}_code.html"
    return _code_page(request, template, context, error=error, spent=spent)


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
            start_session(request, account.id)
            target = _next_url(request)
            try:
                asked = _send_verification(request, account, target)
            except TooManyAttemptsError:  # ya tiene su cuenta: puede confirmar después
                asked = False
            return redirect("identity:verify_code") if asked else redirect(target)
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
            return _code_accepted(request, pending["next"])
    elif request.method == "POST":
        error = "Escribe el código."
    context = {"backup": "respaldo" in request.POST}
    return _code_page(request, "identity/second_factor.html", context, error=error, spent=False)


@never_cache
@require_POST
def sign_out(request: HttpRequest) -> HttpResponse:
    if request.user.is_authenticated:
        authentication.record_logout(UUID(str(request.user.pk)), ip=client_ip(request))
    logout(request)
    return redirect("identity:login")


# Correo: recuperar la contraseña y verificar la dirección


def _send_verification(request: HttpRequest, account: Account, next_url: str = "") -> bool:
    """Si hay un código por escribir."""
    if not settings.EMAIL_ENABLED:
        return False
    code_id = recovery.request_verification(
        account,
        ip=client_ip(request),
        now=_now(),
        tokens=deps.mail_tokens,
        codes=deps.mail_codes,
        mailer=deps.mailer,
    )
    if code_id is None:
        return False
    _remember_code(request, mail_codes.VERIFY, code_id, account.email, next_url)
    return True


@never_cache
@require_http_methods(["GET", "POST"])
def forgot_password(request: HttpRequest) -> HttpResponse:
    if not settings.EMAIL_ENABLED:
        raise Http404
    form = EmailForm(request.POST or None)
    error = ""
    if request.method == "POST" and form.is_valid():
        email = form.cleaned_data["email"]
        try:
            code_id = recovery.request_reset(
                email,
                ip=client_ip(request),
                now=_now(),
                accounts=deps.accounts,
                tokens=deps.mail_tokens,
                codes=deps.mail_codes,
                mailer=deps.mailer,
            )
        except TooManyAttemptsError:
            error = "Ya pediste varios códigos. Revisa tu correo o espera una hora."
        else:
            _remember_code(request, mail_codes.RESET, code_id, email)
            return redirect("identity:reset_code")
    elif request.method == "POST":
        error = "Escribe un correo válido."
    context = {"form": form, "error": error}
    status = 429 if error.startswith("Ya") else 422 if error else 200
    return render(request, "identity/forgot_password.html", context, status=status)


@never_cache
@sensitive_post_parameters()
@require_http_methods(["GET", "POST"])
def reset_code(request: HttpRequest) -> HttpResponse:
    pending = _pending_code(request, mail_codes.RESET)
    if not pending:
        return redirect("identity:forgot_password")
    if request.method == "GET":
        return _mail_code_page(request, pending)
    try:
        token = recovery.reset_token(
            UUID(pending["id"]),
            pending["email"],
            request.POST.get("code", ""),
            ip=client_ip(request),
            now=_now(),
            tokens=deps.mail_tokens,
            codes=deps.mail_codes,
        )
    except (WrongCodeError, SpentCodeError, CodesBlockedError) as failure:
        spent = not isinstance(failure, WrongCodeError)
        return _mail_code_page(request, pending, error=failure.detail, spent=spent)
    request.session.pop(MAIL_CODE_KEY, None)
    return _code_accepted(request, reverse("identity:reset_password", kwargs={"token": token}))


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
        before = _pending_code(request, mail_codes.VERIFY)
        asked = _send_verification(request, _account(request), before["next"] if before else "")
    except TooManyAttemptsError:
        return _account_notice("demasiados-correos")
    return redirect("identity:verify_code" if asked else "identity:account")


@login_required
@never_cache
@sensitive_post_parameters()
@require_http_methods(["GET", "POST"])
def verify_code(request: HttpRequest) -> HttpResponse:
    pending = _pending_code(request, mail_codes.VERIFY)
    current = _account(request)
    if not pending or pending["email"] != current.email:
        return redirect("identity:account")
    done = pending["next"] or f"{reverse('identity:account')}?aviso=correo-confirmado"
    if current.email_verified:  # con el botón del correo, quizá desde el teléfono
        request.session.pop(MAIL_CODE_KEY, None)
        return _code_accepted(request, done)
    if request.method == "GET":
        return _mail_code_page(request, pending)
    try:
        recovery.verify_code(
            UUID(pending["id"]),
            current.email,
            request.POST.get("code", ""),
            ip=client_ip(request),
            now=_now(),
            accounts=deps.accounts,
            codes=deps.mail_codes,
        )
    except (WrongCodeError, SpentCodeError, CodesBlockedError) as failure:
        spent = not isinstance(failure, WrongCodeError)
        return _mail_code_page(request, pending, error=failure.detail, spent=spent)
    request.session.pop(MAIL_CODE_KEY, None)
    return _code_accepted(request, done)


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
            account_url = reverse("identity:account")
            return _code_accepted(request, f"{account_url}?aviso=verificacion-activada")
    elif request.method == "POST":
        error = "Escribe el código."
    context = {"secret": secret, "qr": qr_svg(uri)}
    template = "identity/enable_second_factor.html"
    return _code_page(request, template, context, error=error, spent=False)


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
