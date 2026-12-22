"""API v1 de disparadores y ejecuciones."""

from typing import Any
from uuid import UUID

from django.conf import settings
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import serializers, status
from rest_framework.permissions import SAFE_METHODS
from rest_framework.request import Request
from rest_framework.response import Response

from cauce.engine.api import get_run, recent_runs, run_now
from cauce.shared.interface.request_meta import client_ip
from cauce.triggers.application import triggers
from cauce.triggers.domain.triggers import Kind, Overlap, SignatureMode, TriggerInfo
from cauce.triggers.interface import deps
from cauce.workspaces.api import Action, TokenApiView


class TriggerSerializer(serializers.Serializer[Any]):
    id = serializers.UUIDField()
    workflow_id = serializers.UUIDField()
    kind = serializers.CharField()
    name = serializers.CharField()
    enabled = serializers.BooleanField()
    created_at = serializers.DateTimeField()
    url = serializers.CharField(allow_null=True)
    signature_mode = serializers.CharField(allow_null=True)
    expression = serializers.CharField(allow_null=True)
    timezone = serializers.CharField(allow_null=True)
    overlap = serializers.CharField(allow_null=True)
    next_fire_at = serializers.DateTimeField(allow_null=True)


class TriggerWithSecretSerializer(TriggerSerializer):
    secret = serializers.CharField(
        required=False, help_text="Solo al crear o rotar un webhook. No se vuelve a mostrar."
    )


class TriggerCreateSerializer(serializers.Serializer[Any]):
    kind = serializers.ChoiceField(choices=Kind.ALL)
    name = serializers.CharField(max_length=200)
    signature_mode = serializers.ChoiceField(
        choices=SignatureMode.ALL, required=False, default=SignatureMode.STANDARD
    )
    expression = serializers.CharField(required=False, default="", max_length=200)
    timezone = serializers.CharField(required=False, default="UTC", max_length=64)
    overlap = serializers.ChoiceField(choices=Overlap.ALL, required=False, default=Overlap.SKIP)


class TriggerUpdateSerializer(serializers.Serializer[Any]):
    name = serializers.CharField(max_length=200, required=False)
    enabled = serializers.BooleanField(required=False)
    signature_mode = serializers.ChoiceField(choices=SignatureMode.ALL, required=False)
    expression = serializers.CharField(required=False, max_length=200)
    timezone = serializers.CharField(required=False, max_length=64)
    overlap = serializers.ChoiceField(choices=Overlap.ALL, required=False)


class RunSerializer(serializers.Serializer[Any]):
    id = serializers.UUIDField()
    workflow_id = serializers.UUIDField()
    trigger_id = serializers.UUIDField(allow_null=True)
    status = serializers.CharField()
    created_at = serializers.DateTimeField()
    started_at = serializers.DateTimeField(allow_null=True)
    finished_at = serializers.DateTimeField(allow_null=True)
    error_code = serializers.CharField()
    error_message = serializers.CharField()


class StepSerializer(serializers.Serializer[Any]):
    node_key = serializers.CharField()
    status = serializers.CharField()
    attempts = serializers.IntegerField()
    output = serializers.JSONField()
    error_code = serializers.CharField()
    error_message = serializers.CharField()


class RunDetailSerializer(RunSerializer):
    input = serializers.JSONField()
    steps = StepSerializer(many=True)


class RunCreateSerializer(serializers.Serializer[Any]):
    input = serializers.JSONField(required=False, default=dict)


def _data(info: TriggerInfo, secret: str | None = None) -> dict[str, Any]:
    webhook, cron = info.webhook, info.cron
    data = {
        "id": info.id,
        "workflow_id": info.workflow_id,
        "kind": info.kind,
        "name": info.name,
        "enabled": info.enabled,
        "created_at": info.created_at,
        "url": deps.public_url(webhook.public_id) if webhook else None,
        "signature_mode": webhook.signature_mode if webhook else None,
        "expression": cron.expression if cron else None,
        "timezone": cron.timezone if cron else None,
        "overlap": cron.overlap if cron else None,
        "next_fire_at": cron.next_fire_at if cron else None,
    }
    if secret is None:
        return dict(TriggerSerializer(data).data)
    return dict(TriggerWithSecretSerializer({**data, "secret": secret}).data)


class TriggerApiView(TokenApiView):
    def scope_for(self, method: str | None) -> Action:
        return Action.WORKFLOWS_VIEW if method in SAFE_METHODS else Action.TRIGGERS_EDIT


class TriggerListView(TriggerApiView):
    @extend_schema(responses=TriggerSerializer(many=True), summary="Disparadores de un flujo")
    def get(self, request: Request, workflow_id: UUID) -> Response:
        items = triggers.list_triggers(
            self.token(request).access, store=deps.store, workflow_id=workflow_id
        )
        return Response([_data(item) for item in items])

    @extend_schema(
        request=TriggerCreateSerializer,
        responses={201: TriggerWithSecretSerializer},
        summary="Crear un webhook o un horario. El secreto se muestra solo aquí.",
    )
    def post(self, request: Request, workflow_id: UUID) -> Response:
        body = TriggerCreateSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        data, access = body.validated_data, self.token(request).access
        ip, now, secret = client_ip(request), timezone.now(), None
        if data["kind"] == Kind.WEBHOOK:
            info, secret = triggers.create_webhook(
                access,
                workflow_id,
                data["name"],
                data["signature_mode"],
                ip=ip,
                now=now,
                store=deps.store,
                cipher=deps.cipher(),
            )
        else:
            info = triggers.create_cron(
                access,
                workflow_id,
                data["name"],
                data["expression"],
                data["timezone"],
                data["overlap"],
                ip=ip,
                now=now,
                store=deps.store,
                min_minutes=settings.SCHEDULE_MIN_MINUTES,
            )
        deps.sync_edge()
        return Response(_data(info, secret), status=status.HTTP_201_CREATED)


class TriggerView(TriggerApiView):
    @extend_schema(responses=TriggerSerializer, summary="Datos de un disparador")
    def get(self, request: Request, trigger_id: UUID) -> Response:
        info = triggers.get_trigger(self.token(request).access, trigger_id, store=deps.store)
        return Response(_data(info))

    @extend_schema(
        request=TriggerUpdateSerializer,
        responses=TriggerSerializer,
        summary="Cambiar, activar o desactivar",
    )
    def patch(self, request: Request, trigger_id: UUID) -> Response:
        body = TriggerUpdateSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        data = dict(body.validated_data)
        access, ip, now = self.token(request).access, client_ip(request), timezone.now()
        info = triggers.get_trigger(access, trigger_id, store=deps.store)
        enabled = data.pop("enabled", None)
        name = data.pop("name", info.name)
        if info.webhook and (data or name != info.name):
            info = triggers.update_webhook(
                access,
                trigger_id,
                name,
                data.get("signature_mode", info.webhook.signature_mode),
                ip=ip,
                store=deps.store,
            )
        elif info.cron and (data or name != info.name):
            info = triggers.update_cron(
                access,
                trigger_id,
                name,
                data.get("expression", info.cron.expression),
                data.get("timezone", info.cron.timezone),
                data.get("overlap", info.cron.overlap),
                ip=ip,
                now=now,
                store=deps.store,
                min_minutes=settings.SCHEDULE_MIN_MINUTES,
            )
        if enabled is not None:
            info = triggers.set_enabled(
                access, trigger_id, enabled, ip=ip, now=now, store=deps.store
            )
        deps.sync_edge()
        return Response(_data(info))

    @extend_schema(responses={204: None}, summary="Borrar un disparador")
    def delete(self, request: Request, trigger_id: UUID) -> Response:
        triggers.delete_trigger(
            self.token(request).access, trigger_id, ip=client_ip(request), store=deps.store
        )
        deps.sync_edge()
        return Response(status=status.HTTP_204_NO_CONTENT)


class RotateSecretView(TriggerApiView):
    @extend_schema(
        request=None,
        responses=TriggerWithSecretSerializer,
        summary="Cambiar el secreto de un webhook. El anterior deja de servir en el momento.",
    )
    def post(self, request: Request, trigger_id: UUID) -> Response:
        info, secret = triggers.rotate_secret(
            self.token(request).access,
            trigger_id,
            ip=client_ip(request),
            store=deps.store,
            cipher=deps.cipher(),
        )
        return Response(_data(info, secret))


class RunApiView(TokenApiView):
    def scope_for(self, method: str | None) -> Action:
        return Action.RUNS_VIEW if method in SAFE_METHODS else Action.RUNS_EXECUTE


class RunListView(RunApiView):
    @extend_schema(responses=RunSerializer(many=True), summary="Últimas 50 ejecuciones de un flujo")
    def get(self, request: Request, workflow_id: UUID) -> Response:
        items = recent_runs(self.token(request).access, workflow_id, 50)
        return Response(RunSerializer(items, many=True).data)

    @extend_schema(
        request=RunCreateSerializer,
        responses={202: RunSerializer},
        summary="Ejecutar a mano la última versión publicada",
    )
    def post(self, request: Request, workflow_id: UUID) -> Response:
        body = RunCreateSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        access = self.token(request).access
        run_id = run_now(access, workflow_id, body.validated_data["input"], ip=client_ip(request))
        run, _ = get_run(access, run_id)
        return Response(RunSerializer(run).data, status=status.HTTP_202_ACCEPTED)


class RunView(RunApiView):
    @extend_schema(responses=RunDetailSerializer, summary="Una ejecución con sus pasos")
    def get(self, request: Request, run_id: UUID) -> Response:
        run, steps = get_run(self.token(request).access, run_id)
        data = dict(RunSerializer(run).data)
        return Response(RunDetailSerializer({**data, "input": run.input, "steps": steps}).data)
