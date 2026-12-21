"""Errores de dominio. Se traducen a respuestas HTTP en un solo lugar."""

from typing import Any, ClassVar


class DomainError(Exception):
    code: ClassVar[str] = "domain_error"
    title: ClassVar[str] = "La operación no se pudo completar."
    status: ClassVar[int] = 400

    def __init__(self, detail: str | None = None) -> None:
        self.detail = detail or self.title
        super().__init__(self.detail)

    def extra(self) -> dict[str, Any]:
        """Campos adicionales para la respuesta de la API (por ejemplo, nodos culpables)."""
        return {}


class DecryptionError(Exception):
    """Un cifrado no abre con ninguna llave, fue alterado o es de otro registro.

    No es un error de quien usa la app: indica llaves mal configuradas o datos dañados.
    """


class NotFoundError(DomainError):
    """También se usa cuando no hay permiso, para no revelar que el recurso existe."""

    code = "not_found"
    title = "No se encontró el recurso."
    status = 404


class ConflictError(DomainError):
    code = "conflict"
    title = "El recurso cambió o ya existe."
    status = 409
