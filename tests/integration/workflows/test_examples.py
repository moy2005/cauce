"""Los ejemplos se cargan, se publican y corren de verdad, solo desde las pantallas."""

import re
from collections.abc import Callable, Sequence
from dataclasses import replace
from typing import Any
from uuid import UUID

import pytest
from django.test import Client

from cauce.datastore.infrastructure.models import DataRow, DataTable
from cauce.engine.infrastructure.models import Run, StepRun
from cauce.engine.interface import deps
from cauce.plugins.api import StepContext
from cauce.plugins.infrastructure.context import WorkspaceTables
from cauce.workflows.domain.examples import EXAMPLES
from cauce.workflows.infrastructure.models import Workflow
from tests.integration.engine.conftest import Harness, harness, reply, steps

__all__ = ["harness"]
pytestmark = pytest.mark.django_db


class Browser:
    """Lo que haría una persona: cargar, publicar y ejecutar con los datos que ya aparecen."""

    def __init__(self, harness: Harness) -> None:
        self.harness = harness
        self.base = f"/e/{harness.workspace.slug}/"
        self.client = Client()
        self.client.force_login(harness.owner)

    def load(self, key: str) -> UUID:
        response = self.client.post(f"{self.base}flujos/ejemplos/{key}/")
        assert response.status_code == 302
        return UUID(response["Location"].rstrip("/").rsplit("/", 1)[-1])

    def publish(self, workflow_id: UUID) -> None:
        url = f"{self.base}flujos/{workflow_id}/"
        assert "falta resolver" not in self.client.get(url).content.decode()
        self.client.post(url + "publicar/")
        assert Workflow.objects.get(id=workflow_id).current_version is not None

    def run(self, workflow_id: UUID, data: str | None = None) -> Run:
        url = f"{self.base}flujos/{workflow_id}/ejecutar/"
        if data is None:  # con las filas que ya vienen escritas
            rows = self.client.get(url).context["rows"]
            form: dict[str, Any] = {"dato": [r[0] for r in rows], "valor": [r[1] for r in rows]}
        else:
            form = {"input": data}
        response = self.client.post(url, form)
        assert response.status_code == 302
        self.harness.drain()
        return Run.objects.get(id=re.findall(r"[0-9a-f-]{36}", response["Location"])[-1])


@pytest.fixture
def browser(harness: Harness, monkeypatch: pytest.MonkeyPatch) -> Browser:
    fake: Callable[..., StepContext] = harness.engine.make_context

    def with_real_tables(**kwargs: Any) -> StepContext:
        return replace(fake(**kwargs), tables=WorkspaceTables(kwargs["workspace_id"]))

    monkeypatch.setattr(harness.engine, "make_context", with_real_tables)
    monkeypatch.setattr(deps, "engine", lambda: harness.engine)
    return Browser(harness)


def outcome(run: Run) -> dict[str, str]:
    return {key: step.status for key, step in steps(run).items()}


def test_all_are_offered_and_can_be_published(browser: Browser) -> None:
    page = browser.client.get(f"{browser.base}flujos/nuevo/").content.decode()
    for key, example in EXAMPLES.items():
        assert example.name in page
        browser.publish(browser.load(key))


def test_loading_twice_does_not_clash(browser: Browser) -> None:
    browser.load("alta-clientes")
    browser.load("alta-clientes")
    names = set(Workflow.objects.values_list("name", flat=True))
    assert names == {"Alta de clientes", "Alta de clientes 2"}
    assert DataTable.objects.count() == 1
    assert browser.client.post(f"{browser.base}flujos/ejemplos/otro/").status_code == 404


def test_tour_takes_one_path_and_skips_the_other(browser: Browser) -> None:
    workflow_id = browser.load("recorrido")
    browser.publish(workflow_id)
    run = browser.run(workflow_id)
    assert run.status == "succeeded"
    found = outcome(run)
    assert (found["revisar"], found["aprobar"]) == ("succeeded", "skipped")
    assert steps(run)["resumen"].output == {"cliente": "Ana", "revisado": True}


def test_signup_saves_the_row(browser: Browser) -> None:
    workflow_id = browser.load("alta-clientes")
    browser.publish(workflow_id)
    assert browser.run(workflow_id).status == "succeeded"
    assert DataRow.objects.get().values == {"nombre": "Ana López", "correo": "ana@ejemplo.com"}
    skipped = browser.run(workflow_id, '{"body": {"nombre": "Eva", "correo": "nada"}}')
    assert outcome(skipped)["guardar"] == "skipped"
    assert DataRow.objects.count() == 1


def test_monitor_writes_the_incident(browser: Browser) -> None:
    workflow_id = browser.load("vigilar-sitio")
    browser.publish(workflow_id)
    assert outcome(browser.run(workflow_id))["todo_bien"] == "succeeded"
    browser.harness.http.responses = [reply(503)]
    run = browser.run(workflow_id)
    assert run.status == "succeeded"  # el fallo se atendió con la rama de error
    assert steps(run)["consultar"].attempts == 3
    assert DataRow.objects.get().values["url"] == "https://example.com"


@pytest.mark.parametrize("last_first", [False, True])
def test_compare_joins_two_requests(
    browser: Browser, monkeypatch: pytest.MonkeyPatch, last_first: bool
) -> None:
    """Las dos peticiones van en paralelo: el resultado no depende de cuál sale primero."""
    dispatch = browser.harness.dispatcher.dispatch

    def in_order(ready: Sequence[UUID]) -> None:
        rows = StepRun.objects.filter(id__in=ready)
        dispatch([row.id for row in rows.order_by("-node_key" if last_first else "node_key")])

    monkeypatch.setattr(browser.harness.dispatcher, "dispatch", in_order)
    workflow_id = browser.load("comparar-repositorios")
    browser.publish(workflow_id)
    http, api = browser.harness.http, "https://api.github.com/repos"
    http.by_url = {
        f"{api}/django/django": reply(200, b'{"stargazers_count": 80}'),
        f"{api}/pallets/flask": reply(200, b'{"stargazers_count": 70}'),
    }
    output = steps(browser.run(workflow_id))["comparar"].output
    asked = [call["url"].rsplit("/", 1)[-1] for call in http.calls]
    assert asked == (["django", "flask"] if last_first else ["flask", "django"])
    assert output == {"estrellas_uno": 80, "estrellas_dos": 70, "gana": "django/django"}


def test_failure_is_fixed_and_retried_from_the_screen(browser: Browser) -> None:
    """La demo de punta a punta: falla, se arregla la causa y se reintenta, sin tocar la base."""
    workflow_id = browser.load("fallo-reintento")
    browser.publish(workflow_id)
    run = browser.run(workflow_id)
    assert run.status == "failed"
    page = browser.client.get(f"{browser.base}ejecuciones/{run.id}/").content.decode()
    assert "pedidos_demo" in page
    browser.client.post(f"{browser.base}tablas/nueva/", {"name": "pedidos_demo"})
    assert DataTable.objects.filter(name="pedidos_demo").exists()
    response = browser.client.post(f"{browser.base}ejecuciones/{run.id}/reintentar/")
    browser.harness.drain()
    child = Run.objects.get(parent_run=run)
    assert str(child.id) in response["Location"]
    assert child.status == "succeeded"
    assert steps(child)["calcular"].attempts == 0
    assert DataRow.objects.get().values == {"producto": "Café", "total": 255}
