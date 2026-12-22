import pytest
from django.test import Client

from cauce.shared.interface import health


def test_live_answers_without_database(client: Client) -> None:
    response = client.get("/health/live")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "release": ""}


@pytest.mark.django_db
def test_ready_checks_database(client: Client) -> None:
    response = client.get("/health/ready")
    assert response.status_code == 200
    assert response.json()["checks"]["database"].startswith("ok")


@pytest.mark.django_db
def test_ready_reports_503_when_a_check_fails(client: Client, monkeypatch) -> None:
    def broken() -> None:
        raise ConnectionError

    monkeypatch.setattr(health, "CHECKS", (("database", broken),))
    response = client.get("/health/ready")
    assert response.status_code == 503
    assert response.json()["checks"]["database"] == "error"


def test_health_rejects_post(client: Client) -> None:
    assert client.post("/health/live").status_code == 405
