"""El carácter nulo y los sustitutos sueltos son JSON válido, pero PostgreSQL no los guarda."""

import json
import re

import pytest
from django.test import Client

from cauce.engine.infrastructure.models import Run
from tests.integration.engine.conftest import Harness, harness, node, reply, steps
from tests.integration.triggers.conftest import Setup, setup

__all__ = ["harness", "setup"]

NUL, LONE = "a\x00b", "a\ud800b"
BOTH = pytest.mark.parametrize(("bad", "kept"), [(NUL, "ab"), (LONE, "a?b")])


@BOTH
def test_the_engine_survives_a_reply_with_them(harness: Harness, bad: str, kept: str) -> None:
    harness.http.responses = [reply(200, json.dumps({bad: [bad]}).encode())]
    call = node("pedir", "http_request", config={"url": "https://api.ejemplo.com/"})
    run = harness.run(call, node("fin", config={"output": {"x": "{{ nodes.pedir.output.body }}"}}))
    assert run.status == "succeeded", [s.error_message for s in steps(run).values()]
    output = steps(run)["pedir"].output
    assert output is not None
    assert output["body"] == {kept: [kept]}


@BOTH
def test_webhooks_with_them_are_accepted(setup: Setup, bad: str, kept: str) -> None:
    info, secret = setup.webhook()
    response = setup.send(info, secret, {"nota": bad})
    assert response.status_code == 202
    assert kept in json.dumps(Run.objects.latest("created_at").input, ensure_ascii=False)


def test_screens_reject_them_politely(setup: Setup) -> None:
    bad = NUL
    base = f"/e/{setup.slug}/"
    setup.client.raise_request_exception = False
    forms = {
        "flujos/nuevo/": {"name": bad},
        f"flujos/{setup.workflow_id}/ejecutar/": {"dato": "x", "valor": bad},
        f"flujos/{setup.workflow_id}/pasos/nuevo/": {"plugin": "transform", "key": bad},
        "tablas/nueva/": {"name": bad},
        "credenciales/nueva/": {"provider": "slack", "name": bad, "webhook_url": bad},
        "ajustes/": {"name": bad, "retention": "30"},
    }
    for path, data in forms.items():
        assert setup.client.post(base + path, data).status_code < 500, path
    for path in ("flujos/", "ejecuciones/?flujo=%00&desde=%00", "bitacora/?accion=%00"):
        assert setup.client.get(base + path).status_code < 500, path
    anyone = Client(raise_request_exception=False)
    for path in ("/entrar/", "/registro/"):
        assert anyone.post(path, {"email": bad, "password": bad}).status_code < 500, path
    assert anyone.get("/e/%00/").status_code < 500
    assert anyone.post("/h/%00").status_code == 404
    assert anyone.get("/invitacion/%00/").status_code == 404
    page = setup.client.post(f"{base}flujos/nuevo/", {"name": bad})
    assert page.status_code == 400
    assert "No pudimos leer" in page.content.decode()


@pytest.mark.parametrize("bad", [NUL, LONE])
def test_the_api_rejects_them_with_an_explanation(setup: Setup, bad: str) -> None:
    scopes = ["workflows.view", "workflows.edit", "runs.execute"]
    created = {"name": "CI", "scopes": scopes, "days": "30"}
    setup.client.post(f"/e/{setup.slug}/tokens/", created)
    page = setup.client.get(f"/e/{setup.slug}/tokens/").content.decode()
    found = re.search(r"cau_[a-z0-9]{8}_[\w-]{43}", page)
    assert found
    api = Client(raise_request_exception=False, headers={"Authorization": f"Bearer {found[0]}"})
    step = {"key": "a", "plugin": "transform", "config": {"output": {"x": bad}}}
    draft = {"nodes": [{"key": "inicio", "plugin": "trigger"}, step], "edges": []}
    json_type = "application/json"
    url = f"/api/v1/workflows/{setup.workflow_id}/draft/"
    response = api.put(url, json.dumps(draft), content_type=json_type)
    assert (response.status_code, response.json()["code"]) == (400, "invalid_text")
    named = api.post("/api/v1/workflows/", json.dumps({"name": bad}), content_type=json_type)
    assert named.status_code == 400
