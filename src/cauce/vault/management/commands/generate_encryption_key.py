from typing import Any

from django.core.management.base import BaseCommand

from cauce.shared.infrastructure.encryption import key_id, new_key


class Command(BaseCommand):
    help = "Genera una llave nueva para ENCRYPTION_KEYS. No la guarda en ningún lado."

    def handle(self, *args: Any, **options: Any) -> None:  # noqa: ARG002
        key = new_key()
        self.stdout.write(key)
        self.stderr.write(
            f"Huella: {key_id(key)}. Guárdala como secreto (Render → Environment); "
            "nunca en el repositorio."
        )
