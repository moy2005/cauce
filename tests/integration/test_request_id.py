from django.test import Client


def test_generates_request_id(client: Client) -> None:
    response = client.get("/health/live")
    assert len(response["X-Request-ID"]) == 36


def test_keeps_valid_incoming_request_id(client: Client) -> None:
    response = client.get("/health/live", headers={"X-Request-ID": "abc-12345678"})
    assert response["X-Request-ID"] == "abc-12345678"


def test_replaces_invalid_incoming_request_id(client: Client) -> None:
    response = client.get("/health/live", headers={"X-Request-ID": "<script>"})
    assert response["X-Request-ID"] != "<script>"
