"""Algoritmos sobre grafos acíclicos dirigidos (PLAN.md §5 y §10). Python puro.

Los nodos se identifican por su clave (texto). El orden de entrada se respeta siempre que
no haya otra razón para cambiarlo, así los resultados son deterministas.
"""

from collections import defaultdict, deque
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Edge:
    source: str
    target: str
    kind: str = "success"


@dataclass(frozen=True, slots=True)
class Problem:
    """Algo que impide publicar. `nodes` son los culpables, para señalarlos en el grafo."""

    code: str
    message: str
    nodes: tuple[str, ...] = ()


def _adjacency(nodes: Sequence[str], edges: Iterable[Edge]) -> dict[str, list[str]]:
    successors: dict[str, list[str]] = {node: [] for node in nodes}
    for edge in edges:
        if (
            edge.source in successors
            and edge.target in successors
            and edge.target not in successors[edge.source]
        ):
            successors[edge.source].append(edge.target)
    return successors


def topological_order(nodes: Sequence[str], edges: Iterable[Edge]) -> list[str] | None:
    """Algoritmo de Kahn. `None` si hay un ciclo."""
    successors = _adjacency(nodes, edges)
    pending = dict.fromkeys(nodes, 0)
    for targets in successors.values():
        for target in targets:
            pending[target] += 1
    ready = deque(node for node in nodes if pending[node] == 0)
    order: list[str] = []
    while ready:
        node = ready.popleft()
        order.append(node)
        for target in successors[node]:
            pending[target] -= 1
            if pending[target] == 0:
                ready.append(target)
    return order if len(order) == len(nodes) else None


def find_cycle(nodes: Sequence[str], edges: Iterable[Edge]) -> list[str] | None:
    """Un ciclo concreto, cerrado: `["a", "b", "a"]`. `None` si el grafo es acíclico.

    Kahn deja sin ordenar justo los nodos que están en un ciclo o dependen de uno; desde
    cualquiera de ellos, seguir sucesores sin ordenar termina por repetir un nodo.
    """
    edges = list(edges)
    order = topological_order(nodes, edges)
    if order is None:
        successors = _adjacency(nodes, edges)
        left = set(nodes)
        # Quita también lo que solo depende de un ciclo sin formar parte de él.
        changed = True
        while changed:
            changed = False
            for node in list(left):
                if not any(t in left for t in successors[node]):
                    left.discard(node)
                    changed = True
        start = next(node for node in nodes if node in left)
        path: list[str] = []
        seen: dict[str, int] = {}
        node = start
        while node not in seen:
            seen[node] = len(path)
            path.append(node)
            node = next(t for t in successors[node] if t in left)
        return [*path[seen[node] :], node]
    return None


def reachable(root: str, edges: Iterable[Edge]) -> set[str]:
    successors: dict[str, list[str]] = defaultdict(list)
    for edge in edges:
        successors[edge.source].append(edge.target)
    seen = {root}
    queue = deque([root])
    while queue:
        for target in successors[queue.popleft()]:
            if target not in seen:
                seen.add(target)
                queue.append(target)
    return seen


def ancestors(nodes: Sequence[str], edges: Iterable[Edge]) -> dict[str, frozenset[str]]:
    """Ancestros de cada nodo (todo lo que corre antes). Exige un grafo acíclico."""
    edges = list(edges)
    order = topological_order(nodes, edges)
    if order is None:
        raise ValueError("El grafo tiene un ciclo.")
    predecessors: dict[str, set[str]] = defaultdict(set)
    for edge in edges:
        predecessors[edge.target].add(edge.source)
    result: dict[str, frozenset[str]] = {}
    for node in order:
        found: set[str] = set()
        for parent in predecessors[node]:
            if parent in result:
                found |= result[parent] | {parent}
        result[node] = frozenset(found)
    return result


def cycle_problem(cycle: Sequence[str]) -> Problem:
    return Problem(
        "cycle",
        "Hay un ciclo: " + " → ".join(cycle) + ". Un flujo no puede volver a un paso anterior.",
        tuple(dict.fromkeys(cycle)),
    )


def check_structure(nodes: Sequence[str], edges: Sequence[Edge], root: str) -> list[Problem]:
    """Ciclos, entradas a la raíz y pasos que nunca se alcanzan desde la raíz."""
    known = set(nodes)
    unknown = sorted(
        {end for edge in edges for end in (edge.source, edge.target) if end not in known}
    )
    if unknown:
        return [
            Problem(
                "unknown_node",
                "Una conexión usa pasos que no existen: " + ", ".join(unknown) + ".",
                tuple(unknown),
            )
        ]
    cycle = find_cycle(nodes, edges)
    if cycle:
        return [cycle_problem(cycle)]
    problems = []
    into_root = sorted({edge.source for edge in edges if edge.target == root})
    if into_root:
        problems.append(
            Problem(
                "root_has_inputs",
                f"Nada puede conectarse hacia «{root}»: es el inicio del flujo.",
                (root, *into_root),
            )
        )
    lost = [node for node in nodes if node not in reachable(root, edges)]
    if lost:
        problems.append(
            Problem(
                "unreachable",
                "Estos pasos no se conectan con el inicio y nunca correrían: "
                + ", ".join(lost)
                + ".",
                tuple(lost),
            )
        )
    return problems


def check_references(
    owner: str,
    references: Iterable[str],
    allowed: frozenset[str],
    known: Mapping[str, object] | set[str],
    *,
    where: str = "",
) -> list[Problem]:
    """Una plantilla solo puede usar salidas de pasos que corren antes (sus ancestros)."""
    problems = []
    place = f" ({where})" if where else ""
    for ref in sorted(set(references)):
        if ref not in known:
            problems.append(
                Problem(
                    "unknown_reference",
                    f"«{owner}»{place} usa «{ref}», que no existe.",
                    (owner,),
                )
            )
        elif ref == owner:
            problems.append(
                Problem(
                    "self_reference",
                    f"«{owner}»{place} usa su propia salida, que aún no existe.",
                    (owner,),
                )
            )
        elif ref not in allowed:
            problems.append(
                Problem(
                    "not_ancestor",
                    f"«{owner}»{place} usa «{ref}», que no corre antes.",
                    (owner, ref),
                )
            )
    return problems
