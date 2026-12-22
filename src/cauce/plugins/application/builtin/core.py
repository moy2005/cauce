"""Pasos de lógica: no salen a la red."""

from typing import Annotated, Any, ClassVar

from pydantic import Field, JsonValue

from cauce.plugins.domain.contract import (
    ActionPlugin,
    PluginConfig,
    StepContext,
    StopBranch,
    WaitFor,
    register_plugin,
)

MAX_WAIT_S = 15 * 60
VALUE_HELP = "Normalmente una expresión, por ejemplo {{ nodes.validar.output.total > 100 }}."


class TransformConfig(PluginConfig):
    output: dict[str, JsonValue] = Field(
        default_factory=dict,
        title="Resultado",
        description="Objeto JSON; cada texto puede usar plantillas. Es la salida del paso.",
    )


@register_plugin
class Transform(ActionPlugin[TransformConfig]):
    key = "transform"
    label = "Transformar"
    description = "Arma un JSON nuevo con plantillas."
    Config = TransformConfig
    example: ClassVar[dict[str, Any]] = {"output": {"correo": "ana@ejemplo.com", "total": 3}}

    def execute(self, config: TransformConfig, ctx: StepContext) -> dict[str, Any]:
        return dict(config.output)


class ValueConfig(PluginConfig):
    value: Annotated[
        JsonValue,
        Field(title="Condición", description=VALUE_HELP, json_schema_extra={"widget": "template"}),
    ] = None


@register_plugin
class Condition(ActionPlugin[ValueConfig]):
    key = "condition"
    label = "Condición"
    description = "Calcula sí o no; las conexiones siguientes pueden usar el resultado."
    Config = ValueConfig
    example: ClassVar[dict[str, Any]] = {"value": True}

    def execute(self, config: ValueConfig, ctx: StepContext) -> dict[str, Any]:
        return {"result": bool(config.value)}


@register_plugin
class Filter(ActionPlugin[ValueConfig]):
    key = "filter"
    label = "Filtro"
    description = "Si no se cumple, los pasos siguientes se saltan."
    Config = ValueConfig
    example: ClassVar[dict[str, Any]] = {"value": True}

    def execute(self, config: ValueConfig, ctx: StepContext) -> dict[str, Any]:
        if not config.value:
            raise StopBranch("El filtro no se cumplió.")
        return {"passed": True}


class WaitConfig(PluginConfig):
    seconds: int = Field(
        default=60, ge=1, le=MAX_WAIT_S, title="Segundos", description="De 1 a 900 (15 min)."
    )


@register_plugin
class Wait(ActionPlugin[WaitConfig]):
    key = "wait"
    label = "Esperar"
    description = "Pausa hasta 15 minutos."
    Config = WaitConfig
    example: ClassVar[dict[str, Any]] = {"seconds": 5}

    def execute(self, config: WaitConfig, ctx: StepContext) -> dict[str, Any]:
        raise WaitFor(config.seconds, {"waited_s": config.seconds})


class VariablesConfig(PluginConfig):
    values: dict[str, JsonValue] = Field(
        default_factory=dict,
        title="Variables",
        description="Objeto JSON con los valores; los pasos siguientes los citan como "
        "nodes.<clave>.output.<variable>.",
    )


@register_plugin
class SetVariables(ActionPlugin[VariablesConfig]):
    key = "set_variables"
    label = "Variables"
    description = "Guarda valores para los pasos siguientes."
    Config = VariablesConfig
    example: ClassVar[dict[str, Any]] = {"values": {"intentos": 3, "canal": "ventas"}}

    def execute(self, config: VariablesConfig, ctx: StepContext) -> dict[str, Any]:
        return dict(config.values)
