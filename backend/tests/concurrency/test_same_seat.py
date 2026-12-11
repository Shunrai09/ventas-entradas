"""SC-001: 1 000 aficionados por el mismo asiento, exactamente 1 éxito (T054)."""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from tests.support import auth
from tests.support.concurrency import run_concurrently
from tests.support.factories import count, create_match, seat, seat_row
from tests.support.waiting_room import admit_fans

pytestmark = pytest.mark.concurrency


def test_1000_fans_same_seat(base_url: str, db: Any) -> None:
    match = create_match(db)
    fans = [f"fan-{i}" for i in range(1000)]
    admit_fans(match.id, fans)
    tokens = [auth.headers(f) for f in fans]

    def call(c: httpx.Client, i: int) -> httpx.Response:
        return c.post(
            f"/v1/matches/{match.id}/reservations", json={"seats": [seat()]}, headers=tokens[i]
        )

    results = run_concurrently(base_url, 1000, call, timeout=120)
    responses = [r for r in results if isinstance(r, httpx.Response)]
    assert len(responses) == 1000, [r for r in results if not isinstance(r, httpx.Response)][:3]
    codes = [r.status_code for r in responses]
    assert codes.count(201) == 1
    assert codes.count(409) == 999
    assert all(
        r.json()["type"] == "/problems/seat-unavailable" for r in responses if r.status_code == 409
    )
    s = seat_row(db, match.id, "Tribuna", "A", 1)
    assert s["status"] == "HELD"
    assert count(db, "reservation_seats", "seat_id = %s", s["id"]) == 1
    assert count(db, "reservations") == 1


def test_crossed_pairs_without_deadlocks(base_url: str, db: Any) -> None:
    match = create_match(db, {"Tribuna": ("250.00", 20, 20)})
    fans = [f"fan-{i}" for i in range(400)]
    admit_fans(match.id, fans)
    tokens = [auth.headers(f) for f in fans]

    def call(c: httpx.Client, i: int) -> httpx.Response:
        pair = i // 2
        row = chr(65 + pair // 10)
        a, b = seat(row=row, number=(pair % 10) * 2 + 1), seat(row=row, number=(pair % 10) * 2 + 2)
        seats = [a, b] if i % 2 == 0 else [b, a]
        return c.post(
            f"/v1/matches/{match.id}/reservations", json={"seats": seats}, headers=tokens[i]
        )

    results = run_concurrently(base_url, 400, call, timeout=120)
    responses = [r for r in results if isinstance(r, httpx.Response)]
    assert len(responses) == 400
    assert all(r.status_code in (201, 409) for r in responses), {r.status_code for r in responses}
    assert sum(1 for r in responses if r.status_code == 201) >= 1
    # Ningún asiento quedó en dos reservas.
    dup = db.execute(
        "SELECT seat_id FROM reservation_seats GROUP BY seat_id HAVING count(*) > 1"
    ).fetchall()
    assert dup == []
