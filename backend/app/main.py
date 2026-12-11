"""Aplicación FastAPI: middleware de correlation_id, Problem Details y routers.

El mismo objeto `app` corre con uvicorn en local y con Mangum en Lambda (handlers/api.py).
"""

from __future__ import annotations

import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.utils import get_openapi
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.config import get_settings
from app.db import UNAVAILABLE_ERRORS, close_pool
from app.observability import (
    get_correlation_id,
    logger,
    new_correlation_id,
    set_correlation_id,
)
from app.problems import PROBLEM_CONTENT_TYPE, ProblemError
from app.repositories.errors import RepositoryError
from app.routers import health, purchases, reservations, turns

CORRELATION_HEADER = "X-Correlation-ID"
_MAX_CORRELATION_LENGTH = 128


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    yield
    close_pool()


def _problem(request: Request, error: ProblemError) -> JSONResponse:
    headers = dict(error.headers)
    cid = get_correlation_id()
    if cid:
        headers[CORRELATION_HEADER] = cid
    return JSONResponse(
        status_code=error.status,
        content=error.body(instance=request.url.path, correlation_id=cid),
        headers=headers,
        media_type=PROBLEM_CONTENT_TYPE,
    )


def _unavailable(request: Request) -> JSONResponse:
    return _problem(
        request,
        ProblemError(
            "service-unavailable",
            detail="La base de datos no está disponible o está saturada. Reintente más tarde.",
            headers={"Retry-After": "2"},
        ),
    )


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="Ventas-Entradas API",
        version="1.0.0",
        summary="Venta de entradas para un partido del Mundial con sala de espera virtual.",
        lifespan=lifespan,
    )

    @app.middleware("http")
    async def correlation_middleware(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        incoming = request.headers.get(CORRELATION_HEADER, "")
        valid = 0 < len(incoming) <= _MAX_CORRELATION_LENGTH and incoming.isprintable()
        cid = incoming if valid else new_correlation_id()
        set_correlation_id(cid)
        started = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception:
            # Cualquier error no previsto: 500 genérico, sin traza, registrado con el
            # correlation_id (Principio V).
            logger.exception("Error no controlado", extra={"path": request.url.path})
            response = _problem(request, ProblemError("internal-error"))
        response.headers[CORRELATION_HEADER] = cid
        logger.info(
            "Petición HTTP",
            extra={
                "method": request.method,
                "path": request.url.path,
                "status": response.status_code,
                "latency_ms": round((time.perf_counter() - started) * 1000, 1),
            },
        )
        return response

    @app.exception_handler(ProblemError)
    async def problem_handler(request: Request, exc: ProblemError) -> JSONResponse:
        return _problem(request, exc)

    @app.exception_handler(RequestValidationError)
    async def validation_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
        # Sin repetir la entrada: solo la ubicación y el mensaje de cada error.
        errors: list[dict[str, Any]] = [
            {"loc": list(err.get("loc", [])), "msg": str(err.get("msg", ""))}
            for err in exc.errors()
        ]
        return _problem(
            request,
            ProblemError(
                "validation-error",
                detail="La petición no cumple el contrato.",
                extensions={"errors": errors},
            ),
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        if exc.status_code == 405:
            return _problem(request, ProblemError("method-not-allowed"))
        if exc.status_code == 404:
            return _problem(request, ProblemError("not-found", detail="La ruta no existe."))
        return _problem(request, ProblemError("internal-error"))

    for error_type in UNAVAILABLE_ERRORS:

        @app.exception_handler(error_type)
        async def unavailable_handler(request: Request, exc: Exception) -> JSONResponse:
            logger.warning("Base de datos no disponible", extra={"error": type(exc).__name__})
            return _unavailable(request)

    @app.exception_handler(RepositoryError)
    async def repository_handler(request: Request, exc: RepositoryError) -> JSONResponse:
        # Un bloqueo que no se liberó a tiempo fuera de los casos que cada service ya traduce.
        logger.warning("Conflicto de bloqueo no previsto", extra={"error": type(exc).__name__})
        return _unavailable(request)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["GET", "POST"],
        allow_headers=["Authorization", "Content-Type", "Idempotency-Key", CORRELATION_HEADER],
        expose_headers=["Location", "Retry-After", CORRELATION_HEADER, "Idempotent-Replayed"],
        max_age=600,
    )

    app.include_router(health.router)
    app.include_router(turns.router)
    app.include_router(reservations.router)
    app.include_router(purchases.router)

    def custom_openapi() -> dict[str, Any]:
        if app.openapi_schema is None:
            app.openapi_schema = _problem_openapi(
                get_openapi(
                    title=app.title,
                    version=app.version,
                    summary=app.summary,
                    routes=app.routes,
                )
            )
        return app.openapi_schema

    app.openapi = custom_openapi  # type: ignore[method-assign]
    return app


def _problem_openapi(document: dict[str, Any]) -> dict[str, Any]:
    """Documenta los 422 automáticos de FastAPI como Problem Details (Principio IV)."""
    problem = {"$ref": "#/components/schemas/ProblemDetails"}
    for item in document.get("paths", {}).values():
        for operation in item.values():
            response = operation.get("responses", {}).get("422")
            if response is not None:
                response["description"] = "Entrada inválida (validation-error)"
                response["content"] = {PROBLEM_CONTENT_TYPE: {"schema": problem}}
    schemas = document.get("components", {}).get("schemas", {})
    schemas.pop("HTTPValidationError", None)
    schemas.pop("ValidationError", None)
    return document


app = create_app()
