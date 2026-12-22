"""Recuperar la contraseña y confirmar el correo, con los enlaces que llegan de verdad."""

import re

import pytest
from django.conf import LazySettings
from django.core import mail
from django.test import Client
from django.utils import timezone

from cauce.identity.infrastructure.models import User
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


def _ask(client: Client, email: str) -> int:
    return client.post("/recuperar/", {"email": email}).status_code


def _save(client: Client, link: str, password: str = NEW) -> int:
    return client.post(link, {"password1": password, "password2": password}).status_code


class TestReset:
    def test_full_flow(self, client: Client, make_user: MakeUser) -> None:
        user = make_user("ana@ejemplo.com", verified=False)
        other = Client()
        other.force_login(user)
        assert "¿Olvidaste tu contraseña?" in client.get("/entrar/").content.decode()
        assert _ask(client, "ANA@ejemplo.com") == 200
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
        known = client.post("/recuperar/", {"email": "ana@ejemplo.com"}).content.decode()
        unknown = client.post("/recuperar/", {"email": "eva@ejemplo.com"}).content.decode()
        assert known.replace("ana@", "eva@") == unknown
        assert len(mail.outbox) == 1

    @pytest.mark.parametrize("email", ["ana@ejemplo.com", "nadie@ejemplo.com"])
    def test_limits_mails_even_if_the_account_does_not_exist(
        self, client: Client, make_user: MakeUser, email: str
    ) -> None:
        make_user("ana@ejemplo.com")
        assert [_ask(client, email) for _ in range(4)] == [200, 200, 200, 429]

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
        assert _ask(client, "ana@ejemplo.com") == 200
        assert not mail.outbox

    def test_hidden_without_mail(self, client: Client, settings: LazySettings) -> None:
        settings.EMAIL_ENABLED = False
        assert client.get("/recuperar/").status_code == 404
        assert "¿Olvidaste" not in client.get("/entrar/").content.decode()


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
        for _ in range(2):
            assert "correo-enviado" in client.post("/cuenta/correo/").headers["Location"]
        assert "demasiados-correos" in client.post("/cuenta/correo/").headers["Location"]
        assert len(mail.outbox) == 3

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
