"""`check_restore`: una base restaurada solo se abre al público si está completa."""

from io import StringIO

import pytest
from django.core.management import CommandError, call_command
from django.db import connection
from django.test import override_settings

from cauce.identity.domain import totp
from cauce.identity.infrastructure.gateways import DjangoSecondFactors
from cauce.shared.infrastructure.encryption import new_key
from tests.integration.triggers.conftest import Setup, harness, setup
from tests.integration.vault.conftest import CANARY, Owner

__all__ = ["harness", "setup"]


@pytest.mark.django_db
def test_a_complete_database_passes_and_shows_no_secrets(owner: Owner) -> None:
    owner.create()
    out = StringIO()
    call_command("check_restore", stdout=out)
    assert "credential: 1\n" in out.getvalue()
    assert "todos los secretos abren" in out.getvalue()
    assert CANARY not in out.getvalue()


@pytest.mark.django_db
def test_every_kind_of_secret_is_checked(owner: Owner, setup: Setup) -> None:
    """Con otras llaves nada abre: hay que saberlo antes de que falle el primer flujo.
    (`setup` ya trae una credencial.)"""
    owner.create()
    DjangoSecondFactors().start(owner.user.id, totp.new_secret())
    setup.webhook()
    with override_settings(ENCRYPTION_KEYS=[new_key()]), pytest.raises(CommandError) as failed:
        call_command("check_restore", stdout=StringIO())
    for kind in ("2 credenciales", "1 secretos TOTP", "1 secretos de webhook"):
        assert kind in str(failed.value)


@pytest.mark.django_db
def test_an_unprotected_audit_log_is_reported() -> None:
    with connection.cursor() as cursor:
        cursor.execute("DROP TRIGGER audit_event_no_update_delete ON audit_event")
    with pytest.raises(CommandError, match="bitácora"):
        call_command("check_restore", stdout=StringIO())
