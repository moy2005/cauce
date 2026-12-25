"""Pantallas y API de disparadores, ejecución manual y pausa."""

import re
from io import StringIO
from typing import Any

import pytest
from django.core.management import CommandError, call_command
from django.test import Client, override_settings

from cauce.audit.infrastructure.models import AuditEvent
from cauce.shared.infrastructure.encryption import new_key
from cauce.triggers.domain.triggers import MAX_TRIGGERS
from cauce.triggers.infrastructure.models import CronTrigger, Trigger, WebhookTrigger
from cauce.triggers.interface import deps
from cauce.vault.infrastructure.models import Credential
from cauce.workflows.infrastructure.models import Workflow
from tests.integration.triggers.conftest import Setup

pytestmark = pytest.mark.django_db

SECRET = re.compile(r"whsec_[A-Za-z0-9+/=]{44}")


def _url(setup: Setup, path: str) -> str:
    return f"/e/{setup.slug}/{path}"


def _create_webhook(setup: Setup) -> tuple[Trigger, str]:
    response = setup.client.post(
        _url(setup, f"flujos/{setup.workflow_id}/disparadores/webhook/"),
        {"name": "Pedidos", "signature_mode": "standard"},
    )
    assert response.status_code == 302, response.content.decode()[:500]
    return Trigger.objects.get(), response.headers["location"]


def test_secret_is_shown_once_and_works(setup: Setup) -> None:
    trigger, url = _create_webhook(setup)
    page = setup.client.get(url).content.decode()
    match = SECRET.search(page)
    assert match
    assert not SECRET.search(setup.client.get(url).content.decode())
    assert bytes(WebhookTrigger.objects.get().secret_ciphertext).find(match.group(0).encode()) < 0
    assert match.group(0) not in str(list(AuditEvent.objects.values()))
    info = deps.store.get(setup.harness.workspace.id, trigger.id)
    assert info
    assert setup.send(info, match.group(0)).status_code == 202

    setup.client.post(f"{url}secreto/")
    renewed = SECRET.search(setup.client.get(url).content.decode())
    assert renewed
    assert renewed.group(0) != match.group(0)
    assert setup.send(info, match.group(0), event_id="msg_2").status_code == 401
    assert setup.send(info, renewed.group(0), event_id="msg_2").status_code == 202


def test_schedule_screen_shows_local_hours_and_field_errors(setup: Setup) -> None:
    url = _url(setup, f"flujos/{setup.workflow_id}/disparadores/horario/")
    data = {
        "name": "Reporte",
        "expression": "0 9 * * 8",
        "timezone": "America/Mexico_City",
        "overlap": "skip",
    }
    bad = setup.client.post(url, data)
    assert bad.status_code == 422
    assert "No entendemos ese horario" in bad.content.decode()
    assert "0 9 * * 8" in bad.content.decode()  # no se pierde lo escrito

    created = setup.client.post(url, data | {"expression": "0 9 * * 1"})
    assert created.status_code == 302
    page = setup.client.get(created.headers["location"]).content.decode()
    assert len(re.findall(r"lunes \d+ de \w+ de 20\d\d, 09:00", page)) == 5

    changed = setup.client.post(
        created.headers["location"] + "cambiar/", data | {"expression": "nada"}
    )
    assert changed.status_code == 422
    setup.client.post(created.headers["location"] + "cambiar/", data | {"expression": "5 9 * * 1"})
    assert CronTrigger.objects.get().expression == "5 9 * * 1"


def test_schedule_is_chosen_without_formulas(setup: Setup) -> None:
    url = _url(setup, f"flujos/{setup.workflow_id}/disparadores/horario/")
    page = setup.client.get(url).content.decode()
    assert "Ciertos días de la semana" in page
    data = {
        "name": "Reporte",
        "every": "week",
        "time": "08:30",
        "timezone": "America/Mexico_City",
        "overlap": "skip",
    }
    missing = setup.client.post(url, data)
    assert missing.status_code == 422
    assert "Elige al menos un día." in missing.content.decode()
    created = setup.client.post(url, data | {"days": ["1", "3"]})
    assert CronTrigger.objects.get().expression == "30 8 * * 1,3"
    detail = created.headers["location"]
    page = setup.client.get(detail).content.decode()
    assert "Cada lunes y miércoles a las 8:30" in page
    assert '<option value="week" selected>' in page
    assert re.search(r'name="days" value="3" checked', page)
    setup.client.post(detail + "cambiar/", data | {"every": "month", "day": "15"})
    assert CronTrigger.objects.get().expression == "30 8 15 * *"
    listed = setup.client.get(_url(setup, "disparadores/")).content.decode()
    assert "El día 15 de cada mes a las 8:30" in listed


def test_disable_enable_and_delete(setup: Setup) -> None:
    info = setup.cron()
    url = _url(setup, f"disparadores/{info.id}/")
    setup.client.post(url + "activar/", {"enabled": "0"})
    assert CronTrigger.objects.get().next_fire_at is None
    assert "no va a empezar solo" in setup.client.get(url).content.decode()
    # Cambiar el horario de uno apagado no lo enciende.
    setup.client.post(
        url + "cambiar/",
        {"name": "x", "expression": "1 1 * * *", "timezone": "UTC", "overlap": "queue"},
    )
    assert CronTrigger.objects.get().next_fire_at is None
    setup.client.post(url + "activar/", {"enabled": "1"})
    assert CronTrigger.objects.get().next_fire_at is not None
    assert setup.client.post(url + "borrar/").status_code == 302
    assert not Trigger.objects.exists()
    actions = set(AuditEvent.objects.values_list("action", flat=True))
    assert {"trigger.created", "trigger.updated", "trigger.disabled", "trigger.deleted"} <= actions


def test_limits_per_workflow_and_minimum_interval(setup: Setup, settings: Any) -> None:
    settings.SCHEDULE_MIN_MINUTES = 60
    url = _url(setup, f"flujos/{setup.workflow_id}/disparadores/horario/")
    data = {"name": "x", "expression": "*/5 * * * *", "timezone": "UTC", "overlap": "skip"}
    assert "cada 60 minutos" in setup.client.post(url, data).content.decode()
    for _ in range(MAX_TRIGGERS):
        setup.cron()
    over = setup.client.post(url, data | {"expression": "0 9 * * *"})
    assert "hasta 20 arranques automáticos" in over.content.decode()
    assert Trigger.objects.count() == MAX_TRIGGERS


def test_manual_run_and_its_errors(setup: Setup) -> None:
    url = _url(setup, f"flujos/{setup.workflow_id}/ejecutar/")
    assert "aún no se ha ejecutado" in setup.client.get(url).content.decode()
    assert setup.client.post(url, {"input": "{no"}).status_code == 422
    assert setup.client.post(url, {"input": '"' + "x" * 300_000 + '"'}).status_code == 422
    started = setup.client.post(url, {"input": '{"body": {"total": 3}}'})
    assert started.status_code == 302
    assert started["Location"] == _url(setup, f"ejecuciones/{setup.runs()[0].id}/")
    assert setup.runs()[0].input == {"body": {"total": 3}}
    page = setup.client.get(url).content.decode()
    assert "A mano" in page
    assert "En cola" in page
    twice = setup.client.post(url, {"dato": ["a", "a"], "valor": ["1", "2"]})
    assert "dos veces" in twice.content.decode()
    setup.set_status("paused")
    assert setup.client.post(url, {"input": ""}).status_code == 302  # en pausa, a mano sí
    setup.set_status("archived")
    assert setup.client.post(url, {"input": "{}"}).status_code == 422


def test_pause_from_the_editor(setup: Setup) -> None:
    editor = _url(setup, f"flujos/{setup.workflow_id}/")
    assert "Pausar" in setup.client.get(editor).content.decode()
    setup.client.post(editor + "pausar/", {"paused": "1"})
    assert Workflow.objects.get(id=setup.workflow_id).status == "paused"
    assert "Reanudar" in setup.client.get(editor).content.decode()
    listing = setup.client.get(_url(setup, f"disparadores/?flujo={setup.workflow_id}"))
    assert "esté en pausa" in listing.content.decode()
    setup.client.post(editor + "pausar/", {"paused": "0"})
    assert Workflow.objects.get(id=setup.workflow_id).status == "active"


def test_list_filters_and_rejects_bad_ids(setup: Setup) -> None:
    setup.webhook()
    setup.cron()
    assert "Semanal" in setup.client.get(_url(setup, "disparadores/")).content.decode()
    assert setup.client.get(_url(setup, "disparadores/?flujo=x")).status_code == 404


def test_key_rotation_includes_webhook_secrets(setup: Setup) -> None:
    old, new = new_key(), new_key()
    with override_settings(ENCRYPTION_KEYS=[old]):
        Credential.objects.all().delete()  # la de prueba no está cifrada de verdad
        info, secret = setup.webhook()
    with override_settings(ENCRYPTION_KEYS=[new, old]):
        with pytest.raises(CommandError, match="1 secretos de webhook"):
            call_command("rotate_encryption_keys", "--check", stdout=StringIO())
        call_command("rotate_encryption_keys", stdout=StringIO())
        call_command("rotate_encryption_keys", "--check", stdout=StringIO())
    with override_settings(ENCRYPTION_KEYS=[new]):
        assert setup.send(info, secret).status_code == 202


class TestApi:
    def _api(self, setup: Setup, *scopes: str) -> Client:
        setup.client.post(
            _url(setup, "tokens/"), {"name": "CI", "scopes": list(scopes), "days": "30"}
        )
        page = setup.client.get(_url(setup, "tokens/")).content.decode()
        match = re.search(r"cau_[a-z0-9]{8}_[\w-]{43}", page)
        assert match
        return Client(HTTP_AUTHORIZATION=f"Bearer {match.group(0)}")

    def test_full_cycle(self, setup: Setup) -> None:
        api = self._api(setup, "workflows.view", "triggers.edit")
        base = f"/api/v1/workflows/{setup.workflow_id}/triggers/"
        created = api.post(base, {"kind": "webhook", "name": "w"}, content_type="application/json")
        assert created.status_code == 201, created.content
        hook = created.json()
        assert SECRET.fullmatch(hook["secret"])
        assert hook["url"].endswith(f"/h/{WebhookTrigger.objects.get().public_id}")
        cron = api.post(
            base,
            {"kind": "cron", "name": "c", "expression": "0 9 * * 1"},
            content_type="application/json",
        ).json()
        assert cron["timezone"] == "UTC"
        assert "secret" not in cron
        assert len(api.get(base).json()) == 2

        one = f"/api/v1/triggers/{cron['id']}/"
        patch = {"enabled": False, "expression": "0 10 * * *"}
        updated = api.patch(one, patch, content_type="application/json").json()
        assert (updated["enabled"], updated["next_fire_at"]) == (False, None)
        assert updated["expression"] == "0 10 * * *"
        bad = api.patch(one, {"expression": "x"}, content_type="application/json")
        assert (bad.status_code, bad.json()["code"]) == (422, "invalid_trigger")

        hook_url = f"/api/v1/triggers/{hook['id']}/"
        api.patch(hook_url, {"signature_mode": "github"}, content_type="application/json")
        assert api.get(hook_url).json()["signature_mode"] == "github"
        rotated = api.post(hook_url + "rotate-secret/").json()
        assert rotated["secret"] != hook["secret"]
        assert api.delete(hook_url).status_code == 204
        assert api.get(hook_url).status_code == 404

    def test_runs(self, setup: Setup) -> None:
        api = self._api(setup, "runs.view", "runs.execute")
        base = f"/api/v1/workflows/{setup.workflow_id}/runs/"
        started = api.post(base, {"input": {"a": 1}}, content_type="application/json")
        assert started.status_code == 202, started.content
        run = api.get(f"/api/v1/runs/{started.json()['id']}/").json()
        assert run["input"] == {"a": 1}
        assert [step["node_key"] for step in run["steps"]] == ["inicio", "armar"]
        assert [item["id"] for item in api.get(base).json()] == [run["id"]]
        missing = "/api/v1/workflows/00000000-0000-0000-0000-000000000000/runs/"
        assert api.get(missing).status_code == 404

    def test_scopes(self, setup: Setup) -> None:
        api = self._api(setup, "workflows.view")
        info = setup.cron()
        assert api.get(f"/api/v1/triggers/{info.id}/").status_code == 200
        assert api.delete(f"/api/v1/triggers/{info.id}/").status_code == 403
        runs = f"/api/v1/workflows/{setup.workflow_id}/runs/"
        assert api.post(runs, {}, content_type="application/json").status_code == 403
        assert api.get(runs).status_code == 403
