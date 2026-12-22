"""Recifra con la llave principal todo lo cifrado con una anterior.

Pasos completos en docs/operacion/rotar-llaves.md.
"""

from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser

from cauce.audit.api import record_event
from cauce.identity.api import count_stale_second_factors, reseal_second_factors
from cauce.shared.infrastructure.encryption import RESEALERS, get_keyring
from cauce.vault.application.rotation import reseal_stale
from cauce.vault.interface import deps


class Command(BaseCommand):
    help = "Recifra credenciales y secretos TOTP con la primera llave de ENCRYPTION_KEYS."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument(
            "--check",
            action="store_true",
            help="No cambia nada: falla si queda algo cifrado con una llave anterior.",
        )

    def handle(self, *args: Any, **options: Any) -> None:  # noqa: ARG002
        keyring = get_keyring()
        if options["check"]:
            stale_credentials = deps.store.count_stale(keyring.primary_id)
            stale_factors = count_stale_second_factors()
            stale_others = {r.label: r.count_stale() for r in RESEALERS.values()}
            if stale_credentials or stale_factors or any(stale_others.values()):
                pending = "".join(f", {count} {label}" for label, count in stale_others.items())
                raise CommandError(
                    f"Faltan por recifrar {stale_credentials} credenciales y "
                    f"{stale_factors} secretos TOTP{pending}."
                )
            self.stdout.write(f"Todo está cifrado con la llave {keyring.primary_id}.")
            return
        result = reseal_stale(deps.store, deps.cipher)
        credentials = result.done
        factors = reseal_second_factors()
        others = {r.label: r.reseal() for r in RESEALERS.values()}
        record_event(
            "encryption.keys_rotated",
            metadata={
                "key_id": keyring.primary_id,
                "credentials": credentials,
                "second_factors": factors,
                "others": others,
                "unreadable": [str(i) for i in result.unreadable],
            },
        )
        if result.unreadable:
            ids = ", ".join(str(i) for i in result.unreadable)
            raise CommandError(
                f"Recifradas {credentials} credenciales y {factors} secretos TOTP, pero "
                f"{len(result.unreadable)} credenciales no abren con ninguna llave ({ids}). "
                "No quites ninguna llave hasta resolverlo."
            )
        extra = "".join(f", {count} {label}" for label, count in others.items())
        self.stdout.write(
            self.style.SUCCESS(
                f"Recifrado con la llave {keyring.primary_id}: {credentials} credenciales y "
                f"{factors} secretos TOTP{extra}. Ya puedes quitar las llaves anteriores."
            )
        )
