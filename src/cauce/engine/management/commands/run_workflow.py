"""Ejecuta la última versión publicada de un flujo (para probar el motor en local).

La ejecución manual desde la interfaz y los demás disparadores llegan en la fase 8.
"""

import json
from typing import Any
from uuid import UUID

from django.core.management.base import BaseCommand, CommandError, CommandParser

from cauce.engine.infrastructure.dispatch import InlineDispatcher
from cauce.engine.infrastructure.models import Run
from cauce.engine.interface import deps
from cauce.workflows.api import latest_version


class Command(BaseCommand):
    help = "Ejecuta un flujo publicado con los datos de entrada dados."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("workflow_id", type=UUID)
        parser.add_argument("--input", default="{}", help="Datos de entrada en JSON.")
        parser.add_argument(
            "--inline",
            action="store_true",
            help="Corre los pasos aquí mismo y espera el final, sin Celery.",
        )

    def handle(self, *args: Any, **options: Any) -> None:  # noqa: ARG002
        try:
            data = json.loads(options["input"])
        except json.JSONDecodeError as bad:
            raise CommandError(f"--input no es JSON válido: {bad}") from bad
        version = latest_version(options["workflow_id"])
        if version is None:
            raise CommandError("No existe ese flujo o no tiene una versión publicada.")
        if not options["inline"]:
            run_id, _ = deps.engine().start(version.version_id, data)
            self.stdout.write(f"Ejecución {run_id} en cola; la corre el worker de Celery.")
            return
        inline = InlineDispatcher()
        engine = deps.build_engine(inline)
        engine.on_commit = lambda function: function()
        run_id, _ = engine.start(version.version_id, data)
        inline.drain(lambda step_id: engine.execute(step_id, deps.worker_name()))
        run = Run.objects.get(id=run_id)
        self.stdout.write(f"Ejecución {run_id}: {run.status}")
        for step in run.steps.order_by("id"):
            line = f"  {step.node_key}: {step.status}"
            if step.error_message:
                line += f" ({step.error_message})"
            self.stdout.write(line)
