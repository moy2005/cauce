# Cómo contribuir

## Ramas

- `main` siempre pasa el CI y se puede publicar.
- Una rama corta por entrega: `fase-1/cimientos`, `fix/reintentos-429`, `docs/adr-0004`.
- Se integra con pull request; el CI debe estar en verde.

## Commits

[Commits convencionales](https://www.conventionalcommits.org/es/v1.0.0/), en español y en imperativo:

```text
feat(engine): liberar nodos listos al terminar un paso
fix(triggers): rechazar firmas con más de 5 minutos
docs(adr): registrar la decisión 0004
test(graphs): propiedades del orden topológico
chore(deps): actualizar Django
```

Tipos: `feat`, `fix`, `docs`, `test`, `refactor`, `perf`, `chore`, `ci`, `build`.

## Versiones

SemVer. Cada fase cerrada sube la versión menor (`v0.1.0` al cerrar la fase 1) y se anota en `CHANGELOG.md`. La `v1.0.0` llega con el lanzamiento (fase 11).

## Antes de abrir un pull request

```bash
uv run ruff check . && uv run ruff format --check .
uv run mypy src config tests
uv run lint-imports
uv run pytest
cd edge && npm run typecheck && npm test   # si tocaste el buzón
```

## Reglas de código

Ver PLAN.md §7: dominio sin Django, vistas delgadas, toda consulta filtrada por espacio de trabajo, tipos estrictos y un ADR por cada decisión con impacto.
