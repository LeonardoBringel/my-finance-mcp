"""App factory, started by uvicorn with --factory."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from functools import partial

from cryptography.fernet import Fernet
from fastapi import FastAPI
from opentelemetry import trace

from my_finance_mcp.api.errors import register_error_handlers
from my_finance_mcp.api.middleware import RequestContextMiddleware
from my_finance_mcp.api.routes import health
from my_finance_mcp.auth.verifier import (
    PersonalTokenVerifier,
    build_auth_settings,
)
from my_finance_mcp.config import Settings, load_settings_or_exit
from my_finance_mcp.data.db import (
    CachedRevisionReader,
    create_db_engine,
    read_schema_revisions,
)
from my_finance_mcp.data.repositories.users_repository import (
    get_token_version,
)
from my_finance_mcp.data.user_data import DbUserData
from my_finance_mcp.domain.clock import SystemClock
from my_finance_mcp.observability.logs import configure_logging
from my_finance_mcp.observability.tracing import build_tracer_provider
from my_finance_mcp.server.app import build_mcp_server, create_mcp_app
from my_finance_mcp.server.mount import McpMount
from my_finance_mcp.server.rate_limit import SlidingWindowLimiter
from my_finance_mcp.server.runtime import (
    ToolRuntime,
    require_supported_schema,
)

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    # The SDK app's own lifespan does not run when mounted, so its session
    # manager is started here and stopped before the engine is disposed.
    try:
        try:
            async with app.state.mcp.session_manager.run():
                yield
        finally:
            try:
                # After the last call, so its spans are exported too.
                if app.state.tracer_provider is not None:
                    app.state.tracer_provider.shutdown()
            finally:
                app.state.engine.dispose()
    except BaseException:
        # uvicorn only gets this failure as text, which the log formatter
        # cuts, so its type and frames are logged here. Starlette reports
        # SystemExit and cancellations the same way.
        logger.exception("Application startup or shutdown failed")
        raise


def create_app(settings: Settings | None = None) -> FastAPI:
    # Once before loading settings, so configuration errors are JSON too, and
    # again when the configured level is known.
    configure_logging("INFO")
    if settings is None:
        # Exits with code 1 on invalid configuration, before uvicorn binds.
        settings = load_settings_or_exit()
    configure_logging(settings.LOG_LEVEL)
    tracer_provider = build_tracer_provider(settings)
    if tracer_provider is not None:
        trace.set_tracer_provider(tracer_provider)

    # Creating the engine does not connect; the database is first touched by
    # /ready.
    engine = create_db_engine(settings)
    # The key was validated with the settings.
    fernet = Fernet(settings.FERNET_KEY.get_secret_value())
    # Shared by /ready and the tool calls, so both see the same cached read.
    revision_reader = CachedRevisionReader(
        partial(read_schema_revisions, engine)
    )
    runtime = ToolRuntime(
        SystemClock(),
        schema_check=partial(require_supported_schema, revision_reader),
        user_data=partial(DbUserData, engine, fernet),
        rate_limit=SlidingWindowLimiter(settings.RATE_LIMIT_PER_MINUTE),
    )

    # Each request reads users.token_version again, so a revocation takes
    # effect on the next call.
    verifier = PersonalTokenVerifier(
        settings, partial(get_token_version, engine)
    )
    # Built after the root logger has a handler, so the SDK's own
    # logging.basicConfig call leaves the level and handlers untouched.
    mcp = build_mcp_server(
        runtime,
        token_verifier=verifier,
        auth=build_auth_settings(settings),
    )
    # Must run before anything reads mcp.session_manager.
    mcp_app = create_mcp_app(mcp, settings)

    app = FastAPI(
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        # FastAPI would trace every HTTP request, health checks included, and
        # could add exporters of its own that skip the attribute allowlist.
        telemetry={
            "tracing": False,
            "metrics": False,
            "logs": False,
            "auto_configure": False,
        },
    )
    app.state.settings = settings
    app.state.tracer_provider = tracer_provider
    app.state.engine = engine
    app.state.mcp = mcp
    app.state.runtime = runtime
    app.state.revision_reader = revision_reader
    app.add_middleware(RequestContextMiddleware)
    register_error_handlers(app)
    app.include_router(health.router)
    # After the health routes: the router takes the first full match, and the
    # mount declines every path the SDK app does not declare.
    app.router.routes.append(McpMount(mcp_app))
    return app
