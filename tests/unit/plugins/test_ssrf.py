"""Suite SSRF: ninguna petición de un flujo llega a la red interna (PLAN.md §6, ADR 0006)."""

import smtplib
import ssl
from typing import Any, ClassVar

import httpx
import pytest

from cauce.plugins.api import Email, PermanentError, TransientError
from cauce.plugins.infrastructure.http import MAX_REDIRECTS, SafeHttpClient
from cauce.plugins.infrastructure.network import BlockedDestinationError, is_public, safe_address
from cauce.plugins.infrastructure.smtp import SafeSmtpSender, build_message

PUBLIC = "93.184.215.14"

INTERNAL = [
    "127.0.0.1",
    "127.255.255.254",
    "10.0.0.1",
    "172.16.0.1",
    "192.168.1.1",
    "169.254.169.254",  # metadatos de la nube
    "100.64.0.1",  # CGNAT
    "0.0.0.0",  # noqa: S104
    "255.255.255.255",
    "224.0.0.1",
    "198.18.0.1",
    "192.0.2.1",
    "::1",
    "::",
    "fe80::1",
    "fc00::1",
    "fd12:3456::1",
    "ff02::1",
    "::ffff:127.0.0.1",
    "::ffff:169.254.169.254",
    "64:ff9b::7f00:1",  # NAT64 de 127.0.0.1
    "2002:7f00:1::1",  # 6to4 de 127.0.0.1
]


@pytest.mark.parametrize("address", INTERNAL)
def test_internal_addresses_are_not_public(address: str) -> None:
    assert not is_public(address)


@pytest.mark.parametrize("address", [PUBLIC, "8.8.8.8", "2606:4700:4700::1111"])
def test_public_addresses(address: str) -> None:
    assert is_public(address)


def resolver_for(mapping: dict[str, list[str]]) -> Any:
    def resolve(host: str, _port: int) -> list[str]:
        return mapping.get(host, [PUBLIC])

    return resolve


class TestSafeAddress:
    @pytest.mark.parametrize(
        "host", ["127.1", "0x7f000001", "2130706433", "017700000001", "0177.0.0.1", "[::1]"]
    )
    def test_odd_spellings_of_localhost(self, host: str) -> None:
        with pytest.raises(BlockedDestinationError):
            safe_address(host, 80, resolver_for({}))

    def test_a_name_that_resolves_inside_is_blocked(self) -> None:
        with pytest.raises(BlockedDestinationError):
            safe_address(
                "interno.ejemplo.com", 80, resolver_for({"interno.ejemplo.com": ["10.1.2.3"]})
            )

    def test_any_internal_answer_blocks_dns_rebinding_tricks(self) -> None:
        resolve = resolver_for({"mixto.ejemplo.com": [PUBLIC, "127.0.0.1"]})
        with pytest.raises(BlockedDestinationError):
            safe_address("mixto.ejemplo.com", 80, resolve)

    def test_no_answer_is_transient(self) -> None:
        with pytest.raises(TransientError):
            safe_address("nada.ejemplo.com", 80, resolver_for({"nada.ejemplo.com": []}))

    def test_public_name(self) -> None:
        assert safe_address("ejemplo.com", 443, resolver_for({})) == PUBLIC


class Recorder:
    """Transporte falso: guarda cada petición y responde según la ruta."""

    def __init__(self, routes: dict[str, httpx.Response] | None = None) -> None:
        self.requests: list[httpx.Request] = []
        self.routes = routes or {}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        key = f"{request.headers['host']}{request.url.path}"
        return self.routes.get(key, httpx.Response(200, json={"ok": True}))


def client(
    recorder: Recorder, mapping: dict[str, list[str]] | None = None, **kw: Any
) -> SafeHttpClient:
    return SafeHttpClient(
        resolver=resolver_for(mapping or {}), transport=httpx.MockTransport(recorder), **kw
    )


class TestSafeHttpClient:
    def test_connects_to_the_checked_ip_keeping_host_and_sni(self) -> None:
        rec = Recorder()
        response = client(rec).request("GET", "https://api.ejemplo.com/v1?x=1", params={"y": "2"})
        assert response.status == 200
        sent = rec.requests[0]
        assert sent.url.host == PUBLIC
        assert sent.headers["host"] == "api.ejemplo.com"
        assert sent.extensions["sni_hostname"] == "api.ejemplo.com"
        assert sent.url.params["y"] == "2"

    @pytest.mark.parametrize(
        "url",
        [
            "http://127.0.0.1/",
            "http://localhost.interno/",
            "http://169.254.169.254/latest/meta-data/",
            "http://[::1]:8000/",
            "http://[::ffff:127.0.0.1]/",
            "http://0/",
            "http://2130706433/",
            "file:///etc/passwd",
            "gopher://ejemplo.com/",
            "ftp://ejemplo.com/",
            "http://usuario:clave@ejemplo.com/",
            "http:///sin-host",
        ],
    )
    def test_blocked_urls_never_reach_the_network(self, url: str) -> None:
        rec = Recorder()
        with pytest.raises(BlockedDestinationError):
            client(rec, {"localhost.interno": ["127.0.0.1"]}).request("GET", url)
        assert rec.requests == []

    def test_each_redirect_is_checked_again(self) -> None:
        rec = Recorder(
            {"ejemplo.com/ir": httpx.Response(302, headers={"location": "http://169.254.169.254/"})}
        )
        with pytest.raises(BlockedDestinationError):
            client(rec).request("GET", "http://ejemplo.com/ir")
        assert len(rec.requests) == 1

    def test_redirect_to_another_host_drops_secrets(self) -> None:
        rec = Recorder({"a.com/ir": httpx.Response(307, headers={"location": "https://b.com/fin"})})
        client(rec).request(
            "POST",
            "https://a.com/ir",
            headers={"Authorization": "Bearer x", "Cookie": "c"},
            json={"a": 1},
        )
        final = rec.requests[1]
        assert final.headers["host"] == "b.com"
        assert "authorization" not in final.headers
        assert "cookie" not in final.headers
        assert final.method == "POST"  # 307 conserva el método

    def test_303_becomes_get_and_same_host_keeps_auth(self) -> None:
        rec = Recorder({"a.com/ir": httpx.Response(303, headers={"location": "/fin"})})
        client(rec).request(
            "POST", "https://a.com/ir", headers={"Authorization": "Bearer x"}, json={}
        )
        assert rec.requests[1].method == "GET"
        assert rec.requests[1].headers["authorization"] == "Bearer x"

    def test_redirect_limit(self) -> None:
        rec = Recorder({"a.com/ir": httpx.Response(302, headers={"location": "/ir"})})
        with pytest.raises(PermanentError, match="redirecciones"):
            client(rec).request("GET", "https://a.com/ir")
        assert len(rec.requests) == MAX_REDIRECTS + 1

    def test_response_size_limit(self) -> None:
        big = Recorder({"a.com/": httpx.Response(200, content=b"x" * 2048)})
        with pytest.raises(PermanentError, match="5 MB"):
            client(big, max_bytes=1024).request("GET", "https://a.com/")

    def test_network_errors_are_transient(self) -> None:
        def fail(_request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("caído")

        def slow(_request: httpx.Request) -> httpx.Response:
            raise httpx.ReadTimeout("lento")

        for handler, code in ((fail, "network"), (slow, "timeout")):
            http = SafeHttpClient(resolver=resolver_for({}), transport=httpx.MockTransport(handler))
            with pytest.raises(TransientError) as error:
                http.request("GET", "https://a.com/")
            assert error.value.code == code


class FakeSMTP:
    instances: ClassVar[list["FakeSMTP"]] = []
    fail: Exception | None = None

    def __init__(self, host: str, address: str, port: int, timeout: float) -> None:
        self.args = (host, address, port, timeout)
        self.calls: list[str] = []
        FakeSMTP.instances.append(self)

    def __enter__(self) -> "FakeSMTP":
        return self

    def __exit__(self, *_exc: object) -> None:
        return None

    def starttls(self, context: object) -> None:
        self.calls.append("starttls")

    def login(self, user: str, password: str) -> None:
        if FakeSMTP.fail:
            raise FakeSMTP.fail
        self.calls.append(f"login:{user}")

    def send_message(self, message: object) -> None:
        self.calls.append("send")


MAIL = Email("v@ejemplo.com", ("a@b.com",), "Asunto", "Texto", "<p>Texto</p>")


class TestSmtp:
    def setup_method(self) -> None:
        FakeSMTP.instances, FakeSMTP.fail = [], None

    def test_sends_through_the_checked_ip(self) -> None:
        sender = SafeSmtpSender(resolver=resolver_for({}), factory=FakeSMTP)
        sender.send(
            {"host": "smtp.ejemplo.com", "port": "587", "username": "u", "password": "p"}, MAIL
        )
        smtp = FakeSMTP.instances[0]
        assert smtp.args[:3] == ("smtp.ejemplo.com", PUBLIC, 587)
        assert smtp.calls == ["starttls", "login:u", "send"]

    def test_internal_mail_server_is_blocked(self) -> None:
        sender = SafeSmtpSender(
            resolver=resolver_for({"mail.local": ["10.0.0.5"]}), factory=FakeSMTP
        )
        with pytest.raises(BlockedDestinationError):
            sender.send({"host": "mail.local", "username": "u", "password": "p"}, MAIL)
        assert FakeSMTP.instances == []

    @pytest.mark.parametrize(
        ("error", "kind"),
        [
            (smtplib.SMTPAuthenticationError(535, b"no"), PermanentError),
            (smtplib.SMTPRecipientsRefused({}), PermanentError),
            (smtplib.SMTPServerDisconnected("se fue"), TransientError),
            (OSError("red"), TransientError),
        ],
    )
    def test_errors_are_typed(self, error: Exception, kind: type[Exception]) -> None:
        FakeSMTP.fail = error
        sender = SafeSmtpSender(resolver=resolver_for({}), factory=FakeSMTP)
        with pytest.raises(kind):
            sender.send({"host": "smtp.ejemplo.com", "username": "u", "password": "p"}, MAIL)

    def test_message_has_text_and_html(self) -> None:
        message = build_message(MAIL)
        assert message["To"] == "a@b.com"
        assert {part.get_content_type() for part in message.iter_parts()} == {
            "text/plain",
            "text/html",
        }


def test_tls_is_verified_and_loaded_once_only_when_used(monkeypatch: pytest.MonkeyPatch) -> None:
    from cauce.plugins.infrastructure import http as module

    module._tls.cache_clear()
    loads: list[ssl.SSLContext] = []
    real = httpx.create_ssl_context

    def counted(**kwargs: Any) -> ssl.SSLContext:
        loads.append(real(**kwargs))
        return loads[-1]

    monkeypatch.setattr(httpx, "create_ssl_context", counted)
    first, second = SafeHttpClient(), SafeHttpClient()
    assert loads == []
    assert first._client is not second._client  # las cookies de un paso no pasan a otro
    assert len(loads) == 1
    assert loads[0].verify_mode == ssl.CERT_REQUIRED
    assert loads[0].check_hostname
    module._tls.cache_clear()
