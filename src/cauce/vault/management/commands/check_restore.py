"""Comprueba una base recién restaurada antes de abrirla al público.

Pasos completos en docs/operacion/respaldo-y-restauracion.md.
"""

from typing import Any

from django.apps import apps
from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

from cauce.identity.api import count_unreadable_second_factors
from cauce.shared.infrastructure.encryption import RESEALERS, get_keyring
from cauce.vault.domain.credentials import context_of
from cauce.vault.interface import deps


class Command(BaseCommand):
    help = "Revisa migraciones, bitácora protegida y que cada secreto abra con las llaves actuales."

    def handle(self, *args: Any, **options: Any) -> None:  # noqa: ARG002
        problems = [*self._schema(), *self._secrets()]
        self.stdout.write("Filas por tabla:")
        for label, total in self._totals():
            self.stdout.write(f"  {label}: {total}")
        if problems:
            raise CommandError("La base no está lista:\n- " + "\n- ".join(problems))
        self.stdout.write(self.style.SUCCESS("La base está completa y todos los secretos abren."))

    def _schema(self) -> list[str]:
        executor = MigrationExecutor(connection)
        pending = executor.migration_plan(executor.loader.graph.leaf_nodes())
        problems = []
        if pending:
            problems.append(f"Faltan {len(pending)} migraciones: corre `manage.py migrate`.")
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT count(*) FROM pg_trigger "
                "WHERE tgname = 'audit_event_no_update_delete' AND tgenabled = 'O'"
            )
            row = cursor.fetchone()
        if not row or row[0] != 1:
            problems.append("La bitácora perdió la protección contra cambios.")
        return problems

    def _secrets(self) -> list[str]:
        keyring = get_keyring()
        found = {
            "credenciales": sum(
                not keyring.can_open(sealed, context_of(row_id))
                for row_id, sealed in deps.store.ciphertexts()
            ),
            "secretos TOTP": count_unreadable_second_factors(),
            **{item.label: item.count_unreadable() for item in RESEALERS.values()},
        }
        return [
            f"{count} {label} no abren con ENCRYPTION_KEYS: usa las llaves que había al copiar."
            for label, count in found.items()
            if count
        ]

    def _totals(self) -> list[tuple[str, int]]:
        models = [m for m in apps.get_models() if m.__module__.startswith("cauce.")]
        return sorted((m._meta.db_table, m._default_manager.count()) for m in models)
