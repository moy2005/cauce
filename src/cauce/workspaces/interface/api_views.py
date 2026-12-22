"""API v1 de espacio. El token decide el espacio: no hay ids de espacio en la URL."""

from typing import Any
from uuid import UUID

from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import serializers
from rest_framework.exceptions import ValidationError
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from cauce.audit.api import list_events
from cauce.workspaces.application import members
from cauce.workspaces.application.tokens import TokenAccess
from cauce.workspaces.domain.policy import Action
from cauce.workspaces.interface import deps
from cauce.workspaces.interface.authentication import (
    ApiTokenAuthentication,
    HasTokenScope,
    TokenRateThrottle,
)

AUDIT_PAGE = 50


class WorkspaceSerializer(serializers.Serializer[Any]):
    id = serializers.UUIDField()
    name = serializers.CharField()
    slug = serializers.CharField()


class TokenSerializer(serializers.Serializer[Any]):
    name = serializers.CharField()
    prefix = serializers.CharField()
    scopes = serializers.ListField(child=serializers.CharField())
    expires_at = serializers.DateTimeField()
    role = serializers.CharField(
        help_text="Rol actual de quien creó el token; limita sus alcances."
    )
    workspace = WorkspaceSerializer()


class MemberSerializer(serializers.Serializer[Any]):
    user_id = serializers.UUIDField()
    full_name = serializers.CharField()
    email = serializers.EmailField()
    role = serializers.CharField()
    joined_at = serializers.DateTimeField()


class AuditEventSerializer(serializers.Serializer[Any]):
    id = serializers.UUIDField()
    action = serializers.CharField()
    at = serializers.DateTimeField()
    actor_id = serializers.UUIDField(allow_null=True)
    target_type = serializers.CharField()
    target_id = serializers.CharField()
    metadata = serializers.DictField()


class TokenApiView(APIView):
    authentication_classes = (ApiTokenAuthentication,)
    permission_classes = (HasTokenScope,)
    throttle_classes = (TokenRateThrottle,)
    required_scope: Action | None = None

    def token(self, request: Request) -> TokenAccess:
        auth = request.auth
        assert isinstance(auth, TokenAccess)  # noqa: S101 - HasTokenScope ya lo garantizó.
        return auth


class CurrentTokenView(TokenApiView):
    @extend_schema(responses=TokenSerializer, summary="Datos del token en uso")
    def get(self, request: Request) -> Response:
        token = self.token(request)
        data = {
            "name": token.token.name,
            "prefix": token.token.prefix,
            "scopes": [str(scope) for scope in token.token.scopes],
            "expires_at": token.token.expires_at,
            "role": token.access.role,
            "workspace": token.access.workspace,
        }
        return Response(TokenSerializer(data).data)


class MemberListView(TokenApiView):
    required_scope = Action.MEMBERS_VIEW

    @extend_schema(responses=MemberSerializer(many=True), summary="Miembros del espacio")
    def get(self, request: Request) -> Response:
        people = members.list_members(self.token(request).access, store=deps.store)
        return Response(MemberSerializer(people, many=True).data)


class AuditEventListView(TokenApiView):
    required_scope = Action.AUDIT_VIEW

    @extend_schema(
        responses=AuditEventSerializer(many=True),
        summary="Bitácora del espacio, de la más reciente a la más antigua",
        parameters=[OpenApiParameter("before", UUID, description="Id del último evento visto")],
    )
    def get(self, request: Request) -> Response:
        try:
            before = (
                UUID(request.query_params["before"]) if "before" in request.query_params else None
            )
        except ValueError as invalid:
            raise ValidationError({"before": "Debe ser un id de evento."}) from invalid
        workspace_id = self.token(request).access.workspace.id
        events = list_events(workspace_id, limit=AUDIT_PAGE, before=before)
        return Response(AuditEventSerializer(events, many=True).data)
