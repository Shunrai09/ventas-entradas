"""Logs, métricas y trazas con Powertools (Principio VI, research R18).

- El correlation_id vive en una contextvar: el middleware HTTP, el ticker y el consumidor lo fijan,
  y un filtro lo agrega a cada línea de log.
- Otro filtro reemplaza por [REDACTED] cualquier campo sensible (payment_token, authorization,
  tokens) que llegue a un log por error.
- Las métricas se emiten en formato EMF con single_metric, que escribe una línea en stdout: sin
  llamadas de red y el mismo mecanismo en local y en Lambda.
"""

from __future__ import annotations

import logging
import os
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

from aws_lambda_powertools import Logger, Tracer
from aws_lambda_powertools.metrics import MetricUnit, single_metric

SERVICE_NAME = os.environ.get("POWERTOOLS_SERVICE_NAME", "ventas-entradas")
METRICS_NAMESPACE = os.environ.get("POWERTOOLS_METRICS_NAMESPACE", "VentasEntradas")

_correlation_id: ContextVar[str | None] = ContextVar("correlation_id", default=None)

_SENSITIVE_KEYS = frozenset(
    {"payment_token", "authorization", "token", "access_token", "id_token", "jwt", "password"}
)


class _ContextFilter(logging.Filter):
    """Agrega el correlation_id y oculta los campos sensibles de cada registro."""

    def filter(self, record: logging.LogRecord) -> bool:
        cid = _correlation_id.get()
        if cid and not hasattr(record, "correlation_id"):
            record.correlation_id = cid
        for key in list(vars(record)):
            if key.lower() in _SENSITIVE_KEYS:
                setattr(record, key, "[REDACTED]")
        return True


logger = Logger(service=SERVICE_NAME)
logging.getLogger(SERVICE_NAME).addFilter(_ContextFilter())

tracer = Tracer(
    service=SERVICE_NAME,
    disabled=os.environ.get("POWERTOOLS_TRACE_DISABLED", "").lower() == "true",
)


def new_correlation_id() -> str:
    return str(uuid.uuid4())


def get_correlation_id() -> str | None:
    return _correlation_id.get()


def set_correlation_id(value: str | None) -> None:
    _correlation_id.set(value)


@contextmanager
def correlation_scope(value: str | None) -> Iterator[str]:
    """Fija un correlation_id durante un bloque (ticker, consumidor) y lo restaura al salir."""
    cid = value or new_correlation_id()
    token = _correlation_id.set(cid)
    try:
        yield cid
    finally:
        _correlation_id.reset(token)


def _metrics_enabled() -> bool:
    return os.environ.get("METRICS_ENABLED", "true").lower() != "false"


def emit_metric(
    name: str,
    value: float = 1,
    unit: MetricUnit = MetricUnit.Count,
    dimensions: dict[str, str] | None = None,
) -> None:
    """Emite una métrica EMF de inmediato. Nunca rompe el flujo de negocio si falla."""
    if not _metrics_enabled():
        return
    try:
        with single_metric(
            name=name, unit=unit, value=value, namespace=METRICS_NAMESPACE
        ) as metric:
            metric.add_dimension(name="service", value=SERVICE_NAME)
            for key, dim_value in (dimensions or {}).items():
                metric.add_dimension(name=key, value=dim_value)
    except Exception:  # noqa: BLE001 - una métrica nunca debe tumbar una petición
        logger.warning("No se pudo emitir la métrica", extra={"metric": name})


def log_extra(**fields: Any) -> dict[str, Any]:
    """Arma el extra de un log con identificadores opacos (nunca datos personales)."""
    return {k: (str(v) if v is not None else None) for k, v in fields.items()}
