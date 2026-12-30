import json
from collections.abc import Callable

import httpx
import pytest
from django.conf import LazySettings
from django.core.mail import EmailMessage, EmailMultiAlternatives
from django.test import Client
from pydantic import ValidationError

from cauce.shared.domain.mail import split_address
from cauce.shared.infrastructure import mail
from config.settings.env import Env

MESSAGE = EmailMessage("Asunto", "Hola", "Cauce <avisos@cauce.mx>", ["ana@ejemplo.com"])


@pytest.mark.parametrize(
    ("text", "parts"),
    [
        ("Ventas <v@x.com>", ("Ventas", "v@x.com")),
        ('"Ventas MX" <v@x.com>', ("Ventas MX", "v@x.com")),
        ("v@x.com", ("", "v@x.com")),
        (" <v@x.com> ", ("", "v@x.com")),
    ],
)
def test_split_address(text: str, parts: tuple[str, str]) -> None:
    assert split_address(text) == parts


def _backend(
    settings: LazySettings, handler: Callable[[httpx.Request], httpx.Response], *, silent: bool
) -> mail.ApiEmailBackend:
    settings.EMAIL_API_SERVICE, settings.EMAIL_API_KEY = "brevo", "llave-secreta"
    backend = mail.ApiEmailBackend(fail_silently=silent)
    backend.transport = httpx.MockTransport(handler)
    return backend


def test_sends_by_http(settings: LazySettings) -> None:
    seen: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(201, json={"messageId": "1"})

    assert _backend(settings, answer, silent=False).send_messages([MESSAGE]) == 1
    assert seen[0].headers["api-key"] == "llave-secreta"
    assert json.loads(seen[0].content) == {
        "sender": {"email": "avisos@cauce.mx", "name": "Cauce"},
        "to": [{"email": "ana@ejemplo.com"}],
        "subject": "Asunto",
        "textContent": "Hola",
    }


def test_rejection_names_the_service_and_nothing_private(settings: LazySettings) -> None:
    def answer(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, text="ana@ejemplo.com no autorizada")

    with pytest.raises(mail.MailServiceError, match=r"^Brevo respondió 401\.$"):
        _backend(settings, answer, silent=False).send_messages([MESSAGE])
    assert _backend(settings, answer, silent=True).send_messages([MESSAGE]) == 0


@pytest.mark.parametrize(
    ("body", "reason"),
    [
        ('{"code": "unauthorized", "message": "IP 10.0.0.1"}', " (unauthorized)"),
        ('{"code": "Correo ana@ejemplo.com"}', ""),
        ("[1]", ""),
        ("nada", ""),
    ],
)
def test_the_reason_never_carries_private_data(
    settings: LazySettings, body: str, reason: str
) -> None:
    with pytest.raises(mail.MailServiceError) as error:
        _backend(settings, lambda _: httpx.Response(401, text=body), silent=False).send_messages(
            [MESSAGE]
        )
    assert str(error.value) == f"Brevo respondió 401{reason}."


def test_sends_the_html_version(settings: LazySettings) -> None:
    seen: list[dict[str, str]] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return httpx.Response(201, json={})

    message = EmailMultiAlternatives("Asunto", "Hola", "a@cauce.mx", ["ana@ejemplo.com"])
    message.attach_alternative("<p>Hola</p>", "text/html")
    _backend(settings, answer, silent=False).send_messages([message])
    assert (seen[0]["textContent"], seen[0]["htmlContent"]) == ("Hola", "<p>Hola</p>")


@pytest.mark.django_db(transaction=True)
def test_health_says_why_the_last_mail_failed(
    client: Client, settings: LazySettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    def state() -> str:
        return str(client.get("/health/ready").json()["checks"]["mail"])

    monkeypatch.setattr(mail, "last_failure", "")
    context = {"name": "A", "url": "u", "code": "123456"}
    assert state() == "ok"

    def rejected(*_args: object, **_kwargs: object) -> None:
        raise mail.MailServiceError("Brevo respondió 401 (unauthorized).")

    monkeypatch.setattr(mail, "send_mail", rejected)
    mail.post("ana@ejemplo.com", "Asunto", "identity/email/reset.txt", context)
    assert state() == "error: Brevo respondió 401 (unauthorized)."
    assert client.get("/health/ready").status_code == 200
    monkeypatch.setattr(mail, "send_mail", lambda *_args, **_kwargs: 1)
    mail.post("ana@ejemplo.com", "Asunto", "identity/email/reset.txt", context)
    assert state() == "ok"
    settings.EMAIL_ENABLED = False
    assert state() == "off"


@pytest.mark.django_db(transaction=True)
def test_a_broken_service_does_not_break_the_page(settings: LazySettings) -> None:
    settings.EMAIL_BACKEND = "no.existe.Backend"
    mail.post("ana@ejemplo.com", "Asunto", "identity/email/reset.txt", {"name": "A", "url": "u"})


def test_service_and_key_go_together() -> None:
    base = {"django_secret_key": "x", "database_url": "x", "encryption_keys": "x"}
    with pytest.raises(ValidationError, match="EMAIL_API_SERVICE"):
        Env(_env_file=None, email_api_service="brevo", **base)  # type: ignore[arg-type,call-arg]


def _env(**values: str) -> Env:
    base = {"django_secret_key": "x", "database_url": "x", "encryption_keys": "x"}
    return Env(_env_file=None, **base, **values)  # type: ignore[arg-type,call-arg]


@pytest.mark.parametrize("name", ["Cauce", '"Cauce"', "", '""'])
def test_brevo_needs_only_its_key_and_sender(name: str) -> None:
    env = _env(brevo_api_key=" clave\n", brevo_from_email="avisos@cauce.mx", brevo_from_name=name)
    assert env.email_api_service == "brevo"
    assert env.email_api_key.get_secret_value() == "clave"
    assert split_address(env.default_from_email) == ("Cauce", "avisos@cauce.mx")


def test_brevo_wins_over_the_general_settings() -> None:
    env = _env(
        brevo_api_key="clave",
        brevo_from_email="avisos@cauce.mx",
        email_api_service="resend",
        email_api_key="otra",
        default_from_email="Otro <otro@cauce.mx>",
    )
    assert (env.email_api_service, env.email_api_key.get_secret_value()) == ("brevo", "clave")
    assert env.default_from_email == "Cauce <avisos@cauce.mx>"


def test_without_a_brevo_key_mail_stays_off() -> None:
    env = _env(brevo_api_key="", brevo_from_email="avisos@cauce.mx", brevo_from_name="Cauce")
    assert env.email_api_service == ""


@pytest.mark.parametrize(
    ("values", "message"),
    [
        ({}, "BREVO_FROM_EMAIL"),
        ({"brevo_from_email": "sin-arroba"}, "BREVO_FROM_EMAIL"),
        ({"brevo_from_email": "Cauce <a@b.mx>"}, "BREVO_FROM_EMAIL"),
        ({"brevo_from_email": "a@b.mx", "brevo_from_name": "Cauce <a@b.mx>"}, "BREVO_FROM_NAME"),
    ],
)
def test_a_wrong_brevo_sender_stops_the_start(values: dict[str, str], message: str) -> None:
    with pytest.raises(ValidationError, match=message) as error:
        _env(brevo_api_key="clave-secreta", **values)
    assert "clave-secreta" not in str(error.value)
