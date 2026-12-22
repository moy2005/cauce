"""API v1 de ejecuciones."""

from typing import Any
from uuid import UUID

from drf_spectacular.utils import extend_schema
from rest_framework import serializers, status
from rest_framework.permissions import SAFE_METHODS
from rest_framework.request import Request
from rest_framework.response import Response

from cauce.engine.application import runs
from cauce.engine.domain.runs import RunFilters
from cauce.engine.domain.states import RunStatus
from cauce.engine.interface import deps
from cauce.shared.interface.request_meta import client_ip
from cauce.workspaces.api import Action, TokenApiView

PAGE = 50


class RunSerializer(serializers.Serializer[Any]):
    id = serializers.UUIDField()
    workflow_id = serializers.UUIDField()
    trigger_id = serializers.UUIDField(allow_null=True)
    parent_id = serializers.UUIDField(allow_null=True)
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


class RunQuerySerializer(serializers.Serializer[Any]):
    status = serializers.ChoiceField(choices=RunStatus.ALL, required=False, default="")
    workflow_id = serializers.UUIDField(required=False, default=None)
    since = serializers.DateTimeField(required=False, default=None)
    until = serializers.DateTimeField(required=False, default=None, help_text="Sin incluirla.")
    before = serializers.UUIDField(
        required=False, default=None, help_text="Id de la última de la página anterior."
    )


class RunApiView(TokenApiView):
    def scope_for(self, method: str | None) -> Action:
        return Action.RUNS_VIEW if method in SAFE_METHODS else Action.RUNS_EXECUTE


class RunListView(RunApiView):
    @extend_schema(
        parameters=[RunQuerySerializer],
        responses=RunSerializer(many=True),
        summary="Ejecuciones del espacio, de 50 en 50, de la más nueva a la más vieja",
    )
    def get(self, request: Request) -> Response:
        query = RunQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        data = query.validated_data
        statuses = (data["status"],) if data["status"] else ()
        filters = RunFilters(statuses, data["workflow_id"], data["since"], data["until"])
        items = runs.list_runs(
            self.token(request).access,
            filters,
            before=data["before"],
            limit=PAGE,
            engine=deps.engine(),
        )
        return Response(RunSerializer(items, many=True).data)


class WorkflowRunsView(RunApiView):
    @extend_schema(responses=RunSerializer(many=True), summary="Últimas 50 ejecuciones de un flujo")
    def get(self, request: Request, workflow_id: UUID) -> Response:
        items = runs.recent_runs(
            self.token(request).access, workflow_id, PAGE, engine=deps.engine()
        )
        return Response(RunSerializer(items, many=True).data)

    @extend_schema(
        request=RunCreateSerializer,
        responses={202: RunSerializer},
        summary="Ejecutar a mano la última versión publicada",
    )
    def post(self, request: Request, workflow_id: UUID) -> Response:
        body = RunCreateSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        access, engine = self.token(request).access, deps.engine()
        run_id = runs.run_now(
            access, workflow_id, body.validated_data["input"], ip=client_ip(request), engine=engine
        )
        run, _ = runs.get_run(access, run_id, engine=engine)
        return Response(RunSerializer(run).data, status=status.HTTP_202_ACCEPTED)


class RunView(RunApiView):
    @extend_schema(responses=RunDetailSerializer, summary="Una ejecución con sus pasos")
    def get(self, request: Request, run_id: UUID) -> Response:
        run, steps = runs.get_run(self.token(request).access, run_id, engine=deps.engine())
        data = dict(RunSerializer(run).data)
        return Response(RunDetailSerializer({**data, "input": run.input, "steps": steps}).data)


class CancelView(TokenApiView):
    required_scope = Action.RUNS_CANCEL

    @extend_schema(request=None, responses=RunSerializer, summary="Cancelar una ejecución activa")
    def post(self, request: Request, run_id: UUID) -> Response:
        access, engine = self.token(request).access, deps.engine()
        runs.cancel_run(access, run_id, ip=client_ip(request), engine=engine)
        run, _ = runs.get_run(access, run_id, engine=engine)
        return Response(RunSerializer(run).data)


class RetryView(TokenApiView):
    required_scope = Action.RUNS_RETRY

    @extend_schema(
        request=None,
        responses={202: RunSerializer},
        summary="Reintentar desde el fallo: crea una ejecución nueva",
    )
    def post(self, request: Request, run_id: UUID) -> Response:
        access, engine = self.token(request).access, deps.engine()
        child = runs.retry_run(access, run_id, ip=client_ip(request), engine=engine)
        run, _ = runs.get_run(access, child, engine=engine)
        return Response(RunSerializer(run).data, status=status.HTTP_202_ACCEPTED)
