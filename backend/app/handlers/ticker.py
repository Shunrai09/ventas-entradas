"""Ticker: el mismo código en Lambda y en local (research R8, R25).

- handler(event, context): repite run_tick() cada TICK_INTERVAL_SECONDS hasta que quedan menos
  de 15 s de la invocación.
- main() (python -m app.handlers.ticker): repite sin fin y se detiene con SIGTERM.
"""

from __future__ import annotations

import signal
import threading
import time
from collections.abc import Callable
from typing import Any

from app.config import get_settings
from app.observability import logger, tracer
from app.services.maintenance import run_tick

_stop = threading.Event()


@tracer.capture_lambda_handler
def handler(
    event: dict[str, Any], context: Any, sleep: Callable[[float], None] = time.sleep
) -> dict[str, int]:
    settings = get_settings()
    interval_ms = settings.tick_interval_seconds * 1000
    ticks = 0
    while True:
        started = time.monotonic()
        run_tick()
        ticks += 1
        remaining = context.get_remaining_time_in_millis()
        if remaining - interval_ms < settings.tick_lambda_margin_ms:
            break
        elapsed = time.monotonic() - started
        sleep(max(0.0, settings.tick_interval_seconds - elapsed))
    logger.info("Invocación del ticker terminada", extra={"ticks": ticks})
    return {"ticks": ticks}


def main() -> None:
    settings = get_settings()

    def _handle_sigterm(signum: int, _frame: Any) -> None:
        logger.info("Señal recibida; el ticker se detiene", extra={"signal": signum})
        _stop.set()

    signal.signal(signal.SIGTERM, _handle_sigterm)
    signal.signal(signal.SIGINT, _handle_sigterm)
    logger.info("Ticker iniciado", extra={"interval_seconds": settings.tick_interval_seconds})
    ticks = 0
    while not _stop.is_set():
        started = time.monotonic()
        result = run_tick()
        ticks += 1
        logger.info("Ciclo del ticker", extra={"ticks": ticks, "failures": result.failures})
        _stop.wait(max(0.0, settings.tick_interval_seconds - (time.monotonic() - started)))


if __name__ == "__main__":
    main()
