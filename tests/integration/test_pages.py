from pathlib import Path

import pytest
from django.core.management import call_command
from django.test import Client, override_settings


@pytest.mark.django_db
def test_home_page_renders(client: Client) -> None:
    response = client.get("/")
    assert response.status_code == 200
    assert "Cauce" in response.content.decode()


def test_security_headers(client: Client) -> None:
    response = client.get("/health/live")
    assert response["X-Frame-Options"] == "DENY"
    assert response["X-Content-Type-Options"] == "nosniff"
    assert response["Referrer-Policy"] == "same-origin"


def test_api_schema_requires_login(client: Client) -> None:
    response = client.get("/api/v1/schema/")
    assert response.status_code == 403
    assert response["Content-Type"] == "application/problem+json"


@pytest.mark.django_db
@override_settings(DEBUG=True)
def test_home_has_nothing_meant_for_developers(client: Client) -> None:
    html = client.get("/").content.decode()
    assert "Para qué sirve" in html
    assert "Catálogo de componentes" not in html
    assert client.get("/dev/componentes/").status_code == 404


@pytest.mark.django_db
def test_home_example_is_complete_without_javascript(client: Client) -> None:
    html = client.get("/").content.decode()
    assert html.count('class="show-step" data-state="ok"') == 5


def test_api_schema_builds_without_warnings(tmp_path: Path) -> None:
    """El CI corre `check --deploy --fail-level WARNING`; un aviso del esquema lo rompería."""
    call_command("spectacular", "--fail-on-warn", "--validate", "--file", str(tmp_path / "s.yaml"))
    schema = (tmp_path / "s.yaml").read_text(encoding="utf-8")
    assert "tokenDeEspacio" in schema
    assert "/api/v1/members/" in schema
