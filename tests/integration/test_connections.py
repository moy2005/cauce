"""El servicio web comparte sus conexiones a PostgreSQL (docs/adr/0012)."""

import json
import os
import subprocess
import sys

from django.db import connection

SCRIPT = """
import asyncio, json
from django.db import connections
from config.asgi import application
from asgiref.testing import ApplicationCommunicator

SCOPE = {
    "type": "http", "http_version": "1.1", "method": "POST", "path": "/h/desconocido",
    "query_string": b"", "headers": [(b"host", b"localhost")], "client": ("127.0.0.1", 1),
}

async def visit():
    page = ApplicationCommunicator(application, dict(SCOPE))
    await page.send_input({"type": "http.request", "body": b""})
    status = (await page.receive_output(30))["status"]
    await page.receive_output(30)
    await page.wait(30)
    return status

async def main():
    return [s for _ in range(4) for s in await asyncio.gather(*(visit() for _ in range(10)))]

statuses = asyncio.run(main())
print(json.dumps([statuses, connections["default"].pool.get_stats()]))
"""


def test_forty_requests_share_a_few_connections(db: None) -> None:
    """En otro proceso, porque el servidor web se configura al arrancar."""
    server, _, _ = os.environ["DATABASE_URL"].rpartition("/")
    url = f"{server}/{connection.settings_dict['NAME']}"  # la base de pruebas, no la de trabajo
    done = subprocess.run(  # noqa: S603 - argumentos fijos
        [sys.executable, "-c", SCRIPT],
        env={**os.environ, "DATABASE_URL": url, "DATABASE_POOL_SIZE": "3"},
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
    )
    statuses, stats = json.loads(done.stdout.splitlines()[-1])
    assert statuses == [404] * 40
    assert stats["connections_num"] <= 3
    assert stats["requests_num"] >= 40
