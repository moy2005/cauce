"""Textos para mostrar: permisos y acciones de la bitácora."""

from typing import Any

from cauce.workspaces.domain.policy import ROLE_LABELS, Action, Role

ACTION_LABELS: dict[Action, str] = {
    Action.WORKSPACE_VIEW: "Ver el espacio",
    Action.WORKSPACE_RENAME: "Cambiar los ajustes del espacio",
    Action.WORKSPACE_DELETE: "Borrar el espacio",
    Action.MEMBERS_VIEW: "Ver miembros",
    Action.MEMBERS_MANAGE: "Invitar, cambiar roles y quitar miembros",
    Action.WORKFLOWS_VIEW: "Ver flujos",
    Action.WORKFLOWS_EDIT: "Crear y editar flujos",
    Action.WORKFLOWS_PAUSE: "Pausar y reanudar flujos",
    Action.TRIGGERS_EDIT: "Configurar disparadores",
    Action.RUNS_VIEW: "Ver ejecuciones",
    Action.RUNS_EXECUTE: "Ejecutar flujos",
    Action.RUNS_RETRY: "Reintentar ejecuciones",
    Action.RUNS_CANCEL: "Cancelar ejecuciones",
    Action.CREDENTIALS_VIEW: "Ver credenciales (sin su valor)",
    Action.CREDENTIALS_EDIT: "Crear y reemplazar credenciales",
    Action.CREDENTIALS_ROTATE_KEYS: "Rotar las llaves de cifrado",
    Action.TABLES_VIEW: "Ver tablas",
    Action.TABLES_EDIT: "Editar tablas",
    Action.TOKENS_MANAGE: "Administrar tokens de API",
    Action.AUDIT_VIEW: "Ver la bitácora",
}


def _role(value: Any) -> str:
    try:
        return ROLE_LABELS[Role(value)]
    except ValueError:
        return str(value)


def describe(action: str, metadata: dict[str, Any]) -> str:
    """Frase corta de un evento de la bitácora, sin el nombre de quien lo hizo."""
    email = metadata.get("email", "")
    match action:
        case "workspace.created":
            return f"creó el espacio «{metadata.get('name', '')}»"
        case "workspace.renamed":
            return f"renombró el espacio de «{metadata.get('before')}» a «{metadata.get('after')}»"
        case "workspace.retention_changed":
            before, after = metadata.get("before"), metadata.get("after")
            return f"cambió el plazo de las ejecuciones de {before} a {after} días"
        case "workspace.deleted":
            return "borró el espacio"
        case "member.role_changed":
            before, after = _role(metadata.get("before")), _role(metadata.get("after"))
            return f"cambió el rol de {email} de {before} a {after}"
        case "member.removed":
            return "salió del espacio" if metadata.get("left") else f"quitó a {email} del espacio"
        case "invitation.sent":
            return f"invitó a {email} como {_role(metadata.get('role'))}"
        case "invitation.revoked":
            return f"revocó la invitación de {email}"
        case "invitation.accepted":
            return f"aceptó la invitación como {_role(metadata.get('role'))}"
        case "api_token.created":
            return f"creó el token «{metadata.get('name')}» (cau_{metadata.get('prefix')}_…)"
        case "api_token.revoked":
            return f"revocó el token «{metadata.get('name')}» (cau_{metadata.get('prefix')}_…)"
        case "credential.created":
            return f"guardó la credencial «{metadata.get('name')}»"
        case "credential.replaced":
            old_name, new_name = metadata.get("before"), metadata.get("name")
            renamed = f" (antes «{old_name}»)" if old_name and old_name != new_name else ""
            return f"reemplazó el valor de la credencial «{new_name}»{renamed}"
        case "credential.deleted":
            return f"borró la credencial «{metadata.get('name')}»"
        case "credential.resealed":
            text = f"recifró {metadata.get('count')} credenciales con la llave actual"
            if metadata.get("unreadable"):
                text += f"; {metadata['unreadable']} no se pudieron abrir"
            return text
        case "table.created":
            return f"creó la tabla «{metadata.get('name')}»"
        case "table.deleted":
            return f"borró la tabla «{metadata.get('name')}» ({metadata.get('rows')} filas)"
        case "run.started":
            return f"ejecutó a mano la versión {metadata.get('version')}"
        case "run.cancelled":
            return "canceló una ejecución"
        case "run.retried":
            return "reintentó una ejecución desde el fallo"
        case "workflow.created":
            return f"creó el flujo «{metadata.get('name')}»"
        case "workflow.renamed":
            return f"renombró el flujo «{metadata.get('before')}» a «{metadata.get('name')}»"
        case "workflow.published":
            return f"publicó la versión {metadata.get('version')} de «{metadata.get('name')}»"
        case "workflow.draft_discarded":
            return f"descartó el borrador de «{metadata.get('name')}»"
        case "workflow.paused":
            return f"pausó el flujo «{metadata.get('name')}»"
        case "workflow.resumed":
            return f"reanudó el flujo «{metadata.get('name')}»"
        case "trigger.created":
            return f"creó el disparador «{metadata.get('name')}» de «{metadata.get('workflow')}»"
        case "trigger.updated":
            return f"cambió el disparador «{metadata.get('name')}»"
        case "trigger.enabled":
            return f"activó el disparador «{metadata.get('name')}»"
        case "trigger.disabled":
            return f"desactivó el disparador «{metadata.get('name')}»"
        case "trigger.secret_rotated":
            return f"cambió el secreto del webhook «{metadata.get('name')}»"
        case "trigger.deleted":
            return f"borró el disparador «{metadata.get('name')}» de «{metadata.get('workflow')}»"
        case "workflow.archived":
            return f"archivó el flujo «{metadata.get('name')}»"
        case "workflow.restored":
            return f"restauró el flujo «{metadata.get('name')}»"
        case "workflow.deleted":
            return f"borró el flujo «{metadata.get('name')}»"
    return action
