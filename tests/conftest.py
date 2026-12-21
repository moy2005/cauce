"""Configuración común de pruebas: personas y espacios de trabajo listos para usar."""

from collections.abc import Callable

import pytest

from cauce.identity.infrastructure.models import User
from cauce.workspaces.domain.policy import Role
from cauce.workspaces.infrastructure.models import Membership, Workspace

PASSWORD = "una frase larga de prueba"

type MakeUser = Callable[..., User]
type MakeWorkspace = Callable[..., Workspace]


@pytest.fixture
def make_user(db: None) -> MakeUser:
    counter = iter(range(1, 10_000))

    def make(email: str | None = None, full_name: str = "Persona de prueba") -> User:
        address = email or f"persona{next(counter)}@ejemplo.com"
        return User.objects.create_user(address, full_name, PASSWORD)

    return make


@pytest.fixture
def make_workspace(db: None) -> MakeWorkspace:
    counter = iter(range(1, 10_000))

    def make(owner: User, name: str | None = None) -> Workspace:
        number = next(counter)
        workspace = Workspace.objects.create(
            name=name or f"Espacio {number}", slug=f"espacio-{number}"
        )
        Membership.objects.create(workspace=workspace, user=owner, role=Role.OWNER)
        return workspace

    return make


def add_member(workspace: Workspace, user: User, role: Role) -> None:
    Membership.objects.create(workspace=workspace, user=user, role=role)
