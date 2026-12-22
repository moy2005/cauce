"""Peticiones simultáneas sobre lo mismo: la perdedora recibe 404 o 409, no un 500."""

import threading

import pytest
from django.db import DatabaseError, IntegrityError, OperationalError, connection, transaction
from django.test import Client
from psycopg import errors

from cauce.shared.domain.errors import NotFoundError
from cauce.shared.interface.database_errors import translate
from cauce.vault.application import credentials
from cauce.workspaces.infrastructure.models import Membership, Workspace
from cauce.workspaces.infrastructure.store import DjangoWorkspaceStore
from tests.conftest import MakeUser, MakeWorkspace


def _raised(error: type[DatabaseError], cause: Exception) -> DatabaseError:
    exc = error("detalle interno")
    exc.__cause__ = cause
    return exc


@pytest.mark.parametrize(
    ("error", "status", "text"),
    [
        (NotFoundError(), 404, "No encontramos esta página"),
        (_raised(IntegrityError, errors.UniqueViolation()), 409, "al mismo tiempo"),
        (_raised(OperationalError, errors.DeadlockDetected()), 409, "al mismo tiempo"),
        (DatabaseError("Save with update_fields did not affect any rows."), 409, "al mismo"),
    ],
)
def test_screens_explain_the_collision(
    client: Client,
    make_user: MakeUser,
    make_workspace: MakeWorkspace,
    monkeypatch: pytest.MonkeyPatch,
    error: Exception,
    status: int,
    text: str,
) -> None:
    def collide(*_args: object, **_kwargs: object) -> None:
        raise error

    owner = make_user()
    workspace = make_workspace(owner)
    client.force_login(owner)
    monkeypatch.setattr(credentials, "list_credentials", collide)
    response = client.get(f"/e/{workspace.slug}/credenciales/")
    assert response.status_code == status
    assert text in response.content.decode()
    assert "detalle interno" not in response.content.decode()


def test_other_database_errors_are_still_bugs() -> None:
    assert translate(_raised(IntegrityError, errors.CheckViolation())) is None
    assert translate(ValueError()) is None


@pytest.mark.django_db(transaction=True)
def test_joining_a_workspace_that_is_being_deleted_is_a_collision(
    make_user: MakeUser, make_workspace: MakeWorkspace
) -> None:
    """Gana el borrado, completo; quien entraba en ese momento recibe el aviso."""
    workspace, guest = make_workspace(make_user()), make_user()

    def delete() -> None:
        try:
            DjangoWorkspaceStore().delete(workspace.id)
        finally:
            connection.close()

    @transaction.atomic
    def join_meanwhile() -> None:
        Membership.objects.create(workspace=workspace, user=guest, role="viewer")
        thread = threading.Thread(target=delete)
        thread.start()
        thread.join(10)

    with pytest.raises(IntegrityError) as lost:
        join_meanwhile()
    assert translate(lost.value) is not None
    assert not Workspace.objects.filter(id=workspace.id).exists()
    assert not Membership.objects.filter(workspace_id=workspace.id).exists()
