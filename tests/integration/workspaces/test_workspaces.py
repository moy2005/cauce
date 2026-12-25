"""Espacios, miembros, invitaciones y bitácora de punta a punta."""

import re
from datetime import timedelta
from uuid import UUID

import pytest
from django.core import mail
from django.db import DatabaseError, transaction
from django.test import Client, TestCase
from django.utils import timezone

from cauce.audit.infrastructure.models import AuditEvent
from cauce.workspaces.domain.policy import Role
from cauce.workspaces.infrastructure.models import Invitation, Membership, Workspace
from tests.conftest import MakeUser, MakeWorkspace, add_member

pytestmark = pytest.mark.django_db


def _role(workspace: Workspace, user_id: UUID) -> str | None:
    return (
        Membership.objects.filter(workspace=workspace, user_id=user_id)
        .values_list("role", flat=True)
        .first()
    )


def test_create_workspace_makes_you_owner(client: Client, make_user: MakeUser) -> None:
    user = make_user()
    client.force_login(user)
    response = client.post("/espacios/", {"name": "Operaciones Norte"})
    assert response["Location"] == "/e/operaciones-norte/panel/"
    second = client.post("/espacios/", {"name": "Operaciones Norte"})
    assert re.fullmatch(r"/e/operaciones-norte-[a-z0-9]{4}/panel/", second["Location"])
    workspace = Workspace.objects.get(slug="operaciones-norte")
    assert _role(workspace, user.id) == Role.OWNER
    assert AuditEvent.objects.filter(workspace_id=workspace.id, action="workspace.created").exists()
    assert "Operaciones Norte" in client.get("/espacios/").content.decode()


def test_signed_in_home_goes_to_workspaces(client: Client, make_user: MakeUser) -> None:
    client.force_login(make_user())
    assert client.get("/")["Location"] == "/espacios/"


class TestInvitations:
    def _invite(
        self, client: Client, workspace: Workspace, email: str, role: str = "editor"
    ) -> str:
        # El correo sale al confirmar la transacción (`on_commit`).
        with TestCase.captureOnCommitCallbacks(execute=True):
            client.post(f"/e/{workspace.slug}/miembros/invitar/", {"email": email, "role": role})
        page = client.get(f"/e/{workspace.slug}/miembros/").content.decode()
        match = re.search(r"https?://[^\s<]+/invitacion/[\w-]+/", page)
        assert match, "el enlace se muestra una vez a quien invita"
        return match.group(0).split("testserver", 1)[1]

    def test_invite_and_accept(
        self, client: Client, make_user: MakeUser, make_workspace: MakeWorkspace
    ) -> None:
        owner, guest = make_user(), make_user("bea@ejemplo.com")
        workspace = make_workspace(owner)
        client.force_login(owner)
        link = self._invite(client, workspace, "Bea@Ejemplo.com", "operator")
        assert len(mail.outbox) == 1
        assert link in mail.outbox[0].body
        assert mail.outbox[0].to == ["bea@ejemplo.com"]
        assert link not in client.get(f"/e/{workspace.slug}/miembros/").content.decode()

        guest_client = Client()
        assert "Entrar" in guest_client.get(link).content.decode()
        guest_client.force_login(guest)
        response = guest_client.post(link)
        assert response["Location"] == f"/e/{workspace.slug}/panel/"
        assert _role(workspace, guest.id) == Role.OPERATOR
        assert guest_client.post(link).status_code == 404  # un solo uso

    def test_only_the_invited_email_can_accept(
        self, client: Client, make_user: MakeUser, make_workspace: MakeWorkspace
    ) -> None:
        owner, intruder = make_user(), make_user("otra@ejemplo.com")
        workspace = make_workspace(owner)
        client.force_login(owner)
        link = self._invite(client, workspace, "bea@ejemplo.com")
        other = Client()
        other.force_login(intruder)
        assert other.post(link).status_code == 422
        assert _role(workspace, intruder.id) is None

    def test_expired_revoked_and_replaced_links_fail(
        self, client: Client, make_user: MakeUser, make_workspace: MakeWorkspace
    ) -> None:
        owner, guest = make_user(), make_user("bea@ejemplo.com")
        workspace = make_workspace(owner)
        client.force_login(owner)
        first = self._invite(client, workspace, "bea@ejemplo.com")
        second = self._invite(client, workspace, "bea@ejemplo.com")
        guest_client = Client()
        guest_client.force_login(guest)
        assert guest_client.get(first).status_code == 404  # la nueva reemplaza a la anterior

        invitation = Invitation.objects.get(revoked_at__isnull=True)
        Invitation.objects.filter(id=invitation.id).update(
            created_at=timezone.now() - timedelta(days=8),
            expires_at=timezone.now() - timedelta(days=1),
        )
        assert guest_client.post(second).status_code == 404

        third = self._invite(client, workspace, "bea@ejemplo.com")
        open_one = Invitation.objects.get(revoked_at__isnull=True, expires_at__gt=timezone.now())
        client.post(f"/e/{workspace.slug}/invitaciones/{open_one.id}/revocar/")
        assert guest_client.post(third).status_code == 404
        assert _role(workspace, guest.id) is None

    def test_cannot_invite_a_member(
        self, client: Client, make_user: MakeUser, make_workspace: MakeWorkspace
    ) -> None:
        owner, member = make_user(), make_user("bea@ejemplo.com")
        workspace = make_workspace(owner)
        add_member(workspace, member, Role.VIEWER)
        client.force_login(owner)
        client.post(
            f"/e/{workspace.slug}/miembros/invitar/", {"email": "bea@ejemplo.com", "role": "editor"}
        )
        assert not Invitation.objects.exists()
        assert len(mail.outbox) == 0


class TestMembers:
    def test_owner_changes_roles_and_it_is_audited(
        self, client: Client, make_user: MakeUser, make_workspace: MakeWorkspace
    ) -> None:
        owner, member = make_user(), make_user("bea@ejemplo.com")
        workspace = make_workspace(owner)
        add_member(workspace, member, Role.EDITOR)
        client.force_login(owner)
        client.post(f"/e/{workspace.slug}/miembros/{member.id}/rol/", {"role": "viewer"})
        assert _role(workspace, member.id) == Role.VIEWER
        event = AuditEvent.objects.get(action="member.role_changed")
        assert event.actor_id == owner.id
        assert event.metadata == {"email": "bea@ejemplo.com", "before": "editor", "after": "viewer"}
        audit_page = client.get(f"/e/{workspace.slug}/bitacora/").content.decode()
        assert "cambió el rol de bea@ejemplo.com de Editor a Lector" in audit_page

    def test_workspace_always_keeps_an_owner(
        self, client: Client, make_user: MakeUser, make_workspace: MakeWorkspace
    ) -> None:
        owner, second = make_user(), make_user()
        workspace = make_workspace(owner)
        client.force_login(owner)
        client.post(f"/e/{workspace.slug}/miembros/{owner.id}/rol/", {"role": "editor"})
        client.post(f"/e/{workspace.slug}/miembros/{owner.id}/quitar/")
        client.post(f"/e/{workspace.slug}/salir/")
        assert _role(workspace, owner.id) == Role.OWNER

        add_member(workspace, second, Role.OWNER)
        client.post(f"/e/{workspace.slug}/miembros/{owner.id}/rol/", {"role": "editor"})
        assert _role(workspace, owner.id) == Role.EDITOR

    def test_remove_and_leave(
        self, client: Client, make_user: MakeUser, make_workspace: MakeWorkspace
    ) -> None:
        owner, editor, viewer = make_user(), make_user(), make_user()
        workspace = make_workspace(owner)
        add_member(workspace, editor, Role.EDITOR)
        add_member(workspace, viewer, Role.VIEWER)
        client.force_login(owner)
        client.post(f"/e/{workspace.slug}/miembros/{editor.id}/quitar/")
        assert _role(workspace, editor.id) is None

        viewer_client = Client()
        viewer_client.force_login(viewer)
        assert viewer_client.post(f"/e/{workspace.slug}/salir/")["Location"] == "/espacios/"
        assert _role(workspace, viewer.id) is None
        assert viewer_client.get(f"/e/{workspace.slug}/").status_code == 404

    def test_navigation_hides_what_the_role_cannot_do(
        self, client: Client, make_user: MakeUser, make_workspace: MakeWorkspace
    ) -> None:
        owner, viewer = make_user(), make_user()
        workspace = make_workspace(owner)
        add_member(workspace, viewer, Role.VIEWER)
        client.force_login(viewer)
        html = client.get(f"/e/{workspace.slug}/").content.decode()
        assert f"/e/{workspace.slug}/miembros/" in html
        assert "Tokens de API" not in html
        assert "Registro de cambios" not in html
        client.force_login(owner)
        assert "Registro de cambios" in client.get(f"/e/{workspace.slug}/").content.decode()


class TestWorkspaceSettings:
    def test_rename_keeps_the_address(
        self, client: Client, make_user: MakeUser, make_workspace: MakeWorkspace
    ) -> None:
        owner = make_user()
        workspace = make_workspace(owner)
        client.force_login(owner)
        client.post(f"/e/{workspace.slug}/ajustes/", {"name": "Nuevo nombre", "retention": "30"})
        workspace.refresh_from_db()
        assert workspace.name == "Nuevo nombre"
        assert client.get(f"/e/{workspace.slug}/").status_code == 200

    def test_delete_needs_the_exact_name_and_keeps_the_audit(
        self, client: Client, make_user: MakeUser, make_workspace: MakeWorkspace
    ) -> None:
        owner = make_user()
        workspace = make_workspace(owner, "Operaciones")
        client.force_login(owner)
        client.post(f"/e/{workspace.slug}/ajustes/borrar/", {"confirmation": "operaciones"})
        assert Workspace.objects.filter(id=workspace.id).exists()
        client.post(f"/e/{workspace.slug}/ajustes/borrar/", {"confirmation": "Operaciones"})
        assert not Workspace.objects.filter(id=workspace.id).exists()
        assert AuditEvent.objects.filter(
            workspace_id=workspace.id, action="workspace.deleted"
        ).exists()


class TestAudit:
    def test_database_rejects_update_and_delete(self, make_user: MakeUser) -> None:
        event = AuditEvent.objects.create(action="prueba")
        with pytest.raises(DatabaseError, match="solo inserción"), transaction.atomic():
            AuditEvent.objects.filter(id=event.id).update(action="otra")
        with pytest.raises(DatabaseError, match="solo inserción"), transaction.atomic():
            AuditEvent.objects.filter(id=event.id).delete()
        assert AuditEvent.objects.filter(id=event.id, action="prueba").exists()

    def test_audit_page_paginates(
        self, client: Client, make_user: MakeUser, make_workspace: MakeWorkspace
    ) -> None:
        owner = make_user()
        workspace = make_workspace(owner)
        for number in range(55):
            AuditEvent.objects.create(
                workspace_id=workspace.id,
                actor_id=owner.id,
                action="workspace.renamed",
                metadata={"before": str(number), "after": str(number + 1)},
            )
        client.force_login(owner)
        first = client.get(f"/e/{workspace.slug}/bitacora/").content.decode()
        assert first.count("renombró el espacio") == 50
        older = re.search(r'href="\?antes=([0-9a-f-]+)"', first)
        assert older
        second = client.get(f"/e/{workspace.slug}/bitacora/?antes={older.group(1)}")
        assert second.content.decode().count("renombró el espacio") == 5
        assert client.get(f"/e/{workspace.slug}/bitacora/?antes=x").status_code == 404
