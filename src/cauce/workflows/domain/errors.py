from typing import Any

from cauce.graphs.api import Problem
from cauce.shared.domain.errors import ConflictError, DomainError


class InvalidGraphError(DomainError):
    """El grafo no se puede guardar o publicar. Lleva cada problema con sus nodos culpables."""

    code = "invalid_graph"
    title = "El flujo tiene problemas."
    status = 400

    def __init__(self, problems: list[Problem]) -> None:
        self.problems = problems
        super().__init__(" ".join(problem.message for problem in problems))

    def extra(self) -> dict[str, Any]:
        return {
            "problems": [
                {"code": p.code, "message": p.message, "nodes": list(p.nodes)}
                for p in self.problems
            ]
        }


class WorkflowNameTakenError(ConflictError):
    code = "workflow_name_taken"
    title = "Ya hay un flujo con ese nombre en este espacio."


class TooManyWorkflowsError(DomainError):
    code = "too_many_workflows"
    title = "El espacio llegó al máximo de flujos. Borra alguno que ya no uses."
    status = 422


class NothingToPublishError(ConflictError):
    code = "nothing_to_publish"
    title = "No hay cambios que publicar: el borrador es igual a la versión actual."


class InvalidWorkflowNameError(DomainError):
    code = "invalid_workflow_name"
    title = "Escribe un nombre de hasta 100 caracteres."
    status = 422
