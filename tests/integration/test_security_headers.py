"""CSP y demás cabeceras, IP de confianza y Turnstile en el registro."""

import re
from pathlib import Path

import httpx
import pytest
from django.http import HttpResponse
from django.test import Client, RequestFactory, override_settings
from pydantic import ValidationError

from cauce.audit.infrastructure.models import AuditEvent
from cauce.identity.infrastructure import turnstile
from cauce.identity.infrastructure.models import User
from cauce.shared.interface.request_meta import client_ip
from cauce.shared.interface.security import SecurityHeadersMiddleware, content_security_policy
from config.settings.env import Env
from tests.conftest import PASSWORD, MakeUser

TEMPLATES = Path("ui/templates")
SIGNUP = {
    "full_name": "Ana",
    "email": "ana@ejemplo.com",
    "password1": PASSWORD,
    "password2": PASSWORD,
}


def test_every_page_has_a_strict_policy(client: Client, db: None) -> None:
    for path in ("/", "/entrar/", "/registro/", "/no-existe/", "/health/live"):
        response = client.get(path)
        policy = response["Content-Security-Policy"]
        assert "default-src 'none'" in policy
        assert "unsafe" not in policy
        assert "https:" not in policy  # nada de otros sitios
        assert "camera=()" in response["Permissions-Policy"]
        assert "no-store" in response["Cache-Control"]


def test_policy_respects_what_the_response_already_decided() -> None:
    def view(_request: object) -> HttpResponse:
        return HttpResponse(headers={"Cache-Control": "public, max-age=60"})

    response = SecurityHeadersMiddleware(view)(RequestFactory().get("/"))
    assert response["Cache-Control"] == "public, max-age=60"


def test_templates_have_nothing_the_policy_would_block() -> None:
    """Ni estilos, ni scripts, ni manejadores en línea; solo htmx y Turnstile como scripts."""
    inline = re.compile(r"""\sstyle=|\son[a-z]+=["']|<style|["']javascript:|hx-on""", re.IGNORECASE)
    for template in TEMPLATES.rglob("*.html"):
        if template.parent.name == "email":
            continue
        text = template.read_text(encoding="utf-8")
        assert not inline.search(text), template
        for tag in re.findall(r"<script[^>]*>", text):
            assert "src=" in tag, template


def test_extra_sources_add_to_the_policy() -> None:
    policy = content_security_policy(
        {"script-src": "https://uno.example", "frame-src": "https://b"}
    )
    assert "script-src 'self' https://uno.example;" in policy
    assert policy.endswith("frame-src https://b")


class TestClientIp:
    def test_forwarded_for_is_ignored(self) -> None:
        request = RequestFactory().get("/", headers={"X-Forwarded-For": "1.2.3.4"})
        assert client_ip(request) == "127.0.0.1"

    @override_settings(CLIENT_IP_HEADER="CF-Connecting-IP")
    def test_trusted_header_wins_and_must_be_an_address(self) -> None:
        def ip(value: str) -> str:
            return client_ip(RequestFactory().get("/", headers={"CF-Connecting-IP": value}))

        assert ip("203.0.113.9") == "203.0.113.9"
        assert ip("2001:DB8::1") == "2001:db8::1"
        assert ip("<script>") == "127.0.0.1"
        assert ip("1.1.1.1, 2.2.2.2") == "127.0.0.1"

    def test_forged_addresses_do_not_escape_the_signup_limit(self, db: None) -> None:
        for number in range(6):
            response = Client().post(
                "/registro/",
                {**SIGNUP, "email": f"p{number}@ejemplo.com"},
                headers={"X-Forwarded-For": f"10.0.0.{number}"},
            )
        assert response.status_code == 429
        assert set(AuditEvent.objects.values_list("ip", flat=True)) == {"127.0.0.1"}


def _env(**values: object) -> Env:
    base = {"django_secret_key": "x", "database_url": "x", "encryption_keys": "x"}
    return Env(_env_file=None, **{**base, **values})  # type: ignore[arg-type,call-arg]


def test_settings_reject_unsafe_or_incomplete_values() -> None:
    with pytest.raises(ValidationError, match="CLIENT_IP_HEADER"):
        _env(client_ip_header="X-Forwarded-For")
    with pytest.raises(ValidationError, match="van juntas"):
        _env(turnstile_site_key="1x")
    assert _env(client_ip_header="CF-Connecting-IP").client_ip_header == "CF-Connecting-IP"


class TestTurnstile:
    @pytest.fixture
    def verdict(self, monkeypatch: pytest.MonkeyPatch, settings: object) -> list[tuple[str, ...]]:
        calls: list[tuple[str, ...]] = []

        def fake(secret: str, token: str, ip: str) -> bool:
            calls.append((secret, token, ip))
            return token == "bueno"

        monkeypatch.setattr(turnstile, "is_human", fake)
        return calls

    @override_settings(TURNSTILE_SITE_KEY="clave-publica", TURNSTILE_SECRET_KEY="clave-secreta")
    def test_signup_needs_the_check(
        self, client: Client, db: None, verdict: list[tuple[str, ...]]
    ) -> None:
        page = client.get("/registro/")
        html = page.content.decode()
        assert 'data-sitekey="clave-publica"' in html
        assert "clave-secreta" not in html
        policy = page["Content-Security-Policy"]
        assert f"script-src 'self' {turnstile.ORIGIN}" in policy
        assert f"frame-src {turnstile.ORIGIN}" in policy
        assert turnstile.ORIGIN not in client.get("/entrar/")["Content-Security-Policy"]

        rejected = client.post("/registro/", SIGNUP)
        assert rejected.status_code == 422
        assert "eres una persona" in rejected.content.decode()
        assert not User.objects.exists()

        accepted = client.post("/registro/", {**SIGNUP, turnstile.FIELD: "bueno"})
        assert accepted.status_code == 302
        assert verdict[-1] == ("clave-secreta", "bueno", "127.0.0.1")

    @override_settings(TURNSTILE_SITE_KEY="a", TURNSTILE_SECRET_KEY="b")
    def test_without_the_check_nobody_learns_which_accounts_exist(
        self, client: Client, make_user: MakeUser, verdict: list[tuple[str, ...]]
    ) -> None:
        make_user("ana@ejemplo.com")
        assert "Ya existe" not in client.post("/registro/", SIGNUP).content.decode()

    @pytest.mark.parametrize(
        ("answer", "expected"),
        [
            (httpx.Response(200, json={"success": True}), True),
            (httpx.Response(200, json={"success": False, "error-codes": ["x"]}), False),
            (httpx.Response(200, json=["raro"]), False),
            (httpx.Response(502, text="<html>"), False),
        ],
    )
    def test_reads_cloudflares_answer(self, answer: httpx.Response, expected: bool) -> None:
        seen: list[bytes] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen.append(request.content)
            return answer

        found = turnstile.is_human("s", "t", "1.1.1.1", transport=httpx.MockTransport(handler))
        assert found is expected
        assert seen == [b"secret=s&response=t&remoteip=1.1.1.1"]

    def test_fails_closed(self) -> None:
        def down(_request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("sin red")

        assert not turnstile.is_human("s", "t", "", transport=httpx.MockTransport(down))
        assert not turnstile.is_human("s", "", "")
        assert not turnstile.is_human("s", "x" * 3000, "")
