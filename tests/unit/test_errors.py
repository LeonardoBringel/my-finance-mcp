"""Unified HTTP error envelope."""

import json
import logging
import re

import pytest
from starlette.applications import Starlette
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse
from starlette.routing import Route
from starlette.testclient import TestClient

from my_finance_mcp.api.errors import (
    ApiError,
    error_body,
    register_error_handlers,
)
from my_finance_mcp.observability.logs import JsonFormatter

ERRORS_LOGGER = "my_finance_mcp.api.errors"
MARKER = "marker-secret-text"


@pytest.fixture
def client():
    def boom(request):
        raise RuntimeError(MARKER)

    def only_post(request):
        return JSONResponse({})

    def api_error(request):
        raise ApiError(503, "CUSTOM_CODE", "Mensagem própria.")

    def teapot(request):
        raise HTTPException(status_code=418, detail="internal detail")

    app = Starlette(
        routes=[
            Route("/boom", boom),
            Route("/only-post", only_post, methods=["POST"]),
            Route("/api-error", api_error),
            Route("/teapot", teapot),
        ]
    )
    register_error_handlers(app)
    return TestClient(app, raise_server_exceptions=False)


def _assert_error_body(response, status, code, message):
    assert response.status_code == status
    body = response.json()
    assert set(body) == {"error"}
    assert set(body["error"]) == {"code", "message"}
    assert body == {"error": {"code": code, "message": message}}


def test_unknown_route_returns_not_found(client):
    response = client.get("/nao-existe")

    _assert_error_body(response, 404, "NOT_FOUND", "Recurso não encontrado.")


def test_wrong_method_returns_method_not_allowed_with_allow_header(client):
    response = client.get("/only-post")

    _assert_error_body(
        response, 405, "METHOD_NOT_ALLOWED", "Método não permitido."
    )
    assert response.headers["allow"] == "POST"


def test_other_http_exception_uses_generic_code_without_detail(client):
    response = client.get("/teapot")

    _assert_error_body(response, 418, "HTTP_ERROR", "Erro na requisição.")
    assert "internal detail" not in response.text


def test_api_error_keeps_its_status_code_and_message(client):
    response = client.get("/api-error")

    _assert_error_body(response, 503, "CUSTOM_CODE", "Mensagem própria.")


def test_unhandled_exception_returns_generic_500_and_logs_where_it_failed(
    client, caplog
):
    with caplog.at_level(logging.ERROR):
        response = client.get("/boom")

    _assert_error_body(response, 500, "INTERNAL", "Erro interno.")
    assert MARKER not in response.text
    assert "RuntimeError" not in response.text
    [record] = [r for r in caplog.records if r.name == ERRORS_LOGGER]
    line = JsonFormatter().format(record)
    payload = json.loads(line)
    assert payload["level"] == "ERROR"
    assert payload["message"] == "Unhandled error on GET /boom"
    assert payload["exception"]["type"] == "builtins.RuntimeError"
    last_frame = payload["exception"]["frames"][-1]
    assert re.fullmatch(r"test_errors\.py:\d+ in boom", last_frame)
    assert MARKER not in line


def test_error_body_builds_the_envelope():
    assert error_body("X", "m") == {"error": {"code": "X", "message": "m"}}
