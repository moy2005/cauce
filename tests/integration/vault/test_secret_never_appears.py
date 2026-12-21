"""«El secreto nunca aparece» (criterio de cierre de la fase 4, PLAN.md §9).

Guarda credenciales de todos los proveedores con un valor canario y recorre todo lo que
alguien puede ver: cada pantalla de espacio, la API, la bitácora y los logs.
"""

import io
import json
import logging
import re

import pytest
import structlog
from django.test import Client
from django.urls import URLPattern, reverse
from structlog.stdlib import ProcessorFormatter

from cauce.audit.infrastructure.models import AuditEvent
from cauce.shared.domain.redaction import secret_scope
from cauce.vault.application.credentials import reveal
from cauce.vault.domain.providers import PROVIDERS
from cauce.vault.infrastructure.models import Credential
from cauce.vault.interface import deps
from cauce.vault.interface.urls import workspace_patterns as vault_patterns
from cauce.workspaces.interface.access import ALLOWED_METHODS
from cauce.workspaces.interface.urls import workspace_patterns
from tests.integration.vault.conftest import CANARY, Owner
from tests.unit.vault.test_providers import VALID

pytestmark = pytest.mark.django_db


def _with_canary(provider: str) -> dict[str, str]:
    """Cada campo secreto lleva el canario, respetando el formato del proveedor."""
    values = dict(VALID[provider])
    for spec in PROVIDERS[provider].fields:
        if spec.is_secret:
            values[spec.name] = values[spec.name] + CANARY
    return values


def _fill_vault(owner: Owner) -> None:
    for key in PROVIDERS:
        data = {"provider": key, "name": f"Credencial {key}", **_with_canary(key)}
        response = owner.client.post(owner.url("nueva/"), data)
        assert response.status_code == 302, (key, response.content.decode()[:300])
        credential = Credential.objects.get(name=f"Credencial {key}")
        replace = owner.client.post(owner.url(f"{credential.id}/reemplazar/"), data)
        assert replace.status_code == 302


def _pages(owner: Owner) -> list[str]:
    credential = Credential.objects.first()
    assert credential is not None
    ids = {"credential_id": credential.id, "user_id": owner.user.id}
    urls = []
    for namespace, patterns in (("workspaces", workspace_patterns), ("vault", vault_patterns)):
        for route in patterns:
            if not isinstance(route, URLPattern) or "GET" not in getattr(
                route.callback, ALLOWED_METHODS
            ):
                continue
            names = re.findall(r"<\w+:(\w+)>", str(route.pattern))
            kwargs = {"slug": owner.workspace.slug, **{n: ids[n] for n in names}}
            urls.append(reverse(f"{namespace}:{route.name}", kwargs=kwargs))
    urls += [owner.url(f"nueva/?proveedor={key}") for key in PROVIDERS]
    return urls


def test_canary_never_leaves_the_vault(owner: Owner) -> None:
    _fill_vault(owner)
    seen = []

    for url in _pages(owner):
        response = owner.client.get(url)
        assert response.status_code == 200, url
        seen.append((url, response.content.decode()))

    token = owner.api_token(["credentials.view", "audit.view"])
    api = Client(HTTP_AUTHORIZATION=f"Bearer {token}")
    for path in ["credentials/", "audit-events/"]:
        response = api.get(f"/api/v1/{path}")
        assert response.status_code == 200, path
        seen.append((path, response.content.decode()))
    for credential in Credential.objects.all():
        detail = api.get(f"/api/v1/credentials/{credential.id}/")
        seen.append((str(credential.id), detail.content.decode()))
        assert CANARY.encode() not in bytes(credential.ciphertext)

    seen.append(("bitácora", json.dumps(list(AuditEvent.objects.values("metadata")))))

    # El motor (fase 7) descifra para usar; si un servicio externo devuelve el secreto en un
    # error y se registra, el log lo oculta.
    console = next(
        h for h in logging.getLogger().handlers if isinstance(h.formatter, ProcessorFormatter)
    )
    assert isinstance(console, logging.StreamHandler)
    output = io.StringIO()
    previous = console.setStream(output)
    try:
        _use_and_fail(owner)
    finally:
        console.setStream(previous)
    logs = output.getvalue()
    assert "fallo_externo" in logs
    assert "respuesta:" in logs
    seen.append(("logs", logs))

    assert len(seen) > 25
    leaks = [where for where, text in seen if CANARY in text]
    assert leaks == []
    masked = [json.loads(line) for line in logs.splitlines()]
    assert sum("•••" in json.dumps(e, ensure_ascii=False) for e in masked) == 2 * len(PROVIDERS)


def _use_and_fail(owner: Owner) -> None:
    with secret_scope():
        for credential in Credential.objects.all():
            values = reveal(owner.workspace.id, credential.id, store=deps.store, cipher=deps.cipher)
            structlog.get_logger("prueba").error("fallo_externo", respuesta=json.dumps(values))
            logging.getLogger("prueba.stdlib").error("respuesta: %s", values)
