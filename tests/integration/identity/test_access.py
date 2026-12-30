"""Alta, inicio de sesión con límite de intentos, verificación en dos pasos y contraseña."""

import re
import time

import pytest
from django.test import Client
from django.urls import reverse

from cauce.audit.infrastructure.models import AuditEvent
from cauce.identity.domain import totp
from cauce.identity.infrastructure.models import TotpDevice, User
from tests.conftest import PASSWORD, MakeUser, totp_secret

LOGIN = "/entrar/"
NEW_PASSWORD = "otra frase larga y distinta"


def _signup(client: Client, email: str, **extra: str) -> int:
    data = {
        "full_name": "Ana Pérez",
        "email": email,
        "password1": PASSWORD,
        "password2": PASSWORD,
        **extra,
    }
    return client.post("/registro/", data).status_code


@pytest.mark.django_db
class TestSignup:
    def test_creates_account_and_signs_in(self, client: Client) -> None:
        response = client.post(
            "/registro/",
            {
                "full_name": "Ana",
                "email": "Ana@Ejemplo.com",
                "password1": PASSWORD,
                "password2": PASSWORD,
            },
        )
        assert response.status_code == 302
        assert response["Location"] == "/cuenta/correo/codigo/"
        assert client.get("/espacios/").status_code == 200
        user = User.objects.get()
        assert user.email == "ana@ejemplo.com"
        assert user.password.startswith("md5$")  # en pruebas; Argon2 en producción
        assert AuditEvent.objects.filter(action="identity.account_created").count() == 1

    def test_rejects_existing_email_in_any_case(self, client: Client, make_user: MakeUser) -> None:
        make_user("ana@ejemplo.com")
        assert _signup(client, "ANA@ejemplo.com") == 422
        assert User.objects.count() == 1

    def test_rejects_weak_password(self, client: Client) -> None:
        status = _signup(client, "ana@ejemplo.com", password1="12345678", password2="12345678")
        assert status == 422
        assert not User.objects.exists()

    def test_limits_signups_per_ip(self, client: Client) -> None:
        for number in range(5):
            assert _signup(Client(), f"p{number}@ejemplo.com") == 302
        assert _signup(client, "sexta@ejemplo.com") == 429


@pytest.mark.django_db
class TestSignIn:
    def test_signs_in_and_ignores_foreign_next(self, client: Client, make_user: MakeUser) -> None:
        make_user("ana@ejemplo.com")
        response = client.post(
            LOGIN,
            {"email": "ANA@ejemplo.com", "password": PASSWORD, "next": "https://malo.example/"},
        )
        assert response["Location"] == "/espacios/"

    def test_wrong_password_does_not_reveal_if_account_exists(
        self, client: Client, make_user: MakeUser
    ) -> None:
        make_user("ana@ejemplo.com")
        wrong = client.post(LOGIN, {"email": "ana@ejemplo.com", "password": "no es"})
        unknown = client.post(LOGIN, {"email": "nadie@ejemplo.com", "password": "no es"})
        assert wrong.status_code == unknown.status_code == 422
        assert "El correo o la contraseña no son correctos." in wrong.content.decode()
        assert "El correo o la contraseña no son correctos." in unknown.content.decode()

    def test_blocks_after_five_failures(self, client: Client, make_user: MakeUser) -> None:
        make_user("ana@ejemplo.com")
        for _ in range(5):
            client.post(LOGIN, {"email": "ana@ejemplo.com", "password": "no es"})
        blocked = client.post(LOGIN, {"email": "ana@ejemplo.com", "password": PASSWORD})
        assert blocked.status_code == 429

    def test_logout_only_by_post(self, client: Client, make_user: MakeUser) -> None:
        client.force_login(make_user())
        assert client.get("/salir/").status_code == 405
        assert client.post("/salir/")["Location"] == reverse("identity:login")
        assert client.get("/cuenta/").status_code == 302

    def test_private_pages_ask_to_sign_in(self, client: Client) -> None:
        for url in ("/cuenta/", "/espacios/", "/e/cualquiera/"):
            response = client.get(url)
            assert response.status_code == 302
            assert response["Location"].startswith(f"{LOGIN}?next=")


def _enable_second_factor(client: Client, user: User) -> list[str]:
    page = client.get("/cuenta/verificacion/activar/")
    assert page.status_code == 200
    assert "<svg" in page.content.decode()
    secret = totp_secret(TotpDevice.objects.get(user=user))
    code = totp.code_at(secret, int(time.time() // totp.STEP_SECONDS))
    assert client.post("/cuenta/verificacion/activar/", {"code": code}).status_code == 302
    html = client.get("/cuenta/").content.decode()
    codes = re.findall(r"<code>([a-z0-9]{5}-[a-z0-9]{5})</code>", html)
    assert len(codes) == 10
    assert (
        re.findall(r"<code>[a-z0-9]{5}-[a-z0-9]{5}</code>", client.get("/cuenta/").content.decode())
        == []
    )
    return codes


@pytest.mark.django_db
class TestSecondFactor:
    def test_full_flow_with_app_and_backup_code(self, client: Client, make_user: MakeUser) -> None:
        user = make_user("ana@ejemplo.com")
        client.force_login(user)
        codes = _enable_second_factor(client, user)
        client.post("/salir/")

        response = client.post(LOGIN, {"email": "ana@ejemplo.com", "password": PASSWORD})
        assert response["Location"] == "/entrar/verificacion/"
        assert client.get("/cuenta/").status_code == 302  # aún sin sesión
        assert client.post("/entrar/verificacion/", {"code": "000000"}).status_code == 422
        assert client.post("/entrar/verificacion/", {"code": codes[0].upper()}).status_code == 302
        assert client.get("/cuenta/").status_code == 200

        # El mismo código de respaldo no sirve dos veces.
        client.post("/salir/")
        client.post(LOGIN, {"email": "ana@ejemplo.com", "password": PASSWORD})
        assert client.post("/entrar/verificacion/", {"code": codes[0]}).status_code == 422

    def test_app_code_cannot_be_replayed(self, client: Client, make_user: MakeUser) -> None:
        user = make_user("ana@ejemplo.com")
        client.force_login(user)
        _enable_second_factor(client, user)
        client.post("/salir/")
        device = TotpDevice.objects.get(user=user)
        # El código de la activación ya se usó: el mismo paso no se acepta otra vez.
        code = totp.code_at(totp_secret(device), device.last_used_step or 0)
        client.post(LOGIN, {"email": "ana@ejemplo.com", "password": PASSWORD})
        assert client.post("/entrar/verificacion/", {"code": code}).status_code == 422

    def test_challenge_without_password_step_goes_to_login(self, client: Client) -> None:
        assert client.get("/entrar/verificacion/")["Location"] == LOGIN

    def test_disable_needs_the_password(self, client: Client, make_user: MakeUser) -> None:
        user = make_user()
        client.force_login(user)
        _enable_second_factor(client, user)
        client.post("/cuenta/verificacion/desactivar/", {"password": "no es"})
        assert TotpDevice.objects.filter(user=user).exists()
        client.post("/cuenta/verificacion/desactivar/", {"password": PASSWORD})
        assert not TotpDevice.objects.filter(user=user).exists()

    def test_regenerate_codes_needs_the_password(self, client: Client, make_user: MakeUser) -> None:
        user = make_user()
        client.force_login(user)
        old = _enable_second_factor(client, user)
        client.post("/cuenta/verificacion/codigos/", {"password": PASSWORD})
        html = client.get("/cuenta/").content.decode()
        new = re.findall(r"<code>([a-z0-9]{5}-[a-z0-9]{5})</code>", html)
        assert len(new) == 10
        assert set(new).isdisjoint(old)


@pytest.mark.django_db
def test_change_password(client: Client, make_user: MakeUser) -> None:
    user = make_user("ana@ejemplo.com")
    client.force_login(user)
    data = {"current": "no es", "password1": NEW_PASSWORD, "password2": NEW_PASSWORD}
    assert client.post("/cuenta/contrasena/", data).status_code == 422
    data["current"] = PASSWORD
    assert client.post("/cuenta/contrasena/", data).status_code == 302
    assert client.get("/cuenta/").status_code == 200  # esta sesión sigue abierta
    client.post("/salir/")
    response = client.post(LOGIN, {"email": "ana@ejemplo.com", "password": NEW_PASSWORD})
    assert response.status_code == 302


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("path", "data"),
    [
        ("/cuenta/contrasena/", {"password1": NEW_PASSWORD, "password2": NEW_PASSWORD}),
        ("/cuenta/verificacion/desactivar/", {}),
    ],
)
def test_a_stolen_session_cannot_guess_the_password(
    client: Client, make_user: MakeUser, path: str, data: dict[str, str]
) -> None:
    client.force_login(make_user("ana@ejemplo.com"))
    for _ in range(5):
        client.post(path, {**data, "current": "no es", "password": "no es"})
    blocked = client.post(path, {**data, "current": PASSWORD, "password": PASSWORD}, follow=True)
    assert "Demasiados intentos" in blocked.content.decode()
    assert User.objects.get().check_password(PASSWORD)
