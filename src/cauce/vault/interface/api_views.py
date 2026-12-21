"""API v1 de credenciales. Los valores son de solo escritura: ninguna respuesta los trae."""

from typing import Any
from uuid import UUID

from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import serializers, status
from rest_framework.permissions import SAFE_METHODS
from rest_framework.request import Request
from rest_framework.response import Response

from cauce.shared.interface.request_meta import client_ip
from cauce.vault.application import credentials
from cauce.vault.domain.providers import PROVIDERS
from cauce.vault.interface import deps
from cauce.workspaces.api import Action, TokenApiView


class CredentialSerializer(serializers.Serializer[Any]):
    id = serializers.UUIDField()
    name = serializers.CharField()
    provider = serializers.CharField()
    hint = serializers.CharField(help_text="Últimos 4 caracteres del secreto, o vacío.")
    created_at = serializers.DateTimeField()
    replaced_at = serializers.DateTimeField()


class CredentialWriteSerializer(serializers.Serializer[Any]):
    name = serializers.CharField(max_length=100)
    provider = serializers.ChoiceField(choices=list(PROVIDERS), required=False)
    values = serializers.DictField(
        child=serializers.CharField(trim_whitespace=False, allow_blank=True),
        write_only=True,
        help_text="Campos del proveedor. Se cifran y nunca se devuelven.",
    )


class CredentialApiView(TokenApiView):
    def scope_for(self, method: str | None) -> Action:
        return Action.CREDENTIALS_VIEW if method in SAFE_METHODS else Action.CREDENTIALS_EDIT

    def _write(self, request: Request) -> dict[str, Any]:
        body = CredentialWriteSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        return dict(body.validated_data)


class CredentialListView(CredentialApiView):
    @extend_schema(responses=CredentialSerializer(many=True), summary="Credenciales del espacio")
    def get(self, request: Request) -> Response:
        items = credentials.list_credentials(self.token(request).access, store=deps.store)
        return Response(CredentialSerializer(items, many=True).data)

    @extend_schema(
        request=CredentialWriteSerializer,
        responses={201: CredentialSerializer},
        summary="Guardar una credencial",
    )
    def post(self, request: Request) -> Response:
        data = self._write(request)
        if "provider" not in data:
            raise serializers.ValidationError({"provider": "Este campo es obligatorio."})
        info = credentials.create_credential(
            self.token(request).access,
            data["name"],
            data["provider"],
            data["values"],
            ip=client_ip(request),
            now=timezone.now(),
            store=deps.store,
            cipher=deps.cipher,
        )
        return Response(CredentialSerializer(info).data, status=status.HTTP_201_CREATED)


class CredentialDetailView(CredentialApiView):
    @extend_schema(responses=CredentialSerializer, summary="Datos de una credencial, sin su valor")
    def get(self, request: Request, credential_id: UUID) -> Response:
        info = credentials.get_credential(
            self.token(request).access, credential_id, store=deps.store
        )
        return Response(CredentialSerializer(info).data)

    @extend_schema(
        request=CredentialWriteSerializer,
        responses=CredentialSerializer,
        summary="Reemplazar el valor completo",
    )
    def put(self, request: Request, credential_id: UUID) -> Response:
        data = self._write(request)
        info = credentials.replace_credential(
            self.token(request).access,
            credential_id,
            data["name"],
            data["values"],
            ip=client_ip(request),
            now=timezone.now(),
            store=deps.store,
            cipher=deps.cipher,
        )
        return Response(CredentialSerializer(info).data)

    @extend_schema(responses={204: None}, summary="Borrar una credencial")
    def delete(self, request: Request, credential_id: UUID) -> Response:
        credentials.delete_credential(
            self.token(request).access, credential_id, ip=client_ip(request), store=deps.store
        )
        return Response(status=status.HTTP_204_NO_CONTENT)
