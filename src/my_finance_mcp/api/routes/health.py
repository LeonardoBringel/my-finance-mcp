"""Liveness (/health) and readiness (/ready), without Authorization."""

import logging
from collections.abc import Callable

from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from my_finance_mcp.api.errors import ApiError
from my_finance_mcp.data.db import (
    DatabaseUnavailableError,
    SchemaUnreadableError,
    is_supported_schema,
)

logger = logging.getLogger(__name__)


def _unsupported_schema() -> ApiError:
    return ApiError(
        503, "UNSUPPORTED_SCHEMA", "Versão do schema do banco não suportada."
    )


def get_revision_reader(request: Request) -> Callable[[], list[str]]:
    return request.app.state.revision_reader


def health(request: Request) -> JSONResponse:
    return JSONResponse({"status": "ok"})


# Plain def: Starlette runs it in the threadpool, so a slow database read does
# not block the event loop.
def ready(request: Request) -> JSONResponse:
    try:
        revisions = get_revision_reader(request)()
    except DatabaseUnavailableError:
        raise ApiError(503, "DB_UNAVAILABLE", "Banco de dados indisponível.")
    except SchemaUnreadableError:
        # The database reason was already logged where it was read.
        raise _unsupported_schema()

    if not is_supported_schema(revisions):
        logger.warning("Revisões de schema não suportadas: %r", revisions)
        raise _unsupported_schema()

    return JSONResponse(
        {"status": "ready", "schema_revisions": sorted(set(revisions))}
    )


routes = [Route("/health", health), Route("/ready", ready)]
