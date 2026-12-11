"""Ticker: pasos aislados, limpieza de claves y margen de Lambda (T046)."""

from __future__ import annotations

from typing import Any

from app.handlers import ticker
from app.services import maintenance


def test_failing_step_does_not_stop_others() -> None:
    ran: list[str] = []

    def bad() -> None:
        raise RuntimeError("falla")

    def good() -> str:
        ran.append("good")
        return "ok"

    result = maintenance.run_tick([("bad", bad), ("good", good)])
    assert result.failures == ["bad"]
    assert result.results["good"] == "ok"
    assert ran == ["good"]


def test_cleanup_deletes_only_expired_keys(db) -> None:  # type: ignore[no-untyped-def]
    db.execute(
        """
        INSERT INTO idempotency_keys
            (user_id, key, operation, request_fingerprint, response_status, response_body,
             expires_at)
        VALUES ('u', 'vencida-1', 'op', 'f', 201, '{}', now() - interval '1 second'),
               ('u', 'vigente-1', 'op', 'f', 201, '{}', now() + interval '1 hour')
        """
    )
    maintenance._last_cleanup = None
    maintenance.run_tick([("idempotency_cleanup", maintenance._cleanup_idempotency)])
    keys = [r["key"] for r in db.execute("SELECT key FROM idempotency_keys").fetchall()]
    assert keys == ["vigente-1"]


def test_default_tick_runs_all_steps(db) -> None:  # type: ignore[no-untyped-def]
    result = maintenance.run_tick()
    assert result.failures == []
    assert [name for name, _ in maintenance.DEFAULT_STEPS] == [
        "admission",
        "expire_reservations",
        "expire_purchases",
        "outbox_relay",
        "idempotency_cleanup",
    ]


class FakeContext:
    def __init__(self, remaining_ms: int, per_tick_ms: int) -> None:
        self.remaining = remaining_ms
        self.per_tick = per_tick_ms

    def get_remaining_time_in_millis(self) -> int:
        self.remaining -= self.per_tick
        return self.remaining


def test_lambda_handler_stops_before_margin(monkeypatch: Any) -> None:
    calls: list[int] = []
    monkeypatch.setattr(ticker, "run_tick", lambda: calls.append(1))
    ctx = FakeContext(remaining_ms=60_000, per_tick_ms=1_000)
    result = ticker.handler({}, ctx, sleep=lambda _: None)
    assert result["ticks"] == len(calls)
    # Se detiene cuando quedan menos de 15 s más un intervalo.
    assert ctx.remaining >= 15_000 - 1_000
    assert 40 <= len(calls) <= 46
