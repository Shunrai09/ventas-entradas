"""SC-013: la capacidad nunca se supera (T103)."""

from __future__ import annotations

import threading
import time
from typing import Any

import httpx
import pytest

from app.db import transaction
from app.repositories import turns as turns_repo
from app.services import waiting_room
from tests.support import auth
from tests.support.concurrency import run_concurrently, run_functions
from tests.support.factories import count, create_match

pytestmark = pytest.mark.concurrency


def _join_call(match_id: Any) -> Any:
    def call(c: httpx.Client, i: int) -> httpx.Response:
        return c.post(f"/v1/matches/{match_id}/turns", headers=auth.headers(f"fan-{i}"))

    return call


def test_200_joins_capacity_50(base_url: str, db: Any) -> None:
    match = create_match(db, room_capacity=50)
    results = run_concurrently(base_url, 200, _join_call(match.id))
    assert all(isinstance(r, httpx.Response) and r.status_code == 201 for r in results)
    waiting_room.run_admission_cycle(match.id)
    assert count(db, "turns", "state = 'ADMITTED' AND access_expires_at > now()") == 50
    assert count(db, "turns", "state = 'WAITING'") == 150


def test_parallel_cycles_never_exceed_capacity(base_url: str, db: Any) -> None:
    capacity = 50
    match = create_match(db, room_capacity=capacity)
    run_concurrently(base_url, 300, _join_call(match.id))
    stop = threading.Event()
    samples: list[int] = []

    def sampler() -> None:
        while not stop.is_set():
            with transaction("worker") as conn:
                samples.append(turns_repo.count_live_access(conn, match.id))
            time.sleep(0.05)

    def ender() -> None:
        # Otros hilos terminan turnos: vencen accesos admitidos.
        for _ in range(10):
            with transaction("worker") as conn:
                conn.execute(
                    "UPDATE turns SET admitted_at = now() - interval '200 seconds',"
                    " access_expires_at = now() - interval '1 second'"
                    " WHERE id IN (SELECT id FROM turns WHERE match_id = %s AND state = 'ADMITTED'"
                    " ORDER BY queue_number LIMIT 7)",
                    (match.id,),
                )
            time.sleep(0.03)

    def cycles() -> None:
        for _ in range(10):
            waiting_room.run_admission_cycle(match.id)

    t = threading.Thread(target=sampler, daemon=True)
    t.start()
    results = run_functions([cycles, cycles, cycles, cycles, ender, ender])
    stop.set()
    t.join(5)
    assert not [r for r in results if isinstance(r, BaseException)], results
    assert samples and max(samples) <= capacity
    with transaction("worker") as conn:
        assert turns_repo.count_admitted(conn, match.id) <= capacity


def test_same_fan_20_parallel_joins(base_url: str, db: Any) -> None:
    match = create_match(db, room_capacity=5)

    def call(c: httpx.Client, _i: int) -> httpx.Response:
        return c.post(f"/v1/matches/{match.id}/turns", headers=auth.headers("fan-1"))

    results = [r for r in run_concurrently(base_url, 20, call) if isinstance(r, httpx.Response)]
    assert len(results) == 20
    assert {r.status_code for r in results} <= {200, 201}
    assert len({r.json()["turn_id"] for r in results}) == 1
    assert count(db, "turns") == 1
