"""Casos de uso de disparadores: crear, cambiar, activar, borrar."""

from datetime import datetime
from typing import Any
from uuid import UUID

from cauce.audit.api import record_event
from cauce.shared.api import NotFoundError, uuid7
from cauce.triggers.application.ports import Cipher, TriggerStore
from cauce.triggers.domain.schedules import check_expression, check_timezone, next_fire
from cauce.triggers.domain.signatures import new_public_id, new_secret
from cauce.triggers.domain.triggers import (
    MAX_TRIGGERS,
    Actions,
    InvalidTriggerError,
    Kind,
    Overlap,
    SignatureMode,
    TriggerInfo,
    TriggerLimitError,
    check_choice,
    check_name,
    secret_context,
)
from cauce.workflows.api import WorkflowInfo, workflow_info
from cauce.workspaces.api import Access, Action, authorize


def list_triggers(
    access: Access, *, store: TriggerStore, workflow_id: UUID | None = None
) -> list[TriggerInfo]:
    authorize(access, Action.WORKFLOWS_VIEW)
    if workflow_id is not None:
        get_workflow(access, workflow_id)
    return store.list(access.workspace.id, workflow_id)


def get_trigger(access: Access, trigger_id: UUID, *, store: TriggerStore) -> TriggerInfo:
    authorize(access, Action.WORKFLOWS_VIEW)
    found = store.get(access.workspace.id, trigger_id)
    if found is None:
        raise NotFoundError
    return found


def get_workflow(access: Access, workflow_id: UUID) -> WorkflowInfo:
    authorize(access, Action.WORKFLOWS_VIEW)
    found = workflow_info(access.workspace.id, workflow_id)
    if found is None:
        raise NotFoundError
    return found


def _schedule(
    expression: str, timezone: str, overlap: str, now: datetime, min_minutes: int
) -> dict[str, Any]:
    zone = check_timezone(timezone)
    clean = check_expression(expression, zone, now, min_minutes=min_minutes)
    return {
        "expression": clean,
        "timezone": zone,
        "overlap": check_choice("overlap", overlap, Overlap.ALL),
        "next_fire_at": next_fire(clean, zone, now),
    }


def _room(access: Access, workflow_id: UUID, store: TriggerStore) -> WorkflowInfo:
    authorize(access, Action.TRIGGERS_EDIT)
    workflow = get_workflow(access, workflow_id)
    if store.count(workflow_id) >= MAX_TRIGGERS:
        raise TriggerLimitError
    return workflow


def create_webhook(
    access: Access,
    workflow_id: UUID,
    name: str,
    mode: str,
    *,
    ip: str,
    now: datetime,
    store: TriggerStore,
    cipher: Cipher,
) -> tuple[TriggerInfo, str]:
    """Devuelve también el secreto: es la única vez que se puede ver."""
    _room(access, workflow_id, store)
    clean = check_name(name)
    check_choice("signature_mode", mode, SignatureMode.ALL)
    trigger_id, secret = uuid7(), new_secret()
    sealed = cipher.seal(secret.encode(), secret_context(trigger_id))
    store.create_webhook(
        trigger_id, workflow_id, clean, new_public_id(), mode, sealed, access.user_id, now
    )
    info = get_trigger(access, trigger_id, store=store)
    _record(Actions.CREATED, access, info, ip)
    return info, secret


def create_cron(
    access: Access,
    workflow_id: UUID,
    name: str,
    expression: str,
    timezone: str,
    overlap: str,
    *,
    ip: str,
    now: datetime,
    store: TriggerStore,
    min_minutes: int,
) -> TriggerInfo:
    _room(access, workflow_id, store)
    clean = check_name(name)
    schedule = _schedule(expression, timezone, overlap, now, min_minutes)
    trigger_id = uuid7()
    store.create_cron(trigger_id, workflow_id, clean, schedule, access.user_id, now)
    info = get_trigger(access, trigger_id, store=store)
    _record(Actions.CREATED, access, info, ip)
    return info


def update_webhook(
    access: Access, trigger_id: UUID, name: str, mode: str, *, ip: str, store: TriggerStore
) -> TriggerInfo:
    current = _editable(access, trigger_id, Kind.WEBHOOK, store)
    clean = check_name(name)
    check_choice("signature_mode", mode, SignatureMode.ALL)
    store.rename(current.id, clean)
    store.set_mode(current.id, mode)
    return _updated(access, trigger_id, ip, store)


def update_cron(
    access: Access,
    trigger_id: UUID,
    name: str,
    expression: str,
    timezone: str,
    overlap: str,
    *,
    ip: str,
    now: datetime,
    store: TriggerStore,
    min_minutes: int,
) -> TriggerInfo:
    current = _editable(access, trigger_id, Kind.CRON, store)
    clean = check_name(name)
    schedule = _schedule(expression, timezone, overlap, now, min_minutes)
    if not current.enabled:
        schedule["next_fire_at"] = None
    store.rename(current.id, clean)
    store.set_schedule(current.id, schedule)
    return _updated(access, trigger_id, ip, store)


def set_enabled(
    access: Access,
    trigger_id: UUID,
    enabled: bool,
    *,
    ip: str,
    now: datetime,
    store: TriggerStore,
) -> TriggerInfo:
    """Al reactivar un horario se cuenta desde ahora: no recupera lo que pasó apagado."""
    current = _editable(access, trigger_id, None, store)
    if current.enabled == enabled:
        return current
    if current.cron:
        cron = current.cron
        upcoming = next_fire(cron.expression, cron.timezone, now) if enabled else None
        store.advance_cron(trigger_id, upcoming)
    store.set_enabled(trigger_id, enabled)
    info = get_trigger(access, trigger_id, store=store)
    _record(Actions.ENABLED if enabled else Actions.DISABLED, access, info, ip)
    return info


def rotate_secret(
    access: Access, trigger_id: UUID, *, ip: str, store: TriggerStore, cipher: Cipher
) -> tuple[TriggerInfo, str]:
    """El secreto anterior deja de servir en el momento."""
    current = _editable(access, trigger_id, Kind.WEBHOOK, store)
    secret = new_secret()
    store.set_secret(trigger_id, cipher.seal(secret.encode(), secret_context(trigger_id)))
    _record(Actions.SECRET_ROTATED, access, current, ip)
    return current, secret


def delete_trigger(access: Access, trigger_id: UUID, *, ip: str, store: TriggerStore) -> None:
    current = _editable(access, trigger_id, None, store)
    if not store.delete(access.workspace.id, trigger_id):
        raise NotFoundError
    _record(Actions.DELETED, access, current, ip)


def _editable(
    access: Access, trigger_id: UUID, kind: str | None, store: TriggerStore
) -> TriggerInfo:
    current = get_trigger(access, trigger_id, store=store)
    authorize(access, Action.TRIGGERS_EDIT)
    if kind is not None and current.kind != kind:
        raise InvalidTriggerError("kind", "Ese disparador es de otro tipo.")
    return current


def _updated(access: Access, trigger_id: UUID, ip: str, store: TriggerStore) -> TriggerInfo:
    info = get_trigger(access, trigger_id, store=store)
    _record(Actions.UPDATED, access, info, ip)
    return info


def _record(action: str, access: Access, info: TriggerInfo, ip: str) -> None:
    record_event(
        action,
        workspace_id=access.workspace.id,
        actor_id=access.user_id,
        target_type="trigger",
        target_id=str(info.id),
        metadata={"name": info.name, "kind": info.kind, "workflow": info.workflow_name},
        ip=ip or None,
    )
