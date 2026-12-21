import pytest
from django.test import Client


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
