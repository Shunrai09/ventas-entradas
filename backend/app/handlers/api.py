"""Lambda de la API: Mangum sobre la misma app de FastAPI, sin lógica propia."""

from __future__ import annotations

from typing import Any

from mangum import Mangum

from app.main import app
from app.observability import logger, tracer

_mangum = Mangum(app, lifespan="off")


@logger.inject_lambda_context(clear_state=True)
@tracer.capture_lambda_handler
def handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    return _mangum(event, context)
