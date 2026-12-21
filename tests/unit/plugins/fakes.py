"""Dobles de los puertos de `StepContext` para probar plugins sin red ni base de datos."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from cauce.plugins.api import Email, HttpResponse, StepContext

WORKSPACE = UUID("01890000-0000-7000-8000-000000000001")


@dataclass
class FakeHttp:
    status: int = 200
    body: bytes = b'{"ok": true}'
    headers: dict[str, str] = field(default_factory=lambda: {"content-type": "application/json"})
    calls: list[dict[str, Any]] = field(default_factory=list)

    def request(self, method: str, url: str, **kwargs: Any) -> HttpResponse:
        self.calls.append({"method": method, "url": url, **kwargs})
        return HttpResponse(self.status, dict(self.headers), self.body)


@dataclass
class FakeTables:
    rows: dict[str, list[dict[str, Any]]] = field(default_factory=dict)

    def insert(self, table: str, values: Mapping[str, Any]) -> dict[str, Any]:
        row = {"id": f"fila-{len(self.rows.get(table, []))}", "values": dict(values)}
        self.rows.setdefault(table, []).append(row)
        return row

    def query(self, table: str, where: Mapping[str, Any], limit: int) -> list[dict[str, Any]]:
        found = [
            r
            for r in self.rows.get(table, [])
            if all(r["values"].get(k) == v for k, v in where.items())
        ]
        return found[:limit]


@dataclass
class FakeSmtp:
    sent: list[tuple[Mapping[str, str], Email]] = field(default_factory=list)

    def send(self, credential: Mapping[str, str], message: Email) -> None:
        self.sent.append((credential, message))


def make_ctx(
    *,
    http: FakeHttp | None = None,
    credential: Mapping[str, str] | None = None,
    provider: str | None = None,
    tables: FakeTables | None = None,
    smtp: FakeSmtp | None = None,
    slept: list[float] | None = None,
) -> StepContext:
    return StepContext(
        workspace_id=WORKSPACE,
        node_key="paso",
        idempotency_key="ejecucion-1:paso:1",
        http=http or FakeHttp(),
        tables=tables or FakeTables(),
        smtp=smtp or FakeSmtp(),
        credential=credential,
        credential_provider=provider,
        sleep=(slept.append if slept is not None else lambda _s: None),
    )
