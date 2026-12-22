"""Recibir webhooks (PRODUCT.md, historias 13 y 15)."""

import json
import threading
from datetime import timedelta
from typing import Any

import pytest
from django.db import connection
from django.test import Client
from django.utils import timezone

from cauce.engine.infrastructure.models import Run, StepRun
from cauce.engine.interface import deps as engine_deps
from cauce.triggers.application.webhooks import receive
from cauce.triggers.domain import edge
from cauce.triggers.domain.signatures import sign_github, sign_standard
from cauce.triggers.infrastructure.models import InboundEvent, Trigger, WebhookTrigger
from cauce.triggers.interface import deps
from cauce.workflows.infrastructure.models import Workflow
from tests.integration.triggers.conftest import EDGE_SECRET, Setup

pytestmark = pytest.mark.django_db


@pytest.mark.django_db(transaction=True)  # el motor encola al confirmar
def test_accepted_webhook_starts_a_run_with_its_content(setup: Setup) -> None:
    info, secret = setup.webhook()
    response = setup.send(info, secret, {"total": 120}, x_origen="tienda", cookie="a=b")
    assert response.status_code == 202
    assert response.headers["x-cauce"] == "1"
    [run] = setup.runs()
    assert response.json() == {"status": "accepted", "run_id": str(run.id)}
    assert run.trigger_id == info.id
    assert run.input["body"] == {"total": 120}
    assert run.input["event_id"] == "msg_1"
    assert run.input["headers"]["x-origen"] == "tienda"
    assert not {"cookie", "webhook-signature", "host"} & set(run.input["headers"])
    assert InboundEvent.objects.get().run_id == run.id
    for key in ("inicio", "armar"):
        engine_deps.execute(StepRun.objects.get(run=run, node_key=key).id)
    assert StepRun.objects.get(run=run, node_key="armar").output == {"x": 120}


def test_repeated_event_is_discarded(setup: Setup) -> None:
    info, secret = setup.webhook()
    assert setup.send(info, secret).status_code == 202
    again = setup.send(info, secret)
    assert (again.status_code, again.json()) == (200, {"status": "duplicate"})
    assert setup.send(info, secret, event_id="msg_2").status_code == 202
    assert len(setup.runs()) == 2


@pytest.mark.parametrize("offset", [-301, 301])
def test_expired_signature_is_rejected_and_noted(setup: Setup, offset: int) -> None:
    info, secret = setup.webhook()
    ts = int(timezone.now().timestamp()) + offset
    # 1 s de margen por si cambia el segundo entre firmar y recibir.
    response = setup.send(info, secret, timestamp=ts + (1 if offset > 0 else -1))
    assert response.status_code == 401
    assert response.json()["code"] == "invalid_signature"
    assert setup.runs() == []
    assert "venció" in WebhookTrigger.objects.get().last_rejection


def test_wrong_secret_leaves_no_trace_but_the_note(setup: Setup) -> None:
    info, _ = setup.webhook()
    _, other_secret = setup.webhook()
    assert setup.send(info, other_secret).status_code == 401
    first = WebhookTrigger.objects.get(trigger_id=info.id).last_rejected_at
    assert first
    assert setup.send(info, other_secret).status_code == 401
    # Como mucho una escritura por minuto.
    assert WebhookTrigger.objects.get(trigger_id=info.id).last_rejected_at == first
    assert not InboundEvent.objects.exists()


def test_body_limits_and_formats(setup: Setup) -> None:
    info, secret = setup.webhook()
    assert setup.send(info, secret, raw=b"x" * (256 * 1024 + 1)).status_code == 413
    bad = setup.send(info, secret, raw=b"{no", event_id="malo")
    assert (bad.status_code, bad.json()["code"]) == (400, "invalid_body")
    deep = setup.send(info, secret, raw=b"[" * 200_000, event_id="hondo")
    assert deep.status_code == 400
    text = setup.send(info, secret, raw=b"hola\x00\xff", content_type="text/plain", event_id="t")
    assert text.status_code == 202
    assert setup.send(info, secret, raw=b"", event_id="vacio").status_code == 202
    bodies = [run.input["body"] for run in setup.runs()]
    assert bodies == ["hola\ufffd", None]


def test_unknown_disabled_and_wrong_method(setup: Setup) -> None:
    info, secret = setup.webhook()
    assert info.webhook
    assert Client().post("/h/no-existe-este-webhook").status_code == 404
    assert Client().get(f"/h/{info.webhook.public_id}").status_code == 405
    Trigger.objects.update(enabled=False)
    assert setup.send(info, secret).status_code == 404


@pytest.mark.parametrize("status", ["paused", "archived"])
def test_inactive_workflow_does_not_consume_the_event(setup: Setup, status: str) -> None:
    info, secret = setup.webhook()
    setup.set_status(status)
    response = setup.send(info, secret)
    assert (response.status_code, response.json()["code"]) == (409, "workflow_inactive")
    assert not InboundEvent.objects.exists()
    setup.set_status("active")
    assert setup.send(info, secret).status_code == 202  # el mismo evento, reenviado


def test_github_mode_ignores_the_unsigned_delivery_id(setup: Setup) -> None:
    info, secret = setup.webhook("github")
    assert info.webhook
    body = b'{"action": "opened"}'
    for delivery, expected in (("1", 202), ("2", 200)):
        response = Client().post(
            f"/h/{info.webhook.public_id}",
            data=body,
            content_type="application/json",
            headers={
                "x-hub-signature-256": sign_github(secret, body),
                "x-github-delivery": delivery,
            },
        )
        assert response.status_code == expected


@pytest.mark.django_db(transaction=True)
def test_concurrent_duplicates_start_one_run(setup: Setup) -> None:
    info, secret = setup.webhook()
    assert info.webhook
    public_id, body, now = info.webhook.public_id, b"{}", timezone.now()
    ts = int(now.timestamp())
    headers = {
        "webhook-id": "msg_1",
        "webhook-timestamp": str(ts),
        "webhook-signature": sign_standard(secret, "msg_1", ts, body),
    }
    barrier, results = threading.Barrier(8), []

    def send() -> None:
        try:
            barrier.wait()
            accepted = receive(
                public_id,
                headers,
                body,
                received_at=now,
                now=now,
                store=deps.store,
                cipher=deps.cipher(),
            )
            results.append(accepted.duplicate)
        finally:
            connection.close()

    threads = [threading.Thread(target=send) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(results) == [False] + [True] * 7
    assert Run.objects.count() == 1


# Entrega desde el buzón


def _deliver(setup: Setup, info: Any, secret: str, *, age_s: int, edge_secret: str) -> Any:
    """Como lo hace el Worker: el mensaje original, guardado hace `age_s` segundos."""
    assert info.webhook
    body, now = json.dumps({"total": 5}).encode(), timezone.now()
    received = now - timedelta(seconds=age_s)
    sent_ts, received_ms = int(received.timestamp()), str(int(received.timestamp() * 1000))
    ts = int(now.timestamp())
    return Client().post(
        f"/h/{info.webhook.public_id}",
        data=body,
        content_type="application/json",
        headers={
            "webhook-id": "msg_dormido",
            "webhook-timestamp": str(sent_ts),
            "webhook-signature": sign_standard(secret, "msg_dormido", sent_ts, body),
            "x-cauce-edge-received": received_ms,
            "x-cauce-edge-timestamp": str(ts),
            "x-cauce-edge-signature": edge.sign(
                edge_secret, "deliver", ts, info.webhook.public_id, received_ms, body=body
            ),
        },
    )


def test_message_that_waited_in_the_edge_is_still_valid(setup: Setup, settings: Any) -> None:
    settings.EDGE_SECRET = EDGE_SECRET
    info, secret = setup.webhook()
    response = _deliver(setup, info, secret, age_s=3600, edge_secret=EDGE_SECRET)
    assert response.status_code == 202
    assert not [h for h in setup.runs()[0].input["headers"] if h.startswith("x-cauce")]


@pytest.mark.parametrize("configured", ["", EDGE_SECRET])
def test_nobody_else_can_backdate_a_message(setup: Setup, settings: Any, configured: str) -> None:
    settings.EDGE_SECRET = configured
    info, secret = setup.webhook()
    response = _deliver(setup, info, secret, age_s=3600, edge_secret="otro" * 10)
    # 403: el buzón lo conserva, porque el problema es de configuración.
    assert (response.status_code, response.json()["code"]) == (403, "invalid_edge_signature")
    assert setup.runs() == []


def test_deleting_the_workflow_removes_triggers_but_not_other_events(setup: Setup) -> None:
    info, secret = setup.webhook()
    setup.send(info, secret)
    Run.objects.all().delete()
    Workflow.objects.filter(id=setup.workflow_id).delete()
    assert not InboundEvent.objects.exists()
