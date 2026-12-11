"""Ciclo del ticker (research R8): una lista ordenada y explícita de pasos.

Cada paso corre en sus propias transacciones. Si uno falla, se registra y siguen los demás. Todos
son idempotentes y seguros en paralelo, así que dos tickers solapados no rompen nada.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from app.config import get_settings
from app.db import transaction
from app.observability import correlation_scope, logger
from app.services import idempotency, outbox, purchases, reservations, waiting_room

Step = tuple[str, Callable[[], Any]]

_last_cleanup: float | None = None


def _admission() -> Any:
    results = waiting_room.run_all_admission_cycles()
    return [r.admitted for r in results]


def _expire_reservations() -> Any:
    return reservations.expire_due()


def _expire_purchases() -> Any:
    return purchases.expire_pending()


def _relay_outbox() -> Any:
    return outbox.relay_once()


def _cleanup_idempotency() -> Any:
    global _last_cleanup
    now = time.monotonic()
    every = get_settings().idempotency_cleanup_every_seconds
    if _last_cleanup is not None and now - _last_cleanup < every:
        return None
    with transaction("worker") as conn:
        deleted = idempotency.purge_expired(conn)
    _last_cleanup = now
    return deleted


# El orden importa: admitir, persistir vencimientos (reservas antes que compras), publicar eventos
# y limpiar.
DEFAULT_STEPS: list[Step] = [
    ("admission", _admission),
    ("expire_reservations", _expire_reservations),
    ("expire_purchases", _expire_purchases),
    ("outbox_relay", _relay_outbox),
    ("idempotency_cleanup", _cleanup_idempotency),
]


@dataclass
class TickResult:
    results: dict[str, Any] = field(default_factory=dict)
    failures: list[str] = field(default_factory=list)


def run_tick(steps: list[Step] | None = None) -> TickResult:
    result = TickResult()
    with correlation_scope(None):
        for name, step in steps or DEFAULT_STEPS:
            try:
                result.results[name] = step()
            except Exception:
                logger.exception("Falló un paso del ticker", extra={"step": name})
                result.failures.append(name)
        waiting_room.report_admission_age()
    return result
