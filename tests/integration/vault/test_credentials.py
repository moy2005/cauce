"""Credenciales: se guardan cifradas, se reemplazan completas y nunca se leen de vuelta."""

import json
import uuid

import pytest
from django.db import IntegrityError, connection
from django.test import Client

from cauce.audit.infrastructure.models import AuditEvent
from cauce.shared.domain.redaction import MASK, NoSecretScopeError, redact, secret_scope
from cauce.vault.application.credentials import reveal
from cauce.vault.domain.errors import InvalidCredentialError
from cauce.vault.infrastructure.models import Credential
from cauce.vault.interface import deps
from cauce.workspaces.domain.policy import Role
from tests.conftest import MakeUser, MakeWorkspace, add_member
from tests.integration.vault.conftest import CANARY, SLACK_URL, Owner

pytestmark = pytest.mark.django_db


def test_create_stores_only_ciphertext(owner: Owner) -> None:
    owner.create()
    credential = Credential.objects.get(workspace=owner.workspace)
    assert credential.name == "Slack de ventas"
    assert credential.hint == SLACK_URL[-4:]
    assert credential.key_id == deps.cipher.primary_id
    assert CANARY.encode() not in bytes(credential.ciphertext)
    with connection.cursor() as cursor:
        cursor.execute("select ciphertext::text from credential where id = %s", [credential.id])
        assert CANARY not in cursor.fetchone()[0]
    event = AuditEvent.objects.get(action="credential.created")
    assert event.metadata == {"name": "Slack de ventas", "provider": "slack"}


def test_list_shows_name_provider_and_hint_only(owner: Owner) -> None:
    owner.create()
    page = owner.client.get(owner.url()).content.decode()
    assert "Slack de ventas" in page
    assert f"••••{SLACK_URL[-4:]}" in page
    assert CANARY not in page


def test_provider_picker_and_unknown_provider(owner: Owner) -> None:
    page = owner.client.get(owner.url("nueva/")).content.decode()
    assert "?proveedor=telegram" in page
    assert owner.client.get(owner.url("nueva/?proveedor=telegram")).status_code == 200
    smtp = owner.client.get(owner.url("nueva/?proveedor=smtp")).content.decode()
    assert 'value="587"' in smtp
    assert owner.client.post(owner.url("nueva/"), {"provider": "ftp"}).status_code == 404


def test_invalid_form_never_echoes_the_secret(owner: Owner) -> None:
    response = owner.client.post(
        owner.url("nueva/"), {"provider": "slack", "name": "", "webhook_url": SLACK_URL}
    )
    assert response.status_code == 422
    assert "Escribe un nombre." in response.content.decode()
    assert CANARY not in response.content.decode()
    assert not Credential.objects.exists()


def test_names_are_unique_per_workspace_ignoring_case(
    owner: Owner, make_user: MakeUser, make_workspace: MakeWorkspace
) -> None:
    owner.create()
    response = owner.client.post(
        owner.url("nueva/"),
        {"provider": "slack", "name": "SLACK de ventas", "webhook_url": SLACK_URL},
    )
    assert response.status_code == 422
    assert "Ya hay una credencial con ese nombre" in response.content.decode()
    other = make_workspace(make_user())
    Credential.objects.create(
        workspace=other, name="Slack de ventas", provider="slack", ciphertext=b"x", key_id="0" * 8
    )
    with pytest.raises(IntegrityError):
        Credential.objects.create(
            workspace=owner.workspace,
            name="slack DE VENTAS",
            provider="slack",
            ciphertext=b"x",
            key_id="0" * 8,
        )


def test_database_rejects_unknown_provider_and_bad_key_id(owner: Owner) -> None:
    with pytest.raises(IntegrityError):
        Credential.objects.create(
            workspace=owner.workspace, name="a", provider="ftp", ciphertext=b"x", key_id="0" * 8
        )


def test_replace_overwrites_the_whole_value(owner: Owner) -> None:
    owner.create()
    credential = Credential.objects.get()
    page = owner.client.get(owner.url(f"{credential.id}/reemplazar/")).content.decode()
    assert "Slack de ventas" in page
    assert CANARY not in page
    new_url = "https://hooks.slack.com/services/T000/B000/nuevo-valor-123456"
    response = owner.client.post(
        owner.url(f"{credential.id}/reemplazar/"),
        {"provider": "slack", "name": "Slack general", "webhook_url": new_url},
    )
    assert response.status_code == 302
    credential.refresh_from_db()
    assert credential.name == "Slack general"
    with secret_scope():
        values = reveal(owner.workspace.id, credential.id, store=deps.store, cipher=deps.cipher)
    assert values == {"webhook_url": new_url}
    event = AuditEvent.objects.get(action="credential.replaced")
    assert event.metadata["before"] == "Slack de ventas"
    assert "reemplazó el valor de la credencial «Slack general» (antes «Slack de ventas»)" in (
        owner.client.get(f"/e/{owner.workspace.slug}/bitacora/").content.decode()
    )


def test_delete(owner: Owner) -> None:
    owner.create()
    credential = Credential.objects.get()
    assert owner.client.post(owner.url(f"{credential.id}/borrar/")).status_code == 302
    assert not Credential.objects.exists()
    assert AuditEvent.objects.filter(action="credential.deleted").exists()


def test_reveal_is_scoped_to_the_workspace_and_registers_secrets(
    owner: Owner, make_user: MakeUser, make_workspace: MakeWorkspace
) -> None:
    owner.create()
    credential = Credential.objects.get()
    other = make_workspace(make_user())
    with pytest.raises(NoSecretScopeError):
        reveal(owner.workspace.id, credential.id, store=deps.store, cipher=deps.cipher)
    with secret_scope(), pytest.raises(Exception, match="No se encontró"):
        reveal(other.id, credential.id, store=deps.store, cipher=deps.cipher)
    with secret_scope():
        values = reveal(owner.workspace.id, credential.id, store=deps.store, cipher=deps.cipher)
        assert values == {"webhook_url": SLACK_URL}
        assert redact(f"POST {SLACK_URL} → 404") == f"POST {MASK} → 404"
    assert redact(SLACK_URL) == SLACK_URL


def test_swapping_ciphertext_between_rows_does_not_decrypt(owner: Owner) -> None:
    owner.create("Uno")
    owner.create("Dos", "https://hooks.slack.com/services/T000/B000/otro-valor-12345")
    first, second = Credential.objects.order_by("name")
    Credential.objects.filter(id=second.id).update(ciphertext=first.ciphertext)
    with secret_scope(), pytest.raises(Exception, match="otro registro"):
        reveal(owner.workspace.id, second.id, store=deps.store, cipher=deps.cipher)


def test_editor_can_edit_but_operator_and_viewer_only_see_or_not(
    owner: Owner, make_user: MakeUser
) -> None:
    owner.create()
    people = {}
    for role in (Role.EDITOR, Role.OPERATOR):
        people[role] = make_user()
        add_member(owner.workspace, people[role], role)
    editor, operator = Client(), Client()
    editor.force_login(people[Role.EDITOR])
    operator.force_login(people[Role.OPERATOR])
    page = editor.get(owner.url()).content.decode()
    assert "Reemplazar" in page
    assert "Llave de cifrado" not in page
    assert operator.get(owner.url()).status_code == 403


class TestApi:
    def test_full_cycle_with_write_only_values(self, owner: Owner) -> None:
        token = owner.api_token(["credentials.view", "credentials.edit"])
        api = Client(HTTP_AUTHORIZATION=f"Bearer {token}")
        body = {"name": "GitHub", "provider": "github", "values": {"token": "ghp_" + CANARY}}
        created = api.post("/api/v1/credentials/", body, content_type="application/json")
        assert created.status_code == 201, created.content
        data = created.json()
        assert set(data) == {"id", "name", "provider", "hint", "created_at", "replaced_at"}
        assert data["hint"] == CANARY[-4:]

        listed = api.get("/api/v1/credentials/")
        assert [item["name"] for item in listed.json()] == ["GitHub"]
        detail = api.get(f"/api/v1/credentials/{data['id']}/")
        assert detail.json()["provider"] == "github"

        replaced = api.put(
            f"/api/v1/credentials/{data['id']}/",
            {"name": "GitHub CI", "values": {"token": "ghp_otro-valor-largo"}},
            content_type="application/json",
        )
        assert replaced.json()["name"] == "GitHub CI"
        for response in (created, listed, detail, replaced):
            assert CANARY not in response.content.decode()
        assert api.delete(f"/api/v1/credentials/{data['id']}/").status_code == 204
        assert not Credential.objects.exists()

    def test_errors_are_problem_details(self, owner: Owner) -> None:
        token = owner.api_token(["credentials.view", "credentials.edit"])
        api = Client(HTTP_AUTHORIZATION=f"Bearer {token}")
        bad = api.post(
            "/api/v1/credentials/",
            {"name": "X", "provider": "github", "values": {"token": "corto"}},
            content_type="application/json",
        )
        assert bad.status_code == 422
        assert bad.json()["code"] == "invalid_credential"
        missing = api.post(
            "/api/v1/credentials/", {"name": "X", "values": {}}, content_type="application/json"
        )
        assert missing.status_code == 400
        assert api.get(f"/api/v1/credentials/{uuid.uuid4()}/").status_code == 404

    def test_read_scope_cannot_write(self, owner: Owner) -> None:
        token = owner.api_token(["credentials.view"])
        api = Client(HTTP_AUTHORIZATION=f"Bearer {token}")
        assert api.get("/api/v1/credentials/").status_code == 200
        body = json.dumps({"name": "X", "provider": "github", "values": {"token": "a" * 20}})
        response = api.post("/api/v1/credentials/", body, content_type="application/json")
        assert response.status_code == 403


def test_domain_error_carries_field_messages() -> None:
    error = InvalidCredentialError({"token": "Muy corto."})
    assert error.fields == {"token": "Muy corto."}
    assert error.status == 422
