"""Avisos al buzón de Cloudflare. La dirección la configura quien administra el servicio, no
una persona usuaria: no necesita el filtro SSRF de los plugins."""

from datetime import datetime

import httpx

from cauce.triggers.domain.edge import Snapshot, sign

TIMEOUT_S = 5.0


class HttpEdgeClient:
    def __init__(self, url: str, secret: str, transport: httpx.BaseTransport | None = None) -> None:
        self._url = url.rstrip("/") + "/state"
        self._secret = secret
        self._transport = transport

    def push(self, snapshot: Snapshot, at: datetime) -> None:
        body, timestamp = snapshot.encode(at), int(at.timestamp())
        headers = {
            "content-type": "application/json",
            "x-cauce-edge-timestamp": str(timestamp),
            "x-cauce-edge-signature": sign(self._secret, "state", timestamp, body=body),
        }
        with httpx.Client(timeout=TIMEOUT_S, transport=self._transport) as client:
            client.put(self._url, content=body, headers=headers).raise_for_status()
