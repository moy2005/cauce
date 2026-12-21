"""Rotación de llaves sin pérdida (criterio de cierre de la fase 4)."""

from io import StringIO

import pytest
from django.core.management import CommandError, call_command
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import override_settings
from django.utils import timezone

from cauce.audit.infrastructure.models import AuditEvent
from cauce.identity.domain import totp
from cauce.identity.infrastructure.gateways import DjangoSecondFactors
from cauce.identity.infrastructure.models import TotpDevice
from cauce.shared.domain.redaction import secret_scope
from cauce.shared.infrastructure.encryption import key_id, new_key
from cauce.vault.application.credentials import reveal
from cauce.vault.infrastructure.models import Credential
from cauce.vault.interface import deps
from tests.conftest import MakeUser
from tests.integration.vault.conftest import SLACK_URL, Owner

OLD, NEW = new_key(), new_key()


def _values(owner: Owner) -> dict[str, dict[str, str]]:
    with secret_scope():
        return {
            c.name: reveal(owner.workspace.id, c.id, store=deps.store, cipher=deps.cipher)
            for c in Credential.objects.all()
        }


@pytest.mark.django_db
def test_rotation_keeps_every_secret(owner: Owner, make_user: MakeUser) -> None:
    person = make_user()
    factors = DjangoSecondFactors()
    with override_settings(ENCRYPTION_KEYS=[OLD]):
        owner.create("Uno")
        owner.create("Dos", "https://hooks.slack.com/services/T000/B000/segundo-valor-123")
        secret = totp.new_secret()
        factors.start(person.id, secret)
        before = _values(owner)
        call_command("rotate_encryption_keys", "--check", stdout=StringIO())

    with override_settings(ENCRYPTION_KEYS=[NEW, OLD]):
        assert _values(owner) == before  # mientras conviven, todo se lee
        with pytest.raises(CommandError, match="2 credenciales y 1 secretos TOTP"):
            call_command("rotate_encryption_keys", "--check", stdout=StringIO())
        out = StringIO()
        call_command("rotate_encryption_keys", stdout=out)
        assert "2 credenciales y 1 secretos TOTP" in out.getvalue()
        call_command("rotate_encryption_keys", "--check", stdout=StringIO())
        call_command("rotate_encryption_keys", stdout=out)  # repetir no daña nada
        assert "0 credenciales y 0 secretos TOTP" in out.getvalue()

    with override_settings(ENCRYPTION_KEYS=[NEW]):  # la llave vieja ya se quitó
        assert _values(owner) == before
        assert set(Credential.objects.values_list("key_id", flat=True)) == {key_id(NEW)}
        assert factors.pending_secret(person.id) == secret
    assert AuditEvent.objects.filter(action="encryption.keys_rotated").count() == 2


@pytest.mark.django_db
def test_owner_can_reseal_their_workspace(owner: Owner) -> None:
    with override_settings(ENCRYPTION_KEYS=[OLD]):
        owner.create()
    with override_settings(ENCRYPTION_KEYS=[NEW, OLD]):
        page = owner.client.get(owner.url()).content.decode()
        assert "1 credencial de este espacio sigue cifrada con una llave anterior" in page
        assert owner.client.post(owner.url("recifrar/")).status_code == 302
        assert "Todas las credenciales de este espacio usan la llave actual" in (
            owner.client.get(owner.url()).content.decode()
        )
    with override_settings(ENCRYPTION_KEYS=[NEW]):
        assert _values(owner) == {"Slack de ventas": {"webhook_url": SLACK_URL}}
    assert AuditEvent.objects.get(action="credential.resealed").metadata["count"] == 1


def test_generate_key_prints_a_usable_key() -> None:
    out, err = StringIO(), StringIO()
    call_command("generate_encryption_key", stdout=out, stderr=err)
    key = out.getvalue().strip()
    assert key_id(key) in err.getvalue()
    with override_settings(ENCRYPTION_KEYS=[key]):
        assert deps.cipher.primary_id == key_id(key)


@pytest.mark.django_db(transaction=True)
def test_migration_encrypts_existing_totp_secrets(make_user: MakeUser) -> None:
    """Los secretos TOTP guardados en texto en la fase 3 quedan cifrados y siguen sirviendo."""
    person = make_user()
    executor = MigrationExecutor(connection)
    executor.migrate([("identity", "0001_initial")])
    with connection.cursor() as cursor:
        cursor.execute(
            "insert into identity_totp_device (user_id, secret, created_at, confirmed_at) "
            "values (%s, %s, %s, %s)",
            [person.id, "JBSWY3DPEHPK3PXP", timezone.now(), timezone.now()],
        )
    executor = MigrationExecutor(connection)
    executor.loader.build_graph()
    executor.migrate(executor.loader.graph.leaf_nodes())
    device = TotpDevice.objects.get(user=person)
    assert b"JBSWY3DPEHPK3PXP" not in bytes(device.secret_ciphertext)
    found = DjangoSecondFactors().secret_and_last_step(person.id)
    assert found is not None
    assert found[0] == "JBSWY3DPEHPK3PXP"


@pytest.mark.django_db
def test_unreadable_credential_is_reported_without_stopping_the_rest(owner: Owner) -> None:
    """Si alguien quitó una llave antes de tiempo, lo demás se recifra y se avisa qué falta."""
    with override_settings(ENCRYPTION_KEYS=[OLD]):
        owner.create("Buena")
    lost = Credential.objects.create(
        workspace=owner.workspace,
        name="Perdida",
        provider="github",
        ciphertext=b"x",
        key_id="0" * 8,
    )
    with override_settings(ENCRYPTION_KEYS=[NEW, OLD]):
        with pytest.raises(CommandError, match=f"1 credenciales no abren.*{lost.id}"):
            call_command("rotate_encryption_keys", stdout=StringIO())
        assert Credential.objects.get(name="Buena").key_id == key_id(NEW)
        assert bytes(Credential.objects.get(name="Perdida").ciphertext) == b"x"
        response = owner.client.post(owner.url("recifrar/"), follow=True)
        assert "1 credenciales no se pudieron abrir" in response.content.decode()
