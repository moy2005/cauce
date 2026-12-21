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
def test_catalog_is_hidden_without_debug(client: Client) -> None:
    assert client.get("/dev/componentes/").status_code == 404


@pytest.mark.django_db
@override_settings(DEBUG=True)
def test_catalog_renders_every_section_with_debug(client: Client) -> None:
    response = client.get("/dev/componentes/")
    html = response.content.decode()
    assert response.status_code == 200
    for title in (
        "Botones",
        "Campos",
        "Estados",
        "Grafo de una ejecución",
        "Tabla con datos extremos",
    ):
        assert title in html
    assert 'aria-current="page"' not in html  # ninguna sección de la navegación existe aún


@pytest.mark.django_db
def test_navigation_lists_future_sections_without_links(client: Client) -> None:
    with override_settings(DEBUG=True):
        html = client.get("/dev/componentes/").content.decode()
    assert "Flujos" in html
    assert "llega en la fase 5" in html


def test_api_schema_builds_without_warnings(tmp_path: Path) -> None:
    """El CI corre `check --deploy --fail-level WARNING`; un aviso del esquema lo rompería."""
    call_command("spectacular", "--fail-on-warn", "--validate", "--file", str(tmp_path / "s.yaml"))
    schema = (tmp_path / "s.yaml").read_text(encoding="utf-8")
    assert "tokenDeEspacio" in schema
    assert "/api/v1/members/" in schema
