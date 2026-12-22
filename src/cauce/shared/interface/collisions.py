"""Dos peticiones que cambian lo mismo a la vez: una gana y la otra recibe 409, nunca 500.

Solo cuentan los choques reales entre transacciones. Un dato que rompe otra regla de la base
es un error de programación y debe seguir viéndose como tal.
"""

import structlog
from django.db import Error
from psycopg import errors

from cauce.shared.domain.errors import ConflictError

_COLLISIONS = (
    errors.UniqueViolation,
    errors.ForeignKeyViolation,
    errors.DeadlockDetected,
    errors.SerializationFailure,
)

logger = structlog.get_logger(__name__)


def as_conflict(exc: BaseException) -> ConflictError | None:
    """PostgreSQL ya deshizo la transacción perdedora: no quedó nada a medias."""
    if not isinstance(exc, Error) or not isinstance(exc.__cause__, _COLLISIONS):
        return None
    logger.warning("concurrent_change", cause=type(exc.__cause__).__name__)
    return ConflictError("Alguien más cambió esto al mismo tiempo. Vuelve a intentarlo.")
