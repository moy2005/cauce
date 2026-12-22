"""Cliente HTTP seguro para los plugins (PLAN.md §8).

- Solo `http` y `https`, sin usuario ni contraseña en la URL.
- Resuelve el nombre una vez, valida la IP y se conecta **a esa IP** (con el nombre en
  `Host` y en SNI), así un DNS que cambia entre la validación y la conexión no sirve.
- Sigue hasta 3 redirecciones, validando cada una; si cambia de servidor, quita la
  autenticación.
- Respuesta de hasta 5 MB y 30 s en total.
"""

import ssl
import time
from collections.abc import Mapping
from functools import cache, cached_property
from typing import Any
from urllib.parse import urljoin

import httpx

from cauce.plugins.domain.contract import HttpResponse, PermanentError, TransientError
from cauce.plugins.infrastructure.network import (
    BlockedDestinationError,
    Resolver,
    safe_address,
    system_resolver,
)

MAX_REDIRECTS = 3
MAX_RESPONSE_BYTES = 5 * 1024 * 1024
TIMEOUT_S = 30.0
REDIRECTS = {301, 302, 303, 307, 308}
_SENSITIVE = {"authorization", "cookie", "proxy-authorization"}
USER_AGENT = "Cauce/1.0 (+https://github.com/moy2005/cauce)"


@cache
def _tls() -> ssl.SSLContext:
    """Cargar los certificados raíz tarda (medio segundo en Windows): una vez por proceso."""
    return httpx.create_ssl_context(trust_env=False)


class SafeHttpClient:
    def __init__(
        self,
        *,
        resolver: Resolver = system_resolver,
        transport: httpx.BaseTransport | None = None,
        timeout: float = TIMEOUT_S,
        max_bytes: int = MAX_RESPONSE_BYTES,
    ) -> None:
        self._resolver = resolver
        self._timeout = timeout
        self._max_bytes = max_bytes
        self._transport = transport

    @cached_property
    def _client(self) -> httpx.Client:
        """Se crea al primer uso: la mayoría de los pasos no salen a la red."""
        return httpx.Client(
            transport=self._transport,
            timeout=httpx.Timeout(self._timeout),
            follow_redirects=False,
            trust_env=False,  # sin proxies del entorno: la IP validada es la que se usa
            verify=_tls() if self._transport is None else True,
        )

    def _pin(self, url: httpx.URL) -> tuple[httpx.URL, str]:
        if url.scheme not in {"http", "https"}:
            raise BlockedDestinationError("Solo se permiten direcciones http o https.")
        if url.userinfo:
            raise BlockedDestinationError("La URL no puede llevar usuario ni contraseña.")
        host = url.host
        port = url.port or (443 if url.scheme == "https" else 80)
        address = safe_address(host, port, self._resolver)
        default = (url.scheme, port) in {("http", 80), ("https", 443)}
        host_header = host if default else f"{host}:{port}"
        return url.copy_with(host=address), host_header

    def request(
        self,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        params: Mapping[str, str] | None = None,
        json: Any = None,
        auth: tuple[str, str] | None = None,
    ) -> HttpResponse:
        deadline = time.monotonic() + self._timeout
        try:
            current = httpx.URL(url)
            if params:
                current = current.copy_merge_params(dict(params))
        except (httpx.InvalidURL, ValueError, TypeError) as bad:
            raise BlockedDestinationError("La URL no es válida.") from bad
        sent_headers = {"User-Agent": USER_AGENT, **dict(headers or {})}
        body = json
        for _hop in range(MAX_REDIRECTS + 1):
            pinned, host_header = self._pin(current)
            try:
                response = self._send(
                    method, pinned, current.host, host_header, sent_headers, body, auth, deadline
                )
            except httpx.TimeoutException as slow:
                raise TransientError("El servidor tardó demasiado.", code="timeout") from slow
            except httpx.TransportError as broken:
                raise TransientError(
                    f"No se pudo conectar: {type(broken).__name__}.", code="network"
                ) from broken
            if response.status not in REDIRECTS or "location" not in response.headers:
                return response
            following = httpx.URL(urljoin(str(current), response.headers["location"]))
            if following.host != current.host:
                sent_headers = {
                    k: v for k, v in sent_headers.items() if k.lower() not in _SENSITIVE
                }
                auth = None
            if response.status == 303 or (response.status in {301, 302} and method != "GET"):
                method, body = "GET", None
            current = following
        raise PermanentError(f"Más de {MAX_REDIRECTS} redirecciones.", code="too_many_redirects")

    def _send(
        self,
        method: str,
        pinned: httpx.URL,
        host: str,
        host_header: str,
        headers: dict[str, str],
        body: Any,
        auth: tuple[str, str] | None,
        deadline: float,
    ) -> HttpResponse:
        request = self._client.build_request(
            method,
            pinned,
            headers={**headers, "Host": host_header},
            json=body,
            extensions={"sni_hostname": host} if pinned.scheme == "https" else {},
        )
        if auth:
            request = httpx.BasicAuth(*auth).sync_auth_flow(request).__next__()
        response = self._client.send(request, stream=True)
        try:
            declared = int(response.headers.get("content-length", "0") or 0)
            if declared > self._max_bytes:
                raise PermanentError("La respuesta pasa de 5 MB.", code="response_too_large")
            chunks: list[bytes] = []
            size = 0
            for chunk in response.iter_bytes():
                size += len(chunk)
                if size > self._max_bytes:
                    raise PermanentError("La respuesta pasa de 5 MB.", code="response_too_large")
                if time.monotonic() > deadline:
                    raise TransientError("El servidor tardó demasiado.", code="timeout")
                chunks.append(chunk)
        finally:
            response.close()
        return HttpResponse(
            response.status_code,
            {k.lower(): v for k, v in response.headers.items()},
            b"".join(chunks),
        )
