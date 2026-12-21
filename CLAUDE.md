# Cauce: guía para trabajar en el repositorio

- Plan y fases: `PLAN.md`. Se avanza una fase a la vez; una fase se cierra solo con todos sus criterios y CI en verde.
- Producto e historias: `PRODUCT.md`. Decisiones: `docs/adr/`.
- Git (commit, push, ramas, fetch) lo ejecuta la persona dueña del proyecto: se le dan los comandos.
- Publicación solo en planes gratuitos de Render, Neon y Cloudflare. Nada de servicios de pago.
- Módulos en `src/cauce/<modulo>/{domain,application,infrastructure,interface}` con `api.py` como única entrada; `uv run lint-imports` lo verifica.
- Antes de terminar un cambio: `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy src config tests`, `uv run lint-imports`, `uv run pytest`.
- Base de datos local: `docker compose up -d db` (puerto 5435).
