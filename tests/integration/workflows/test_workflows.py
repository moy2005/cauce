"""Flujos de punta a punta: editor, ciclos, publicación, versiones inmutables y API."""

import json

import pytest
from django.db import IntegrityError, connection, transaction
from django.test import Client

from cauce.audit.infrastructure.models import AuditEvent
from cauce.vault.infrastructure.models import Credential
from cauce.workflows.infrastructure.models import Edge, Node, Workflow, WorkflowVersion
from cauce.workspaces.domain.policy import Role
from tests.conftest import MakeUser, add_member
from tests.integration.workflows.conftest import Editor


def _versions(workflow: Workflow) -> list[int | None]:
    return list(workflow.versions.order_by("number").values_list("number", flat=True))


class TestEditor:
    def test_new_flow_starts_with_its_root(self, editor: Editor) -> None:
        workflow = editor.create()
        page = editor.client.get(editor.flow_url(workflow))
        assert page.status_code == 200
        html = page.content.decode()
        assert "<svg" in html
        assert "inicio" in html
        assert workflow.status == "draft"
        assert AuditEvent.objects.filter(action="workflow.created").exists()

    def test_names_are_unique_per_workspace_ignoring_case(self, editor: Editor) -> None:
        editor.create("Ventas")
        response = editor.client.post(editor.url("nuevo/"), {"name": "  ventas "})
        assert response.status_code == 422
        assert "Ya hay un flujo" in response.content.decode()
        assert editor.client.post(editor.url("nuevo/"), {"name": " "}).status_code == 422

    def test_add_steps_connected_after_another(self, editor: Editor) -> None:
        workflow = editor.create()
        assert editor.add_step(workflow, "armar", after="inicio").status_code == 302
        assert editor.add_step(workflow, "enviar", after="armar").status_code == 302
        draft = workflow.versions.get(published_at__isnull=True)
        edges = set(Edge.objects.filter(version=draft).values_list("source_key", "target_key"))
        assert edges == {("inicio", "armar"), ("armar", "enviar")}
        html = editor.client.get(editor.flow_url(workflow)).content.decode()
        assert html.count('class="graph-node"') == 3
        assert "graph-edge" in html

    def test_cycle_is_rejected_with_400_naming_the_nodes(self, editor: Editor) -> None:
        workflow = editor.create()
        editor.add_step(workflow, "a", after="inicio")
        editor.add_step(workflow, "b", after="a")
        response = editor.connect(workflow, "b", "a")
        assert response.status_code == 400
        html = response.content.decode()
        assert "Hay un ciclo: a → b → a" in html
        assert html.count("graph-node--fail") == 2
        draft = workflow.versions.get(published_at__isnull=True)
        assert not Edge.objects.filter(version=draft, source_key="b").exists()

    def test_step_form_errors_point_to_the_field(self, editor: Editor) -> None:
        workflow = editor.create()
        response = editor.add_step(workflow, "Mal", config="[1", retry_max="x")
        assert response.status_code == 422
        html = response.content.decode()
        assert "JSON inválido" in html
        assert "Los reintentos va de 0 a 10." in html
        response = editor.add_step(workflow, "inicio")
        assert response.status_code == 422
        assert "Ya hay un paso con ese nombre" in response.content.decode()
        response = editor.add_step(
            workflow, "slack", plugin="slack_message", **{"cfg-text": "Hola"}
        )
        assert response.status_code == 422
        assert "necesita una cuenta conectada" in response.content.decode()

    def test_edit_rename_and_delete_a_step(self, editor: Editor) -> None:
        workflow = editor.create()
        editor.add_step(workflow, "a", after="inicio")
        url = editor.flow_url(workflow, "pasos/a/")
        assert editor.client.get(url).status_code == 200
        data = {
            "plugin": "transform",
            "key": "armar",
            "cfg-output": '{"x": 1}',
            "on_error": "continue",
            "retry_max": "0",
            "timeout_s": "5",
        }
        assert editor.client.post(url, data).status_code == 302
        node = Node.objects.get(version__workflow=workflow, key="armar")
        assert (node.config, node.on_error, node.retry_max) == (
            {"output": {"x": 1}},
            "continue",
            0,
        )
        assert Edge.objects.filter(version__workflow=workflow, target_key="armar").exists()
        root_delete = editor.client.post(editor.flow_url(workflow, "pasos/inicio/borrar/"))
        assert root_delete.status_code == 400
        assert (
            editor.client.post(editor.flow_url(workflow, "pasos/armar/borrar/")).status_code == 302
        )
        assert not Edge.objects.filter(version__workflow=workflow).exists()
        assert editor.client.get(editor.flow_url(workflow, "pasos/nadie/")).status_code == 404

    def test_edges_can_be_removed(self, editor: Editor) -> None:
        workflow = editor.create()
        editor.add_step(workflow, "a", after="inicio")
        data = {"source": "inicio", "target": "a", "kind": "success"}
        url = editor.flow_url(workflow, "conexiones/borrar/")
        assert editor.client.post(url, data).status_code == 302
        assert editor.client.post(url, data).status_code == 404

    def test_viewer_sees_the_graph_without_edit_links(
        self, editor: Editor, make_user: MakeUser
    ) -> None:
        workflow = editor.create()
        viewer = make_user()
        add_member(editor.workspace, viewer, Role.VIEWER)
        client = Client()
        client.force_login(viewer)
        html = client.get(editor.flow_url(workflow)).content.decode()
        assert "<svg" in html
        assert "graph-link" not in html
        assert "Agregar paso" not in html


class TestPublishing:
    def test_publish_freezes_a_numbered_version(self, editor: Editor) -> None:
        workflow = editor.create()
        editor.add_step(
            workflow, "armar", after="inicio", config='{"t": "{{ nodes.inicio.output }}"}'
        )
        assert editor.client.post(editor.flow_url(workflow, "publicar/")).status_code == 302
        workflow.refresh_from_db()
        assert workflow.status == "active"
        assert workflow.current_version is not None
        assert workflow.current_version.number == 1
        assert len(workflow.current_version.definition_hash) == 64
        assert _versions(workflow) == [1]
        assert AuditEvent.objects.filter(action="workflow.published").exists()

        # Editar abre un borrador nuevo; v1 queda igual.
        editor.add_step(workflow, "fin", after="armar")
        assert set(_versions(workflow)) == {1, None}
        assert Node.objects.filter(version=workflow.current_version).count() == 2
        editor.client.post(editor.flow_url(workflow, "publicar/"))
        assert sorted(n for n in _versions(workflow) if n) == [1, 2]

    def test_identical_draft_is_not_published_again(self, editor: Editor) -> None:
        workflow = editor.create()
        editor.add_step(workflow, "a", after="inicio")
        editor.client.post(editor.flow_url(workflow, "publicar/"))
        editor.add_step(workflow, "b", after="a")
        editor.client.post(editor.flow_url(workflow, "pasos/b/borrar/"))
        response = editor.client.post(editor.flow_url(workflow, "publicar/"), follow=True)
        assert "No hay cambios que publicar" in response.content.decode()
        assert _versions(workflow).count(2) == 0

    def test_publish_lists_what_is_missing(self, editor: Editor) -> None:
        workflow = editor.create()
        editor.add_step(workflow, "suelto")
        editor.add_step(
            workflow, "lado", after="inicio", config='{"x": "{{ nodes.suelto.output }}"}'
        )
        html = editor.client.get(editor.flow_url(workflow)).content.decode()
        assert "Para publicar falta resolver" in html
        response = editor.client.post(editor.flow_url(workflow, "publicar/"))
        assert response.status_code == 400
        text = response.content.decode()
        assert "nunca correrían: suelto" in text
        assert _versions(workflow) == [None]

    def test_discard_draft_goes_back_to_the_published_version(self, editor: Editor) -> None:
        workflow = editor.create()
        editor.add_step(workflow, "a", after="inicio")
        discard = editor.flow_url(workflow, "descartar/")
        editor.client.post(discard)  # sin versión publicada: no se descarta
        assert _versions(workflow) == [None]
        editor.client.post(editor.flow_url(workflow, "publicar/"))
        editor.add_step(workflow, "b", after="a")
        assert editor.client.post(discard).status_code == 302
        assert _versions(workflow) == [1]
        assert AuditEvent.objects.filter(action="workflow.draft_discarded").exists()

    def test_versions_pages(self, editor: Editor) -> None:
        workflow = editor.create()
        editor.add_step(workflow, "a", after="inicio")
        editor.client.post(editor.flow_url(workflow, "publicar/"))
        page = editor.client.get(editor.flow_url(workflow, "versiones/")).content.decode()
        assert "Versión 1" in page
        detail = editor.client.get(editor.flow_url(workflow, "versiones/1/"))
        assert detail.status_code == 200
        assert "<svg" in detail.content.decode()
        assert editor.client.get(editor.flow_url(workflow, "versiones/9/")).status_code == 404


class TestImmutability:
    """ADR 0004: la base de datos rechaza cambiar una versión publicada, no solo el código."""

    @pytest.fixture
    def published(self, editor: Editor) -> WorkflowVersion:
        workflow = editor.create()
        editor.add_step(workflow, "a", after="inicio")
        editor.client.post(editor.flow_url(workflow, "publicar/"))
        workflow.refresh_from_db()
        assert workflow.current_version is not None
        return workflow.current_version

    def test_version_row_cannot_change(self, published: WorkflowVersion) -> None:
        with pytest.raises(IntegrityError, match="publicada"), transaction.atomic():
            WorkflowVersion.objects.filter(id=published.id).update(number=7)

    def test_nodes_and_edges_cannot_change_or_be_added(self, published: WorkflowVersion) -> None:
        with pytest.raises(IntegrityError, match="publicada"), transaction.atomic():
            Node.objects.filter(version=published).update(config={"cambiado": True})
        with pytest.raises(IntegrityError, match="publicada"), transaction.atomic():
            Node.objects.create(version=published, key="nuevo", plugin="transform")
        with pytest.raises(IntegrityError, match="publicada"), transaction.atomic():
            Edge.objects.filter(version=published).update(condition="x")

    def test_whole_flow_can_still_be_deleted(
        self, editor: Editor, published: WorkflowVersion
    ) -> None:
        url = editor.url(f"{published.workflow_id}/borrar/")
        assert editor.client.post(url).status_code == 302
        assert not WorkflowVersion.objects.filter(id=published.id).exists()
        assert not Node.objects.filter(version_id=published.id).exists()

    def test_edges_need_their_nodes(self, published: WorkflowVersion) -> None:
        workflow = Workflow.objects.get(id=published.workflow_id)
        draft = WorkflowVersion.objects.create(workflow=workflow)
        # Las llaves compuestas son diferidas (se comprueban al confirmar): se fuerza aquí.
        with transaction.atomic():
            Edge.objects.create(version=draft, source_key="x", target_key="y")
            with pytest.raises(IntegrityError):
                connection.check_constraints()
            transaction.set_rollback(True)
        Node.objects.create(version=draft, key="a", plugin="transform")
        with pytest.raises(IntegrityError), transaction.atomic():
            Edge.objects.create(version=draft, source_key="a", target_key="a")


class TestSettings:
    def test_rename_archive_restore_and_delete(self, editor: Editor) -> None:
        workflow = editor.create()
        editor.create("Otro")
        editor.client.post(editor.flow_url(workflow, "renombrar/"), {"name": "otro"})
        workflow.refresh_from_db()
        assert workflow.name == "Alta de clientes"
        editor.client.post(editor.flow_url(workflow, "renombrar/"), {"name": "Bajas"})
        workflow.refresh_from_db()
        assert workflow.name == "Bajas"
        editor.client.post(editor.flow_url(workflow, "archivar/"), {"archived": "1"})
        workflow.refresh_from_db()
        assert workflow.status == "archived"
        editor.client.post(editor.flow_url(workflow, "archivar/"), {"archived": "0"})
        workflow.refresh_from_db()
        assert workflow.status == "draft"
        assert editor.client.post(editor.flow_url(workflow, "borrar/")).status_code == 302
        assert not Workflow.objects.filter(id=workflow.id).exists()
        actions = set(AuditEvent.objects.values_list("action", flat=True))
        assert {
            "workflow.renamed",
            "workflow.archived",
            "workflow.restored",
            "workflow.deleted",
        } <= actions
        audit = editor.client.get(f"/e/{editor.workspace.slug}/bitacora/").content.decode()
        assert "renombró el flujo" in audit


class TestCredentials:
    def _credential(self, editor: Editor) -> Credential:
        response = editor.client.post(
            f"/e/{editor.workspace.slug}/credenciales/nueva/",
            {
                "provider": "slack",
                "name": "Slack",
                "webhook_url": "https://hooks.slack.com/services/T0/B0/abcdefghijkl",
            },
        )
        assert response.status_code == 302, response.content.decode()[:300]
        return Credential.objects.get(workspace=editor.workspace)

    def test_step_uses_a_credential_and_it_cannot_be_deleted(self, editor: Editor) -> None:
        credential = self._credential(editor)
        workflow = editor.create()
        form = editor.client.get(editor.flow_url(workflow, "pasos/nuevo/?tipo=slack_message"))
        assert "Slack" in form.content.decode()
        response = editor.add_step(
            workflow,
            "avisar",
            plugin="slack_message",
            credential=str(credential.id),
            after="inicio",
            **{"cfg-text": "Listo"},
        )
        assert response.status_code == 302
        delete_url = f"/e/{editor.workspace.slug}/credenciales/{credential.id}/borrar/"
        page = editor.client.post(delete_url, follow=True).content.decode()
        assert "La usan pasos" in page
        assert Credential.objects.filter(id=credential.id).exists()
        editor.client.post(editor.flow_url(workflow, "pasos/avisar/borrar/"))
        assert editor.client.post(delete_url).status_code == 302
        assert not Credential.objects.filter(id=credential.id).exists()

    def test_wrong_or_foreign_credential_is_rejected(self, editor: Editor) -> None:
        credential = self._credential(editor)
        workflow = editor.create()
        response = editor.add_step(
            workflow,
            "pedir",
            plugin="http_request",
            credential=str(credential.id),
            **{"cfg-url": "https://ejemplo.com/"},
        )
        assert response.status_code == 422
        assert "no acepta esa cuenta conectada" in response.content.decode()
        response = editor.add_step(
            workflow,
            "avisar",
            plugin="slack_message",
            credential="01890000-0000-7000-8000-000000000000",
            **{"cfg-text": "Hola"},
        )
        assert "cuenta conectada que ya no existe" in response.content.decode()


class TestApi:
    @pytest.fixture
    def api(self, editor: Editor) -> Client:
        token = editor.api_token(["workflows.view", "workflows.edit"])
        return Client(HTTP_AUTHORIZATION=f"Bearer {token}")

    def _put(self, api: Client, workflow_id: str, body: dict) -> object:  # type: ignore[type-arg]
        return api.put(
            f"/api/v1/workflows/{workflow_id}/draft/",
            data=json.dumps(body),
            content_type="application/json",
        )

    def test_full_cycle_through_the_api(self, api: Client) -> None:
        created = api.post("/api/v1/workflows/", {"name": "Desde la API"})
        assert created.status_code == 201
        workflow_id = created.json()["id"]
        draft = api.get(f"/api/v1/workflows/{workflow_id}/draft/").json()
        assert [n["key"] for n in draft["nodes"]] == ["inicio"]
        body = {
            "nodes": [
                {"key": "inicio", "plugin": "trigger", "retry_max": 0},
                {
                    "key": "armar",
                    "plugin": "transform",
                    "config": {"output": {"x": "{{ nodes.inicio.output }}"}},
                },
            ],
            "edges": [{"source": "inicio", "target": "armar"}],
        }
        saved = self._put(api, workflow_id, body)
        assert saved.status_code == 200, saved.content  # type: ignore[attr-defined]
        assert saved.json()["problems"] == []  # type: ignore[attr-defined]
        published = api.post(f"/api/v1/workflows/{workflow_id}/publish/")
        assert published.status_code == 201
        assert published.json()["number"] == 1
        again = api.post(f"/api/v1/workflows/{workflow_id}/publish/")
        assert again.status_code == 409
        assert again.json()["code"] == "nothing_to_publish"
        assert api.get(f"/api/v1/workflows/{workflow_id}/versions/").json()[0]["number"] == 1
        version = api.get(f"/api/v1/workflows/{workflow_id}/versions/1/").json()
        assert [e["target"] for e in version["edges"]] == ["armar"]
        patched = api.patch(
            f"/api/v1/workflows/{workflow_id}/",
            data=json.dumps({"name": "Renombrado", "archived": True}),
            content_type="application/json",
        )
        assert patched.json()["status"] == "archived"
        assert api.get("/api/v1/workflows/").json()[0]["name"] == "Renombrado"
        assert api.delete(f"/api/v1/workflows/{workflow_id}/").status_code == 204
        assert api.get(f"/api/v1/workflows/{workflow_id}/").status_code == 404

    def test_cycle_returns_400_problem_with_culprit_nodes(self, api: Client) -> None:
        workflow_id = api.post("/api/v1/workflows/", {"name": "Con ciclo"}).json()["id"]
        body = {
            "nodes": [
                {"key": "inicio", "plugin": "trigger"},
                {"key": "a", "plugin": "transform"},
                {"key": "b", "plugin": "transform"},
                {"key": "c", "plugin": "transform"},
            ],
            "edges": [
                {"source": "inicio", "target": "a"},
                {"source": "a", "target": "b"},
                {"source": "b", "target": "c"},
                {"source": "c", "target": "a"},
            ],
        }
        response = self._put(api, workflow_id, body)
        assert response.status_code == 400  # type: ignore[attr-defined]
        assert response["Content-Type"] == "application/problem+json"  # type: ignore[index]
        problem = response.json()  # type: ignore[attr-defined]
        assert problem["code"] == "invalid_graph"
        [cycle] = [p for p in problem["problems"] if p["code"] == "cycle"]
        assert cycle["nodes"] == ["a", "b", "c"]
        assert "a → b → c → a" in cycle["message"]

    def test_publish_errors_and_validation(self, api: Client) -> None:
        workflow_id = api.post("/api/v1/workflows/", {"name": "Incompleto"}).json()["id"]
        body = {
            "nodes": [
                {"key": "inicio", "plugin": "trigger"},
                {"key": "suelto", "plugin": "transform"},
            ]
        }
        draft = self._put(api, workflow_id, body).json()  # type: ignore[attr-defined]
        assert [p["code"] for p in draft["problems"]] == ["unreachable"]
        response = api.post(f"/api/v1/workflows/{workflow_id}/publish/")
        assert response.status_code == 400
        assert response.json()["problems"][0]["nodes"] == ["suelto"]
        bad = self._put(api, workflow_id, {"nodes": "no"})
        assert bad.status_code == 400  # type: ignore[attr-defined]
        assert bad.json()["code"] == "validation_error"  # type: ignore[attr-defined]

    def test_scopes_are_enforced(self, editor: Editor) -> None:
        token = editor.api_token(["workflows.view"])
        api = Client(HTTP_AUTHORIZATION=f"Bearer {token}")
        assert api.get("/api/v1/workflows/").status_code == 200
        assert api.post("/api/v1/workflows/", {"name": "x"}).status_code == 403


class TestPluginConfig:
    def test_step_form_is_drawn_from_the_plugin_schema(self, editor: Editor) -> None:
        workflow = editor.create()
        page = editor.client.get(editor.flow_url(workflow, "pasos/nuevo/?tipo=http_request"))
        html = page.content.decode()
        assert 'name="cfg-url"' in html
        assert 'name="cfg-method"' in html
        assert "Sin cuenta" in html
        response = editor.add_step(workflow, "esperar", plugin="wait", **{"cfg-seconds": "0"})
        assert response.status_code == 422
        assert "Mínimo 1." in response.content.decode()
        response = editor.add_step(
            workflow, "esperar", plugin="wait", after="inicio", **{"cfg-seconds": "30"}
        )
        assert response.status_code == 302
        node = Node.objects.get(version__workflow=workflow, key="esperar")
        assert node.config == {"seconds": 30}

    def test_invalid_config_is_saved_in_the_draft_but_blocks_publishing(
        self, editor: Editor
    ) -> None:
        token = editor.api_token(["workflows.view", "workflows.edit"])
        api = Client(HTTP_AUTHORIZATION=f"Bearer {token}")
        workflow_id = api.post("/api/v1/workflows/", {"name": "Config"}).json()["id"]
        body = {
            "nodes": [
                {"key": "inicio", "plugin": "trigger"},
                {"key": "esperar", "plugin": "wait", "config": {"seconds": 5000}},
            ],
            "edges": [{"source": "inicio", "target": "esperar"}],
        }
        saved = api.put(
            f"/api/v1/workflows/{workflow_id}/draft/",
            data=json.dumps(body),
            content_type="application/json",
        )
        assert saved.status_code == 200
        problems = saved.json()["problems"]
        assert [p["code"] for p in problems] == ["invalid_config"]
        assert "Máximo 900." in problems[0]["message"]
        assert api.post(f"/api/v1/workflows/{workflow_id}/publish/").status_code == 400
