"""Datos extremos: lo más grande que Cauce acepta también se tiene que poder abrir."""

import json
from uuid import UUID

import pytest
from django.test import Client
from pytest_django import DjangoAssertNumQueries

from cauce.datastore.infrastructure.models import DataRow, DataTable
from cauce.engine.domain.runs import MAX_OUTPUT_BYTES
from cauce.engine.infrastructure.models import Run, StepRun
from cauce.engine.interface.views import MAX_SHOWN_CHARS
from cauce.workflows.domain.definition import MAX_NODES
from cauce.workflows.domain.workflows import MAX_NAME_LENGTH
from cauce.workflows.infrastructure.models import Workflow, WorkflowVersion
from tests.integration.engine.conftest import Harness, edge, harness, node

__all__ = ["harness"]

UNBREAKABLE = "W" * MAX_NAME_LENGTH
PAGES = ("panel/", "flujos/", "ejecuciones/", "disparadores/", "credenciales/", "tablas/")


@pytest.fixture
def browser(harness: Harness) -> Client:
    client = Client()
    client.force_login(harness.owner)
    return client


def _biggest(harness: Harness) -> UUID:
    """100 pasos en 9 niveles, cada uno conectado con dos del nivel siguiente."""
    keys = [f"paso_con_un_nombre_largo_{n:03}" for n in range(MAX_NODES - 1)]
    edges = [edge("inicio", key) for key in keys[:11]]
    for n, key in enumerate(keys[11:]):
        edges += [edge(keys[n], key), edge(keys[(n // 11) * 11 + (n + 1) % 11], key)]
    return harness.publish(*(node(key) for key in keys), edges=tuple(edges))


def test_the_biggest_flow_opens_runs_and_shows_every_step(
    harness: Harness, browser: Client
) -> None:
    version = _biggest(harness)
    workflow_id = WorkflowVersion.objects.get(id=version).workflow_id
    base = f"/e/{harness.workspace.slug}"
    page = browser.get(f"{base}/flujos/{workflow_id}/")
    assert page.status_code == 200
    assert page.content.decode().count('class="graph-link"') == MAX_NODES

    run_id = harness.start(version)
    harness.drain()
    assert Run.objects.get(id=run_id).status == "succeeded"
    assert StepRun.objects.filter(run_id=run_id, status="succeeded").count() == MAX_NODES
    page = browser.get(f"{base}/ejecuciones/{run_id}/")
    assert page.content.decode().count('class="graph-link"') == MAX_NODES


def test_the_biggest_output_is_cut_on_screen_and_says_so(harness: Harness, browser: Client) -> None:
    run = harness.run(node("grande", config={"output": {"texto": "corto"}}))
    size = MAX_OUTPUT_BYTES - 100
    step = StepRun.objects.get(run=run, node_key="grande")
    # Una línea sin espacios y muchas líneas: las dos formas de romper una página.
    step.output = {"linea": "x" * (size // 2), "lista": list(range(size // 8))}
    step.save(update_fields=["output"])
    page = browser.get(f"/e/{harness.workspace.slug}/ejecuciones/{run.id}/?paso=grande")
    assert page.status_code == 200
    assert len(json.dumps(step.output, indent=2)) > MAX_SHOWN_CHARS
    assert len(page.content) < MAX_SHOWN_CHARS * 3


def test_markup_in_names_is_shown_as_text(harness: Harness, browser: Client) -> None:
    name = '<img src=x onerror="alert(1)">'
    harness.workspace.name = name
    harness.workspace.save()
    harness.run(node("a"))
    Workflow.objects.update(name=name)
    table = DataTable.objects.create(workspace=harness.workspace, name="datos")
    DataRow.objects.create(table=table, values={name: name})
    for path in (*PAGES, f"tablas/{table.id}/"):
        html = browser.get(f"/e/{harness.workspace.slug}/{path}").content.decode()
        assert "<img src=x" not in html, path
        assert "&lt;img src=x" in html, path


@pytest.mark.parametrize("path", ["flujos/", "ejecuciones/", "panel/", "disparadores/"])
def test_long_lists_do_not_add_queries(
    harness: Harness,
    browser: Client,
    path: str,
    django_assert_max_num_queries: DjangoAssertNumQueries,
) -> None:
    for n in range(12):
        harness.start(harness.publish(node("a")))
        Workflow.objects.filter(name__startswith="Flujo").update(name=f"{UNBREAKABLE[:-3]}{n:03}")
    with django_assert_max_num_queries(20):
        assert browser.get(f"/e/{harness.workspace.slug}/{path}").status_code == 200


def test_error_pages(client: Client, harness: Harness, browser: Client) -> None:
    client.raise_request_exception = False
    assert "No encontramos esta página" in client.get("/no-existe/").content.decode()
    strict = Client(enforce_csrf_checks=True)
    refused = strict.post("/entrar/", {"email": "a@b.co", "password": "x"})
    assert refused.status_code == 403
    assert "La página venció" in refused.content.decode()
