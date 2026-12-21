"""Mensajes a servicios conocidos. Las URL salen de la credencial o son fijas."""

import re
from typing import Any, ClassVar, Literal

from pydantic import Field

from cauce.plugins.application.responses import check
from cauce.plugins.domain.contract import (
    ActionPlugin,
    ConfigError,
    PluginConfig,
    StepContext,
    register_plugin,
)

TEXT_HELP = "Puede usar plantillas, por ejemplo {{ nodes.armar.output.resumen }}."
AREA: dict[str, Any] = {"widget": "textarea"}
# Al ejecutar ya no quedan plantillas: se exige la forma exacta, sin «..» ni barras de más.
REPOSITORY = re.compile(r"^[A-Za-z0-9_-][A-Za-z0-9_.-]*/[A-Za-z0-9_-][A-Za-z0-9_.-]*$")


class SlackConfig(PluginConfig):
    text: str = Field(
        min_length=1,
        max_length=4000,
        title="Mensaje",
        description=TEXT_HELP,
        json_schema_extra=AREA,
    )


@register_plugin
class SlackMessage(ActionPlugin[SlackConfig]):
    key = "slack_message"
    label = "Mensaje de Slack"
    description = "Publica en un canal."
    Config = SlackConfig
    credential_providers = ("slack",)
    example: ClassVar[dict[str, Any]] = {"text": "Nuevo cliente: Ana"}

    def execute(self, config: SlackConfig, ctx: StepContext) -> dict[str, Any]:
        _, values = ctx.need_credential()
        check(ctx.http.request("POST", values["webhook_url"], json={"text": config.text}), "Slack")
        return {"sent": True}


class DiscordConfig(PluginConfig):
    content: str = Field(
        min_length=1,
        max_length=2000,
        title="Mensaje",
        description=TEXT_HELP,
        json_schema_extra=AREA,
    )
    username: str = Field("", max_length=80, title="Nombre del remitente")


@register_plugin
class DiscordMessage(ActionPlugin[DiscordConfig]):
    key = "discord_message"
    label = "Mensaje de Discord"
    description = "Publica en un canal."
    Config = DiscordConfig
    credential_providers = ("discord",)
    example: ClassVar[dict[str, Any]] = {"content": "Nuevo cliente: Ana"}

    def execute(self, config: DiscordConfig, ctx: StepContext) -> dict[str, Any]:
        _, values = ctx.need_credential()
        body: dict[str, Any] = {"content": config.content}
        if config.username:
            body["username"] = config.username
        response = check(
            ctx.http.request("POST", values["webhook_url"], params={"wait": "true"}, json=body),
            "Discord",
        )
        data = response.body()
        return {"message_id": str(data.get("id", "")) if isinstance(data, dict) else ""}


class TelegramConfig(PluginConfig):
    chat_id: str = Field(
        min_length=1,
        max_length=64,
        title="Chat",
        description="Id numérico del chat o @nombre_del_canal.",
    )
    text: str = Field(
        min_length=1,
        max_length=4096,
        title="Mensaje",
        description=TEXT_HELP,
        json_schema_extra=AREA,
    )
    parse_mode: Literal["", "HTML", "MarkdownV2"] = Field("", title="Formato")


@register_plugin
class TelegramMessage(ActionPlugin[TelegramConfig]):
    key = "telegram_message"
    label = "Mensaje de Telegram"
    description = "Envía con un bot."
    Config = TelegramConfig
    credential_providers = ("telegram",)
    example: ClassVar[dict[str, Any]] = {"chat_id": "@ventas", "text": "Nuevo cliente: Ana"}

    def execute(self, config: TelegramConfig, ctx: StepContext) -> dict[str, Any]:
        _, values = ctx.need_credential()
        body: dict[str, Any] = {"chat_id": config.chat_id, "text": config.text}
        if config.parse_mode:
            body["parse_mode"] = config.parse_mode
        url = f"https://api.telegram.org/bot{values['bot_token']}/sendMessage"
        data = check(ctx.http.request("POST", url, json=body), "Telegram").body()
        result = data.get("result", {}) if isinstance(data, dict) else {}
        return {"message_id": result.get("message_id") if isinstance(result, dict) else None}


class GithubIssueConfig(PluginConfig):
    repository: str = Field(
        pattern=REPOSITORY.pattern + r"|\{\{",
        title="Repositorio",
        description="dueño/nombre, por ejemplo moy2005/cauce.",
    )
    title: str = Field(min_length=1, max_length=256, title="Título", description=TEXT_HELP)
    body: str = Field("", max_length=60_000, title="Descripción", json_schema_extra=AREA)
    labels: list[str] = Field(default_factory=list, max_length=20, title="Etiquetas")


@register_plugin
class GithubIssue(ActionPlugin[GithubIssueConfig]):
    key = "github_issue"
    label = "Issue de GitHub"
    description = "Abre un issue en un repositorio."
    Config = GithubIssueConfig
    credential_providers = ("github",)
    example: ClassVar[dict[str, Any]] = {
        "repository": "moy2005/cauce",
        "title": "Falló el respaldo",
        "labels": ["bug"],
    }

    def execute(self, config: GithubIssueConfig, ctx: StepContext) -> dict[str, Any]:
        if not REPOSITORY.fullmatch(config.repository):
            raise ConfigError("El repositorio debe ser dueño/nombre.")
        _, values = ctx.need_credential()
        body: dict[str, Any] = {"title": config.title, "body": config.body}
        if config.labels:
            body["labels"] = config.labels
        response = ctx.http.request(
            "POST",
            f"https://api.github.com/repos/{config.repository}/issues",
            headers={
                "Authorization": f"Bearer {values['token']}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
            },
            json=body,
        )
        data = check(response, "GitHub").body()
        data = data if isinstance(data, dict) else {}
        return {"number": data.get("number"), "url": data.get("html_url")}
