"""Tablas internas: pantallas, límites y el puerto que usan los plugins."""

import pytest
from django.test import Client

from cauce.audit.infrastructure.models import AuditEvent
from cauce.datastore.api import TableNotFoundError, insert_row, query_rows
from cauce.datastore.domain.tables import InvalidRowError
from cauce.datastore.infrastructure.models import DataRow, DataTable
from cauce.plugins.api import ConfigError
from cauce.plugins.infrastructure.context import WorkspaceTables, live_context
from cauce.workspaces.domain.policy import Role
from cauce.workspaces.infrastructure.models import Workspace
from tests.conftest import MakeUser, MakeWorkspace, add_member


@pytest.fixture
def owner_client(
    client: Client, make_user: MakeUser, make_workspace: MakeWorkspace
) -> tuple[Client, Workspace]:
    user = make_user()
    workspace = make_workspace(user)
    client.force_login(user)
    return client, workspace


def test_create_list_add_and_delete(owner_client: tuple[Client, Workspace]) -> None:
    client, workspace = owner_client
    base = f"/e/{workspace.slug}/tablas/"
    assert "Aún no hay tablas" in client.get(base).content.decode()
    assert client.post(base + "nueva/", {"name": "Mal Nombre"}).status_code == 422
    response = client.post(base + "nueva/", {"name": "clientes"})
    assert response.status_code == 302
    table = DataTable.objects.get(workspace=workspace)
    assert client.post(base + "nueva/", {"name": "clientes"}).status_code == 422
    detail = f"{base}{table.id}/"
    client.post(detail + "filas/", {"values": '{"correo": "ana@ejemplo.com", "plan": "pro"}'})
    client.post(detail + "filas/", {"values": "[1, 2]"})
    page = client.get(detail).content.decode()
    assert "ana@ejemplo.com" in page
    assert "<code>plan</code>" in page
    assert DataRow.objects.filter(table=table).count() == 1
    row = DataRow.objects.get(table=table)
    assert client.post(f"{detail}filas/{row.id}/borrar/").status_code == 302
    assert client.post(detail + "borrar/").status_code == 302
    assert not DataTable.objects.filter(workspace=workspace).exists()
    actions = set(
        AuditEvent.objects.filter(workspace_id=workspace.id).values_list("action", flat=True)
    )
    assert {"table.created", "table.deleted"} <= actions


def test_viewer_sees_but_cannot_edit(
    client: Client, make_user: MakeUser, make_workspace: MakeWorkspace
) -> None:
    owner, viewer = make_user(), make_user()
    workspace = make_workspace(owner)
    add_member(workspace, viewer, Role.VIEWER)
    DataTable.objects.create(workspace=workspace, name="clientes", created_by=owner)
    client.force_login(viewer)
    page = client.get(f"/e/{workspace.slug}/tablas/").content.decode()
    assert "clientes" in page
    assert "Crear tabla" not in page
    assert client.post(f"/e/{workspace.slug}/tablas/nueva/", {"name": "otra"}).status_code == 403


def test_plugin_port_stays_inside_its_workspace(
    make_user: MakeUser, make_workspace: MakeWorkspace
) -> None:
    a, b = make_workspace(make_user()), make_workspace(make_user())
    DataTable.objects.create(workspace=a, name="clientes")
    DataTable.objects.create(workspace=b, name="clientes")
    insert_row(a.id, "Clientes", {"plan": "pro", "n": 1})
    insert_row(a.id, "clientes", {"plan": "free", "n": 2})
    insert_row(b.id, "clientes", {"plan": "pro", "n": 3})
    rows = query_rows(a.id, "clientes", {"plan": "pro"}, 10)
    assert [r["values"]["n"] for r in rows] == [1]
    assert len(query_rows(a.id, "clientes", {}, 1)) == 1
    with pytest.raises(TableNotFoundError):
        insert_row(a.id, "no_existe", {})
    with pytest.raises(InvalidRowError):
        insert_row(a.id, "clientes", {"x": "a" * 20_000})

    tables = WorkspaceTables(b.id)
    assert tables.query("clientes", {}, 100)[0]["values"]["n"] == 3
    with pytest.raises(ConfigError):
        tables.insert("no_existe", {})
    ctx = live_context(workspace_id=b.id, node_key="guardar", idempotency_key="k")
    assert ctx.tables.insert("clientes", {"n": 4})["values"] == {"n": 4}
