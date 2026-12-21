"""Arma el `StepContext` real: HTTP y SMTP seguros, tablas del espacio, reloj y log.

El motor (fase 7) lo usa para cada intento; aquí solo se conectan los adaptadores.
"""

import time
from collections.abc import Callable, Mapping
from typing import Any
from uuid import UUID

import structlog
from django.utils import timezone

from cauce.datastore.api import InvalidRowError, TableFullError, TableNotFoundError
from cauce.datastore.api import insert_row as _insert_row
from cauce.datastore.api import query_rows as _query_rows
from cauce.plugins.domain.contract import ConfigError, PermanentError, StepContext
from cauce.plugins.infrastructure.http import TIMEOUT_S as HTTP_TIMEOUT_S
from cauce.plugins.infrastructure.http import SafeHttpClient
from cauce.plugins.infrastructure.smtp import SafeSmtpSender


class WorkspaceTables:
    """Puerto `Tables` atado a un espacio: un plugin nunca ve tablas de otro."""

    def __init__(self, workspace_id: UUID) -> None:
        self._workspace_id = workspace_id

    def insert(self, table: str, values: Mapping[str, Any]) -> dict[str, Any]:
        try:
            return _insert_row(self._workspace_id, table, dict(values))
        except TableNotFoundError as missing:
            raise ConfigError(missing.detail, code="table_not_found") from missing
        except InvalidRowError as bad:
            raise ConfigError(bad.detail, code="invalid_row") from bad
        except TableFullError as full:
            raise PermanentError(full.detail, code="table_full") from full

    def query(self, table: str, where: Mapping[str, Any], limit: int) -> list[dict[str, Any]]:
        try:
            return _query_rows(self._workspace_id, table, where, limit)
        except TableNotFoundError as missing:
            raise ConfigError(missing.detail, code="table_not_found") from missing


def interruptible_sleep(should_stop: Callable[[], bool]) -> Callable[[float], None]:
    """Espera en tramos de un segundo y corta si cancelaron la ejecución."""

    def sleep(seconds: float) -> None:
        deadline = time.monotonic() + seconds
        while (left := deadline - time.monotonic()) > 0:
            if should_stop():
                raise PermanentError("La ejecución se canceló.", code="cancelled")
            time.sleep(min(1.0, left))

    return sleep


def live_context(
    *,
    workspace_id: UUID,
    node_key: str,
    idempotency_key: str,
    credential: Mapping[str, str] | None = None,
    credential_provider: str | None = None,
    timeout_s: float = HTTP_TIMEOUT_S,
    should_stop: Callable[[], bool] = lambda: False,
) -> StepContext:
    logger = structlog.get_logger("cauce.plugins").bind(node=node_key)
    return StepContext(
        workspace_id=workspace_id,
        node_key=node_key,
        idempotency_key=idempotency_key,
        # El tiempo límite del paso también acota cada petición.
        http=SafeHttpClient(timeout=min(timeout_s, HTTP_TIMEOUT_S)),
        tables=WorkspaceTables(workspace_id),
        smtp=SafeSmtpSender(),
        credential=credential,
        credential_provider=credential_provider,
        now=timezone.now,
        sleep=interruptible_sleep(should_stop),
        log=logger.info,
    )
