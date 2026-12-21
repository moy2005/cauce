"""API v1 de flujos. Un grafo inválido responde 400 (problem+json) con los nodos culpables:

{"code": "invalid_graph", "problems": [{"code": "cycle", "nodes": ["a", "b"], ...}]}
"""

from typing import Any
from uuid import UUID

from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import serializers, status
from rest_framework.permissions import SAFE_METHODS
from rest_framework.request import Request
from rest_framework.response import Response

from cauce.graphs.api import Problem
from cauce.shared.interface.request_meta import client_ip
from cauce.workflows.application import workflows
from cauce.workflows.domain.definition import Definition, EdgeSpec, NodeSpec
from cauce.workflows.interface import deps
from cauce.workspaces.api import Action, TokenApiView


class WorkflowSerializer(serializers.Serializer[Any]):
    id = serializers.UUIDField()
    name = serializers.CharField()
    status = serializers.CharField()
    current_version = serializers.IntegerField(allow_null=True)
    has_draft = serializers.BooleanField()
    created_at = serializers.DateTimeField()
    updated_at = serializers.DateTimeField()


class WorkflowCreateSerializer(serializers.Serializer[Any]):
    name = serializers.CharField(max_length=200)


class WorkflowUpdateSerializer(serializers.Serializer[Any]):
    name = serializers.CharField(max_length=200, required=False)
    archived = serializers.BooleanField(required=False)


class NodeSerializer(serializers.Serializer[Any]):
    key = serializers.CharField(max_length=100)
    plugin = serializers.CharField(max_length=100)
    config = serializers.DictField(required=False, default=dict)
    credential_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    on_error = serializers.CharField(required=False, default="stop")
    retry_max = serializers.IntegerField(required=False, default=3)
    timeout_s = serializers.IntegerField(required=False, default=30)


class EdgeSerializer(serializers.Serializer[Any]):
    # «source» es un atributo de todo campo de DRF: se declaran aquí para no pisarlo.
    def get_fields(self) -> dict[str, serializers.Field[Any, Any, Any, Any]]:
        return {
            "source": serializers.CharField(max_length=100),
            "target": serializers.CharField(max_length=100),
            "kind": serializers.CharField(required=False, default="success"),
            "condition": serializers.CharField(
                required=False, default="", allow_blank=True, trim_whitespace=True
            ),
        }


class ProblemSerializer(serializers.Serializer[Any]):
    code = serializers.CharField()
    message = serializers.CharField()
    nodes = serializers.ListField(child=serializers.CharField())


class DefinitionSerializer(serializers.Serializer[Any]):
    nodes = NodeSerializer(many=True)
    edges = EdgeSerializer(many=True, required=False, default=list)


class DraftSerializer(DefinitionSerializer):
    problems = ProblemSerializer(
        many=True, read_only=True, help_text="Lo que hoy impide publicar. Vacío si se puede."
    )


class VersionSerializer(serializers.Serializer[Any]):
    number = serializers.IntegerField()
    published_at = serializers.DateTimeField()
    definition_hash = serializers.CharField()


class VersionDetailSerializer(VersionSerializer):
    nodes = NodeSerializer(many=True)
    edges = EdgeSerializer(many=True)


def _definition_data(definition: Definition) -> dict[str, Any]:
    return {
        "nodes": [
            {
                "key": n.key,
                "plugin": n.plugin,
                "config": dict(n.config),
                "credential_id": n.credential_id,
                "on_error": n.on_error,
                "retry_max": n.retry_max,
                "timeout_s": n.timeout_s,
            }
            for n in definition.nodes
        ],
        "edges": [
            {"source": e.source, "target": e.target, "kind": e.kind, "condition": e.condition}
            for e in definition.edges
        ],
    }


def _problems(problems: list[Problem]) -> list[dict[str, Any]]:
    return [{"code": p.code, "message": p.message, "nodes": list(p.nodes)} for p in problems]


class WorkflowApiView(TokenApiView):
    def scope_for(self, method: str | None) -> Action:
        return Action.WORKFLOWS_VIEW if method in SAFE_METHODS else Action.WORKFLOWS_EDIT


class WorkflowListView(WorkflowApiView):
    @extend_schema(responses=WorkflowSerializer(many=True), summary="Flujos del espacio")
    def get(self, request: Request) -> Response:
        items = workflows.list_workflows(self.token(request).access, store=deps.store)
        return Response(WorkflowSerializer(items, many=True).data)

    @extend_schema(
        request=WorkflowCreateSerializer,
        responses={201: WorkflowSerializer},
        summary="Crear un flujo (nace con su paso de inicio)",
    )
    def post(self, request: Request) -> Response:
        body = WorkflowCreateSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        info = workflows.create_workflow(
            self.token(request).access,
            body.validated_data["name"],
            ip=client_ip(request),
            now=timezone.now(),
            store=deps.store,
        )
        return Response(WorkflowSerializer(info).data, status=status.HTTP_201_CREATED)


class WorkflowDetailView(WorkflowApiView):
    @extend_schema(responses=WorkflowSerializer, summary="Datos de un flujo")
    def get(self, request: Request, workflow_id: UUID) -> Response:
        info = workflows.get_workflow(self.token(request).access, workflow_id, store=deps.store)
        return Response(WorkflowSerializer(info).data)

    @extend_schema(
        request=WorkflowUpdateSerializer,
        responses=WorkflowSerializer,
        summary="Renombrar, archivar o restaurar",
    )
    def patch(self, request: Request, workflow_id: UUID) -> Response:
        body = WorkflowUpdateSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        access, ip, now = self.token(request).access, client_ip(request), timezone.now()
        info = workflows.get_workflow(access, workflow_id, store=deps.store)
        if "name" in body.validated_data:
            info = workflows.rename_workflow(
                access, workflow_id, body.validated_data["name"], ip=ip, now=now, store=deps.store
            )
        if "archived" in body.validated_data:
            info = workflows.set_archived(
                access,
                workflow_id,
                body.validated_data["archived"],
                ip=ip,
                now=now,
                store=deps.store,
            )
        return Response(WorkflowSerializer(info).data)

    @extend_schema(responses={204: None}, summary="Borrar un flujo con todas sus versiones")
    def delete(self, request: Request, workflow_id: UUID) -> Response:
        workflows.delete_workflow(
            self.token(request).access, workflow_id, ip=client_ip(request), store=deps.store
        )
        return Response(status=status.HTTP_204_NO_CONTENT)


class DraftView(WorkflowApiView):
    def _response(self, request: Request, definition: Definition) -> Response:
        problems = workflows.check_for_publish(
            definition, access=self.token(request).access, credentials=deps.credentials
        )
        return Response({**_definition_data(definition), "problems": _problems(problems)})

    @extend_schema(responses=DraftSerializer, summary="Borrador (o la versión publicada)")
    def get(self, request: Request, workflow_id: UUID) -> Response:
        definition = workflows.working_definition(
            self.token(request).access, workflow_id, store=deps.store
        )
        return self._response(request, definition)

    @extend_schema(
        request=DefinitionSerializer,
        responses={200: DraftSerializer},
        summary="Reemplazar el borrador completo. Un ciclo responde 400 con sus nodos.",
    )
    def put(self, request: Request, workflow_id: UUID) -> Response:
        body = DefinitionSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        data = body.validated_data
        definition = Definition(
            nodes=tuple(NodeSpec(**node) for node in data["nodes"]),
            edges=tuple(EdgeSpec(**edge) for edge in data["edges"]),
        )
        saved = workflows.replace_definition(
            self.token(request).access,
            workflow_id,
            definition,
            now=timezone.now(),
            store=deps.store,
            credentials=deps.credentials,
        )
        return self._response(request, saved)


class PublishView(WorkflowApiView):
    @extend_schema(
        request=None,
        responses={201: VersionSerializer},
        summary="Publicar el borrador como versión nueva e inmutable",
    )
    def post(self, request: Request, workflow_id: UUID) -> Response:
        version = workflows.publish(
            self.token(request).access,
            workflow_id,
            ip=client_ip(request),
            now=timezone.now(),
            store=deps.store,
            credentials=deps.credentials,
        )
        return Response(VersionSerializer(version).data, status=status.HTTP_201_CREATED)


class VersionListView(WorkflowApiView):
    @extend_schema(responses=VersionSerializer(many=True), summary="Versiones publicadas")
    def get(self, request: Request, workflow_id: UUID) -> Response:
        items = workflows.list_versions(self.token(request).access, workflow_id, store=deps.store)
        return Response(VersionSerializer(items, many=True).data)


class VersionDetailView(WorkflowApiView):
    @extend_schema(responses=VersionDetailSerializer, summary="Una versión con su grafo")
    def get(self, request: Request, workflow_id: UUID, number: int) -> Response:
        version, definition = workflows.get_version(
            self.token(request).access, workflow_id, number, store=deps.store
        )
        return Response({**VersionSerializer(version).data, **_definition_data(definition)})
