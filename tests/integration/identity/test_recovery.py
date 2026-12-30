"""Recuperar la contraseña y confirmar el correo, con los correos que llegan de verdad."""

import re
from datetime import timedelta

import pytest
from django.conf import LazySettings
from django.core import mail
from django.core.mail import EmailMultiAlternatives
from django.test import Client
from django.utils import timezone

from cauce.identity.domain import codes
from cauce.identity.infrastructure.gateways import purge_mail_codes
from cauce.identity.infrastructure.models import MailCode, User
from tests.conftest import PASSWORD, MakeUser
from tests.integration.identity.test_access import _enable_second_factor

pytestmark = pytest.mark.django_db(transaction=True)
NEW = "otra frase larga y distinta"


def _link() -> str:
    """La ruta del único correo enviado; lo vacía para el siguiente."""
    [message] = mail.outbox
    found = re.search(r"http://localhost:8010(/\S+)", str(message.body))
    assert found
    mail.outbox.clear()
    return found.group(1)


def _code() -> str:
    """El código del único correo enviado; lo vacía para el siguiente."""
    [message] = mail.outbox
    code = str(message.body)[:6]
    assert re.fullmatch(r"\d{6}", code)
    assert str(message.subject).startswith(code)
    mail.outbox.clear()
    return code


def _other(code: str) -> str:
    return f"{(int(code) + 1) % 10**6:06d}"


def _ask(client: Client, email: str) -> int:
    return client.post("/recuperar/", {"email": email}).status_code


def _type(
    client: Client, code: str, path: str = "/recuperar/codigo/"
) -> tuple[int, dict[str, str]]:
    answer = client.post(path, {"code": code}, headers={"Accept": "application/json"})
    return answer.status_code, answer.json()


def _save(client: Client, link: str, password: str = NEW) -> int:
    return client.post(link, {"password1": password, "password2": password}).status_code


class TestReset:
    def test_full_flow(self, client: Client, make_user: MakeUser) -> None:
        user = make_user("ana@ejemplo.com", verified=False)
        other = Client()
        other.force_login(user)
        assert "¿Olvidaste tu contraseña?" in client.get("/entrar/").content.decode()
        assert _ask(client, "ANA@ejemplo.com") == 302
        link = _link()
        assert client.get(link).status_code == 200
        assert _save(client, link) == 302
        assert client.get("/espacios/").status_code == 200  # queda dentro
        assert other.get("/espacios/").status_code == 302  # las demás sesiones, no
        user.refresh_from_db()
        assert user.check_password(NEW)
        assert user.email_verified_at is not None
        assert "acaba de cambiar" in str(mail.outbox[0].body)
        assert client.get(link).status_code == 404
        assert _save(client, link, PASSWORD) == 404

    def test_same_answer_for_unknown_email(self, client: Client, make_user: MakeUser) -> None:
        make_user("ana@ejemplo.com")
        pages, failures = [], []
        for email in ("ana@ejemplo.com", "eva@ejemplo.com"):
            visitor = Client()
            page = visitor.post("/recuperar/", {"email": email}, follow=True).content.decode()
            page = re.sub(r'(csrfmiddlewaretoken" value|data-sent|data-resend)="[^"]*"', "", page)
            pages.append(page.replace(email, "x"))
            wrong = _other(str(mail.outbox[0].body)[:6])
            failures.append([_type(visitor, wrong) for _ in range(6)])
        assert pages[0] == pages[1]
        assert failures[0] == failures[1]
        assert len(mail.outbox) == 1

    @pytest.mark.parametrize("email", ["ana@ejemplo.com", "nadie@ejemplo.com"])
    def test_limits_mails_even_if_the_account_does_not_exist(
        self, client: Client, make_user: MakeUser, email: str
    ) -> None:
        make_user("ana@ejemplo.com")
        assert [_ask(client, email) for _ in range(6)] == [302] * 5 + [429]

    def test_link_expires(
        self, client: Client, make_user: MakeUser, settings: LazySettings
    ) -> None:
        assert settings.PASSWORD_RESET_TIMEOUT == 3600
        make_user("ana@ejemplo.com")
        _ask(client, "ana@ejemplo.com")
        link = _link()
        settings.PASSWORD_RESET_TIMEOUT = -1
        assert client.get(link).status_code == 404

    def test_second_factor_is_still_required(self, client: Client, make_user: MakeUser) -> None:
        user = make_user("ana@ejemplo.com")
        client.force_login(user)
        _enable_second_factor(client, user)
        visitor = Client()
        _ask(visitor, "ana@ejemplo.com")
        answer = visitor.post(_link(), {"password1": NEW, "password2": NEW})
        assert answer.headers["Location"] == "/entrar/verificacion/"
        assert visitor.get("/espacios/").status_code == 302

    def test_weak_password_keeps_the_link(self, client: Client, make_user: MakeUser) -> None:
        make_user("ana@ejemplo.com")
        _ask(client, "ana@ejemplo.com")
        link = _link()
        assert _save(client, link, "123456789012") == 422
        assert _save(client, link) == 302

    @pytest.mark.parametrize("token", ["x", "0-0", "f" * 32 + "-abc-def", "-" * 40])
    def test_broken_links(self, client: Client, token: str) -> None:
        assert client.get(f"/recuperar/{token}/").status_code == 404

    def test_inactive_account_gets_nothing(self, client: Client, make_user: MakeUser) -> None:
        user = make_user("ana@ejemplo.com")
        User.objects.filter(pk=user.pk).update(is_active=False)
        assert _ask(client, "ana@ejemplo.com") == 302
        assert not mail.outbox

    def test_hidden_without_mail(self, client: Client, settings: LazySettings) -> None:
        settings.EMAIL_ENABLED = False
        assert client.get("/recuperar/").status_code == 404
        assert "¿Olvidaste" not in client.get("/entrar/").content.decode()


class TestResetCode:
    def test_the_code_leads_to_a_new_password(self, client: Client, make_user: MakeUser) -> None:
        make_user("ana@ejemplo.com")
        assert client.get("/recuperar/codigo/").headers["Location"] == "/recuperar/"
        _ask(client, "ana@ejemplo.com")
        assert "ana@ejemplo.com" in client.get("/recuperar/codigo/").content.decode()
        code = _code()
        status, answer = _type(client, f" {code[:3]} {code[3:]} ")
        assert status == 200
        assert _save(client, answer["next"]) == 302
        assert client.get("/espacios/").status_code == 200

    def test_works_without_javascript(self, client: Client, make_user: MakeUser) -> None:
        make_user("ana@ejemplo.com")
        _ask(client, "ana@ejemplo.com")
        code = _code()
        wrong = client.post("/recuperar/codigo/", {"code": _other(code)})
        assert wrong.status_code == 422
        assert "Te quedan 4 intentos." in wrong.content.decode()
        right = client.post("/recuperar/codigo/", {"code": code})
        assert client.get(right.headers["Location"]).status_code == 200

    def test_five_tries(self, client: Client, make_user: MakeUser) -> None:
        make_user("ana@ejemplo.com")
        _ask(client, "ana@ejemplo.com")
        code = _code()
        assert "6 dígitos" in _type(client, "12a")[1]["error"]  # no gasta un intento
        answers = [_type(client, _other(code)) for _ in range(5)]
        assert "Te queda 1 intento." in answers[3][1]["error"]
        assert answers[4] == (
            422,
            {"error": "Ese código ya no sirve. Pide uno nuevo.", "spent": True},
        )
        assert _type(client, code)[0] == 422

    def test_only_the_browser_that_asked_can_use_it(
        self, client: Client, make_user: MakeUser
    ) -> None:
        make_user("ana@ejemplo.com")
        _ask(client, "ana@ejemplo.com")
        code, thief = _code(), Client()
        assert thief.post("/recuperar/codigo/", {"code": code}).headers["Location"] == "/recuperar/"
        _ask(thief, "ana@ejemplo.com")
        assert _code() != code
        assert _type(thief, code)[0] == 422
        assert _type(client, code)[0] == 200  # que otro pida uno no anula el suyo
        assert _type(thief, code)[0] == 422

    def test_expires_and_is_purged(self, client: Client, make_user: MakeUser) -> None:
        make_user("ana@ejemplo.com")
        _ask(client, "ana@ejemplo.com")
        code = _code()
        assert purge_mail_codes(timezone.now()) == 0
        MailCode.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
        assert _type(client, code)[1]["spent"]
        assert purge_mail_codes(timezone.now()) == 1

    def test_daily_limit_leaves_the_button(
        self, client: Client, make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(codes, "MAX_FAILURES_PER_EMAIL", 2)
        make_user("ana@ejemplo.com")
        _ask(client, "ana@ejemplo.com")
        code, link = str(mail.outbox[0].body)[:6], _link()
        assert [_type(client, _other(code))[0] for _ in range(3)] == [422, 422, 429]
        assert _type(client, code)[0] == 429
        assert client.get(link).status_code == 200

    def test_the_code_is_not_stored(self, client: Client, make_user: MakeUser) -> None:
        make_user("ana@ejemplo.com")
        _ask(client, "ana@ejemplo.com")
        code = _code()
        row = MailCode.objects.values().get()
        assert code not in str(row["code_hmac"])
        assert code not in str(dict(client.session))

    def test_the_mail_shows_the_code_first(self, client: Client, make_user: MakeUser) -> None:
        make_user("ana@ejemplo.com")
        _ask(client, "ana@ejemplo.com")
        [message] = mail.outbox
        assert isinstance(message, EmailMultiAlternatives)
        html = str(message.alternatives[0][0])
        code = str(message.body)[:6]
        assert f">{code}</div>" in html  # seguido: se copia completo
        assert html.index(f">{code}</div>") < html.index("Elegir contraseña nueva")
        assert re.search(r'href="http://localhost:8010/recuperar/[\w-]+/"', html)


class TestVerification:
    def _signup(self, client: Client) -> User:
        data = {"full_name": "Ana", "email": "ana@ejemplo.com"}
        client.post("/registro/", {**data, "password1": PASSWORD, "password2": PASSWORD})
        return User.objects.get(email="ana@ejemplo.com")

    def test_signup_sends_a_link_that_needs_a_click(self, client: Client) -> None:
        user = self._signup(client)
        link, phone = _link(), Client()
        assert "Confirma tu correo" in phone.get(link).content.decode()
        user.refresh_from_db()
        assert user.email_verified_at is None  # abrirlo no basta
        assert phone.post(link).status_code == 200
        user.refresh_from_db()
        assert user.email_verified_at is not None

    def test_expired_forged_or_other_address(
        self, client: Client, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        user = self._signup(client)
        link = _link()
        assert client.post("/cuenta/correo/a.b.c/").status_code == 422
        assert client.post(link[:-3] + "xx/").status_code == 422
        with monkeypatch.context() as patch:
            patch.setattr("cauce.identity.infrastructure.mail.VERIFICATION_MAX_AGE", -1)
            assert client.post(link).status_code == 422
        User.objects.filter(pk=user.pk).update(email="nueva@ejemplo.com")
        assert client.post(link).status_code == 422

    def test_resend_is_limited(self, client: Client) -> None:
        self._signup(client)
        for _ in range(4):
            assert client.post("/cuenta/correo/").headers["Location"] == "/cuenta/correo/codigo/"
        assert "demasiados-correos" in client.post("/cuenta/correo/").headers["Location"]
        assert len(mail.outbox) == 5

    def test_code_after_signing_up(self, client: Client) -> None:
        data = {"full_name": "Ana", "email": "ana@ejemplo.com", "next": "/cuenta/"}
        form = {**data, "password1": PASSWORD, "password2": PASSWORD}
        assert client.post("/registro/", form).headers["Location"] == "/cuenta/correo/codigo/"
        page = client.get("/cuenta/correo/codigo/").content.decode()
        assert 'href="/cuenta/">hazlo después' in page
        code, path = _code(), "/cuenta/correo/codigo/"
        assert _type(client, _other(code), path)[0] == 422
        assert _type(client, code, path) == (200, {"next": "/cuenta/"})
        assert User.objects.get().email_verified_at is not None
        assert client.get(path).headers["Location"] == "/cuenta/"

    def test_code_page_moves_on_if_the_button_was_used(self, client: Client) -> None:
        self._signup(client)
        Client().post(_link())
        assert client.get("/cuenta/correo/codigo/").headers["Location"] == "/espacios/"

    def test_signup_works_when_mail_is_limited(
        self, client: Client, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr("cauce.identity.domain.throttling.MAX_MAILS_PER_IP", 0)
        data = {"full_name": "Ana", "email": "ana@ejemplo.com"}
        form = {**data, "password1": PASSWORD, "password2": PASSWORD}
        assert client.post("/registro/", form).headers["Location"] == "/espacios/"

    def test_only_verified_people_invite(
        self, client: Client, make_user: MakeUser, settings: LazySettings
    ) -> None:
        user = make_user("ana@ejemplo.com", verified=False)
        client.force_login(user)
        client.post("/espacios/", {"name": "Equipo"})
        page = client.get("/e/equipo/miembros/").content.decode()
        assert "Confirma tu correo" in page

        def invite() -> str:
            data = {"email": "eva@ejemplo.com", "role": "editor"}
            return client.post("/e/equipo/miembros/invitar/", data, follow=True).content.decode()

        assert "Confirma tu correo antes de invitar" in invite()
        assert not mail.outbox
        settings.EMAIL_ENABLED = False
        assert "Compártele el enlace" in invite()
        settings.EMAIL_ENABLED = True
        User.objects.filter(pk=user.pk).update(email_verified_at=timezone.now())
        assert "Enviamos la invitación" in invite()
