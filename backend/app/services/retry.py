"""Reintentos con esperas de 1, 2 y 4 s y un máximo de 3 reintentos (Principio III).

Solo se reintentan los errores transitorios: timeout, conexión, 5xx y throttling. Un rechazo de
negocio (por ejemplo, la pasarela rechaza el cobro) no es una excepción y no se reintenta.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Sequence
from typing import TypeVar

from botocore.exceptions import (
    ClientError,
    EndpointConnectionError,
    ReadTimeoutError,
)
from botocore.exceptions import ConnectionError as BotoConnectionError

from app.observability import logger

T = TypeVar("T")

BACKOFF_SECONDS: tuple[float, ...] = (1.0, 2.0, 4.0)
MAX_RETRIES = len(BACKOFF_SECONDS)

_THROTTLING_CODES = frozenset(
    {"Throttling", "ThrottlingException", "RequestThrottled", "SlowDown", "ServiceUnavailable"}
)


class TransientError(Exception):
    """Falla transitoria de una dependencia (timeout, conexión, 5xx o throttling)."""


def is_transient(exc: BaseException) -> bool:
    if isinstance(exc, TransientError | TimeoutError | ConnectionError):
        return True
    if isinstance(exc, EndpointConnectionError | BotoConnectionError | ReadTimeoutError):
        return True
    if isinstance(exc, ClientError):
        status = exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode", 0)
        code = exc.response.get("Error", {}).get("Code", "")
        return status >= 500 or code in _THROTTLING_CODES
    return False


def _default_sleep(seconds: float) -> None:
    time.sleep(seconds)


def run_with_retries(
    operation: Callable[[], T],
    *,
    dependency: str,
    sleep: Callable[[float], None] | None = None,
    backoff: Sequence[float] = BACKOFF_SECONDS,
    on_retry: Callable[[int, BaseException], None] | None = None,
) -> T:
    """Ejecuta `operation`; ante un error transitorio espera 1, 2 y 4 s y reintenta.

    Si se agotan los reintentos, relanza el último error.
    """
    attempt = 0
    while True:
        try:
            return operation()
        except Exception as exc:
            if not is_transient(exc) or attempt >= len(backoff):
                raise
            wait = backoff[attempt]
            attempt += 1
            logger.warning(
                "Reintento por falla transitoria",
                extra={
                    "dependency": dependency,
                    "attempt": attempt,
                    "wait_seconds": wait,
                    "error": type(exc).__name__,
                },
            )
            if on_retry is not None:
                on_retry(attempt, exc)
            (sleep or _default_sleep)(wait)
