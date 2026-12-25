"""Pantallas de credenciales. Un valor guardado nunca vuelve al navegador."""

from collections.abc import Mapping
from typing import Any
from uuid import UUID

from django.contrib import messages
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone

from cauce.identity.api import accounts_by_id
from cauce.shared.api import DomainError, NotFoundError
from cauce.shared.interface.request_meta import client_ip
from cauce.vault.application import credentials, rotation
from cauce.vault.domain.credentials import CredentialInfo
from cauce.vault.domain.errors import (
    CredentialInUseError,
    CredentialNameTakenError,
    InvalidCredentialError,
)
from cauce.vault.domain.providers import PROVIDERS, Provider, get_provider
from cauce.vault.interface import deps
from cauce.workspaces.api import Access, Action, workspace_view

# Primero lo que más se usa; al final, lo que pide conocer el servicio por dentro.
PROVIDER_GROUPS = (
    (
        "Mensajes y correo",
        (
            ("slack", "chat"),
            ("discord", "chat"),
            ("telegram", "chat"),
            ("email_api", "mail"),
            ("smtp", "mail"),
        ),
    ),
    (
        "Otros programas",
        (
            ("github", "external"),
            ("http_bearer", "globe"),
            ("http_header", "globe"),
            ("http_basic", "globe"),
        ),
    ),
)


def _go(access: Access) -> HttpResponse:
    return redirect(reverse("vault:credentials", kwargs={"slug": access.workspace.slug}))


def _fields(
    provider: Provider, data: Mapping[str, str] | None, errors: dict[str, str]
) -> list[dict[str, Any]]:
    """Campos para la plantilla. Un secreto escrito nunca se devuelve, ni con errores."""
    return [
        {
            "spec": spec,
            "id": f"campo-{spec.name}",
            "value": ""
            if spec.is_secret
            else (spec.default if data is None else data.get(spec.name, spec.default)),
            "error": errors.get(spec.name, ""),
        }
        for spec in provider.fields
    ]


def _values(request: HttpRequest, provider: Provider) -> dict[str, str]:
    return {spec.name: request.POST.get(spec.name, "") for spec in provider.fields}


def _form_errors(error: DomainError) -> dict[str, str]:
    if isinstance(error, InvalidCredentialError):
        return error.fields
    if isinstance(error, CredentialNameTakenError):
        return {"name": error.detail}
    raise error


@workspace_view(Action.CREDENTIALS_VIEW)
def credential_list(request: HttpRequest, access: Access) -> HttpResponse:
    items = credentials.list_credentials(access, store=deps.store)
    people = accounts_by_id(item.created_by for item in items if item.created_by)
    rows = [
        {
            "credential": item,
            "provider": PROVIDERS[item.provider].label,
            "author": people[item.created_by].full_name
            if item.created_by in people
            else "Cuenta eliminada",
        }
        for item in items
    ]
    can_rotate = access.can(Action.CREDENTIALS_ROTATE_KEYS)
    context = {
        "access": access,
        "rows": rows,
        "can_edit": access.can(Action.CREDENTIALS_EDIT),
        "can_rotate": can_rotate,
        "stale": rotation.count_stale(access, store=deps.store, cipher=deps.cipher)
        if can_rotate
        else 0,
        "key_id": deps.cipher.primary_id,
    }
    return render(request, "vault/credentials.html", context)


@workspace_view(Action.CREDENTIALS_EDIT, methods=("GET", "POST"))
def new_credential(request: HttpRequest, access: Access) -> HttpResponse:
    key = request.POST.get("provider") or request.GET.get("proveedor", "")
    provider = get_provider(key)
    if provider is None:
        if request.method == "POST":
            raise Http404
        return render(
            request,
            "vault/providers.html",
            {
                "access": access,
                "groups": [
                    (title, [(PROVIDERS[key], icon) for key, icon in keys])
                    for title, keys in PROVIDER_GROUPS
                ],
            },
        )
    errors: dict[str, str] = {}
    data: Mapping[str, str] | None = request.POST if request.method == "POST" else None
    if request.method == "POST":
        try:
            info = credentials.create_credential(
                access,
                request.POST.get("name", ""),
                provider.key,
                _values(request, provider),
                ip=client_ip(request),
                now=timezone.now(),
                store=deps.store,
                cipher=deps.cipher,
            )
        except (InvalidCredentialError, CredentialNameTakenError) as error:
            errors = _form_errors(error)
        else:
            messages.success(request, f"Guardamos «{info.name}» cifrada.")
            return _go(access)
    context = {
        "access": access,
        "provider": provider,
        "name": data.get("name", "") if data is not None else "",
        "fields": _fields(provider, data, errors),
        "errors": errors,
    }
    return render(request, "vault/credential_form.html", context, status=422 if errors else 200)


@workspace_view(Action.CREDENTIALS_EDIT, methods=("GET", "POST"))
def replace_credential(request: HttpRequest, access: Access, credential_id: UUID) -> HttpResponse:
    try:
        current: CredentialInfo = credentials.get_credential(
            access, credential_id, store=deps.store
        )
    except NotFoundError as missing:
        raise Http404 from missing
    provider = PROVIDERS[current.provider]
    errors: dict[str, str] = {}
    data: Mapping[str, str] | None = request.POST if request.method == "POST" else None
    if request.method == "POST":
        try:
            info = credentials.replace_credential(
                access,
                credential_id,
                request.POST.get("name", ""),
                _values(request, provider),
                ip=client_ip(request),
                now=timezone.now(),
                store=deps.store,
                cipher=deps.cipher,
            )
        except NotFoundError as missing:
            raise Http404 from missing
        except (InvalidCredentialError, CredentialNameTakenError) as error:
            errors = _form_errors(error)
        else:
            messages.success(request, f"Reemplazamos el valor de «{info.name}».")
            return _go(access)
    context = {
        "access": access,
        "provider": provider,
        "credential": current,
        "name": data.get("name", "") if data is not None else current.name,
        "fields": _fields(provider, data, errors),
        "errors": errors,
    }
    return render(request, "vault/credential_form.html", context, status=422 if errors else 200)


@workspace_view(Action.CREDENTIALS_EDIT, methods=("POST",))
def delete_credential(request: HttpRequest, access: Access, credential_id: UUID) -> HttpResponse:
    try:
        credentials.delete_credential(
            access, credential_id, ip=client_ip(request), store=deps.store
        )
    except NotFoundError as missing:
        raise Http404 from missing
    except CredentialInUseError as in_use:
        messages.error(request, in_use.detail)
        return _go(access)
    messages.success(request, "Borramos la cuenta conectada.")
    return _go(access)


@workspace_view(Action.CREDENTIALS_ROTATE_KEYS, methods=("POST",))
def reseal(request: HttpRequest, access: Access) -> HttpResponse:
    result = rotation.reseal_workspace(
        access, ip=client_ip(request), store=deps.store, cipher=deps.cipher
    )
    messages.success(request, f"Recifrado con la llave actual: {result.done} credenciales.")
    if result.unreadable:
        messages.error(
            request,
            f"{len(result.unreadable)} credenciales no se pudieron abrir con ninguna llave "
            "configurada. Quedaron intactas: reemplaza su valor o pide revisar ENCRYPTION_KEYS.",
        )
    return _go(access)
