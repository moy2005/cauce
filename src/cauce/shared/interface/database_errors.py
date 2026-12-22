"""Errores de la base que no son fallos de Cauce, traducidos a errores de dominio.

- Dos peticiones que cambian lo mismo a la vez: una gana y la otra recibe 409.
- Texto que PostgreSQL no guarda (carácter nulo, sustitutos sueltos): 400.

Un dato que rompe otra regla de la base es un error de programación y sigue siendo un 500.
"""

import psycopg
import structlog
from django.db import DatabaseError
from psycopg import errors

from cauce.shared.domain.errors import ConflictError, DomainError

_COLLISIONS = (
    errors.UniqueViolation,
    errors.ForeignKeyViolation,
    errors.DeadlockDetected,
    errors.SerializationFailure,
)

logger = structlog.get_logger(__name__)


class UnstorableTextError(DomainError):
    code = "invalid_text"
    title = "El texto tiene caracteres que no se pueden guardar."
    status = 400


def translate(exc: BaseException) -> DomainError | None:
    """PostgreSQL ya deshizo la transacción: no quedó nada a medias."""
    cause = exc.__cause__
    if isinstance(exc, UnicodeEncodeError) or type(cause) in {
        psycopg.DataError,  # el controlador se negó a enviar un carácter nulo
        errors.UntranslatableCharacter,  # venía escapado dentro de un JSON
    }:
        return UnstorableTextError()
    # Sin causa: Django guardaba una fila que otra petición acaba de borrar.
    if isinstance(cause, _COLLISIONS) or (type(exc) is DatabaseError and cause is None):
        logger.warning("concurrent_change", cause=type(cause).__name__)
        return ConflictError("Alguien más cambió esto al mismo tiempo. Vuelve a intentarlo.")
    return None
