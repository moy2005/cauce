"""Cada plugin incluido, con dobles de los puertos."""

from typing import Any, ClassVar

import pytest

from cauce.plugins.api import (
    PLUGINS,
    ConfigError,
    PermanentError,
    StopBranch,
    TransientError,
    WaitFor,
)
from cauce.plugins.application.builtin.email import SERVICES
from cauce.plugins.application.responses import check
from cauce.plugins.domain.contract import HttpResponse
from tests.unit.plugins.fakes import FakeHttp, FakeSmtp, FakeTables, make_ctx


def run(key: str, config: dict[str, Any], **ctx: Any) -> dict[str, Any]:
    plugin = PLUGINS[key].plugin
    assert plugin is not None
    return plugin().run(config, make_ctx(**ctx))


class TestCore:
    def test_transform_and_set_variables(self) -> None:
        assert run("transform", {"output": {"a": [1]}}) == {"a": [1]}
        assert run("set_variables", {"values": {"x": 1}}) == {"x": 1}

    @pytest.mark.parametrize(
        ("value", "expected"), [(1, True), ("", False), ([], False), ("si", True)]
    )
    def test_condition(self, value: Any, expected: bool) -> None:
        assert run("condition", {"value": value}) == {"result": expected}

    def test_filter_stops_the_branch(self) -> None:
        assert run("filter", {"value": True}) == {"passed": True}
        with pytest.raises(StopBranch):
            run("filter", {"value": 0})

    def test_wait_asks_the_engine_to_come_back_later(self) -> None:
        with pytest.raises(WaitFor) as wait:
            run("wait", {"seconds": 5})
        assert (wait.value.seconds, wait.value.output) == (5, {"waited_s": 5})
        with pytest.raises(ConfigError):
            run("wait", {"seconds": 901})


class TestHttpRequest:
    def test_request_with_bearer_and_idempotency_key(self) -> None:
        http = FakeHttp()
        out = run(
            "http_request",
            {"method": "POST", "url": "https://api.ejemplo.com/x", "body": {"a": 1}},
            http=http,
            credential={"token": "secreto"},
            provider="http_bearer",
        )
        assert out == {
            "status": 200,
            "headers": {"content-type": "application/json"},
            "body": {"ok": True},
        }
        call = http.calls[0]
        assert call["headers"]["Authorization"] == "Bearer secreto"
        assert call["headers"]["Idempotency-Key"] == "ejecucion-1:paso:1"
        assert call["json"] == {"a": 1}

    def test_header_and_basic_credentials(self) -> None:
        http = FakeHttp()
        run(
            "http_request",
            {"url": "https://a.com"},
            http=http,
            credential={"header_name": "X-Key", "header_value": "v"},
            provider="http_header",
        )
        assert http.calls[0]["headers"]["X-Key"] == "v"
        run(
            "http_request",
            {"url": "https://a.com"},
            http=http,
            credential={"username": "u", "password": "p"},
            provider="http_basic",
        )
        assert http.calls[1]["auth"] == ("u", "p")

    def test_errors_follow_the_status(self) -> None:
        with pytest.raises(PermanentError):
            run("http_request", {"url": "https://a.com"}, http=FakeHttp(status=404))
        out = run(
            "http_request",
            {"url": "https://a.com", "fail_on_error": False},
            http=FakeHttp(status=404, body=b"no", headers={}),
        )
        assert out["status"] == 404
        assert out["body"] == "no"
        with pytest.raises(TransientError):
            run("http_request", {"url": "https://a.com"}, http=FakeHttp(status=503))


class TestResponses:
    def test_classification(self) -> None:
        ok = HttpResponse(201, {}, b"")
        assert check(ok, "X") is ok
        with pytest.raises(TransientError) as slow:
            check(HttpResponse(429, {"retry-after": "7"}, b""), "X")
        assert slow.value.retry_after == 7
        with pytest.raises(PermanentError, match="credencial"):
            check(HttpResponse(401, {}, b""), "X")
        with pytest.raises(PermanentError):
            check(HttpResponse(422, {}, b""), "X")


class TestMessaging:
    def test_slack(self) -> None:
        http = FakeHttp(body=b"ok", headers={})
        assert run(
            "slack_message",
            {"text": "Hola"},
            http=http,
            credential={"webhook_url": "https://hooks.slack.com/x"},
            provider="slack",
        ) == {"sent": True}
        assert http.calls[0]["json"] == {"text": "Hola"}

    def test_discord_waits_for_the_message_id(self) -> None:
        http = FakeHttp(body=b'{"id": "99"}')
        out = run(
            "discord_message",
            {"content": "Hola", "username": "Cauce"},
            http=http,
            credential={"webhook_url": "https://discord.com/api/webhooks/1/x"},
            provider="discord",
        )
        assert out == {"message_id": "99"}
        assert http.calls[0]["params"] == {"wait": "true"}
        assert http.calls[0]["json"]["username"] == "Cauce"

    def test_telegram(self) -> None:
        http = FakeHttp(body=b'{"ok": true, "result": {"message_id": 5}}')
        out = run(
            "telegram_message",
            {"chat_id": "123", "text": "Hola", "parse_mode": "HTML"},
            http=http,
            credential={"bot_token": "1:abc"},
            provider="telegram",
        )
        assert out == {"message_id": 5}
        assert http.calls[0]["url"] == "https://api.telegram.org/bot1:abc/sendMessage"

    def test_github_issue(self) -> None:
        http = FakeHttp(
            status=201, body=b'{"number": 7, "html_url": "https://github.com/a/b/issues/7"}'
        )
        out = run(
            "github_issue",
            {"repository": "a/b", "title": "Falla", "labels": ["bug"]},
            http=http,
            credential={"token": "ghp"},
            provider="github",
        )
        assert out == {"number": 7, "url": "https://github.com/a/b/issues/7"}
        assert http.calls[0]["url"] == "https://api.github.com/repos/a/b/issues"

    @pytest.mark.parametrize("repository", ["a/../../user", "a/b/c", "../b", "a/b{{"])
    def test_github_repository_cannot_escape(self, repository: str) -> None:
        with pytest.raises(ConfigError):
            run(
                "github_issue",
                {"repository": repository, "title": "x"},
                credential={"token": "t"},
                provider="github",
            )

    def test_missing_credential(self) -> None:
        with pytest.raises(ConfigError):
            run("slack_message", {"text": "Hola"})


class TestEmail:
    MAIL: ClassVar[dict[str, str]] = {
        "sender": "Ventas <v@ejemplo.com>",
        "to": "a@b.com, c@d.com",
        "subject": "S",
        "text": "T",
        "html": "<p>T</p>",
    }

    @pytest.mark.parametrize(
        ("service", "url", "field"),
        [
            ("resend", "https://api.resend.com/emails", "html"),
            ("brevo", "https://api.brevo.com/v3/smtp/email", "htmlContent"),
            ("postmark", "https://api.postmarkapp.com/email", "HtmlBody"),
        ],
    )
    def test_email_apis(self, service: str, url: str, field: str) -> None:
        http = FakeHttp(body=b'{"id": "r1", "messageId": "b1", "MessageID": "p1"}')
        out = run(
            "send_email",
            self.MAIL,
            http=http,
            credential={"service": service, "api_key": "k"},
            provider="email_api",
        )
        assert out["sent"] is True
        assert out["recipients"] == 2
        assert out["id"]
        assert http.calls[0]["url"] == url
        assert field in http.calls[0]["json"]
        assert set(SERVICES) == {"resend", "brevo", "postmark"}

    def test_smtp(self) -> None:
        smtp = FakeSmtp()
        out = run("send_email", self.MAIL, smtp=smtp, credential={"host": "h"}, provider="smtp")
        assert out == {"sent": True, "recipients": 2}
        assert smtp.sent[0][1].to == ("a@b.com", "c@d.com")

    @pytest.mark.parametrize("to", ["", "no-es-correo", ",".join(["a@b.com"] * 21)])
    def test_bad_recipients(self, to: str) -> None:
        with pytest.raises(ConfigError):
            run("send_email", {**self.MAIL, "to": to}, credential={"host": "h"}, provider="smtp")


class TestDatastore:
    def test_insert_and_query(self) -> None:
        tables = FakeTables()
        run("datastore_insert", {"table": "clientes", "values": {"plan": "pro"}}, tables=tables)
        run("datastore_insert", {"table": "clientes", "values": {"plan": "free"}}, tables=tables)
        out = run("datastore_query", {"table": "clientes", "where": {"plan": "pro"}}, tables=tables)
        assert out["count"] == 1
        assert out["rows"][0]["values"] == {"plan": "pro"}
