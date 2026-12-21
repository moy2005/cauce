from rest_framework import exceptions
from rest_framework.test import APIRequestFactory

from cauce.shared.domain.errors import NotFoundError
from cauce.shared.interface.problems import CONTENT_TYPE, problem_exception_handler

factory = APIRequestFactory()


def _context() -> dict[str, object]:
    request = factory.get("/api/v1/algo")
    request.request_id = "req-12345678"  # type: ignore[attr-defined]
    return {"request": request}


def test_domain_error_becomes_problem_details() -> None:
    response = problem_exception_handler(NotFoundError(), _context())
    assert response.status_code == 404
    assert response.content_type == CONTENT_TYPE
    assert response.data["code"] == "not_found"
    assert response.data["type"] == "urn:cauce:error:not_found"
    assert response.data["request_id"] == "req-12345678"


def test_validation_error_keeps_field_details() -> None:
    error = exceptions.ValidationError({"name": ["Requerido."]})
    response = problem_exception_handler(error, _context())
    assert response.status_code == 400
    assert response.data["code"] == "validation_error"
    assert response.data["detail"] == {"name": ["Requerido."]}


def test_unexpected_error_hides_internals() -> None:
    response = problem_exception_handler(RuntimeError("detalle interno"), _context())
    assert response.status_code == 500
    assert "detalle interno" not in str(response.data)
