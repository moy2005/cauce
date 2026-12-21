"""Tablas internas del espacio (módulo `datastore`)."""

from typing import Any, ClassVar

from pydantic import Field, JsonValue

from cauce.plugins.domain.contract import ActionPlugin, PluginConfig, StepContext, register_plugin

TABLE_HELP = "Nombre de una tabla del espacio (menú Tablas)."


class InsertConfig(PluginConfig):
    table: str = Field(min_length=1, max_length=60, title="Tabla", description=TABLE_HELP)
    values: dict[str, JsonValue] = Field(
        title="Valores", description="Objeto JSON con la fila; cada texto puede usar plantillas."
    )


@register_plugin
class DatastoreInsert(ActionPlugin[InsertConfig]):
    key = "datastore_insert"
    label = "Guardar fila"
    description = "Agrega una fila a una tabla del espacio."
    Config = InsertConfig
    example: ClassVar[dict[str, Any]] = {
        "table": "clientes",
        "values": {"correo": "ana@ejemplo.com"},
    }

    def execute(self, config: InsertConfig, ctx: StepContext) -> dict[str, Any]:
        return ctx.tables.insert(config.table, config.values)


class QueryConfig(PluginConfig):
    table: str = Field(min_length=1, max_length=60, title="Tabla", description=TABLE_HELP)
    where: dict[str, JsonValue] = Field(
        default_factory=dict,
        title="Filtro",
        description="Objeto JSON: las filas cuyos campos valen exactamente esto. Vacío: todas.",
    )
    limit: int = Field(20, ge=1, le=100, title="Máximo de filas")


@register_plugin
class DatastoreQuery(ActionPlugin[QueryConfig]):
    key = "datastore_query"
    label = "Buscar filas"
    description = "Consulta una tabla del espacio."
    Config = QueryConfig
    example: ClassVar[dict[str, Any]] = {
        "table": "clientes",
        "where": {"correo": "ana@ejemplo.com"},
        "limit": 5,
    }

    def execute(self, config: QueryConfig, ctx: StepContext) -> dict[str, Any]:
        rows = ctx.tables.query(config.table, config.where, config.limit)
        return {"rows": rows, "count": len(rows)}
