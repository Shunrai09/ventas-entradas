"""FR-025: dos pasos de vencimiento a la vez, mientras otros aparten (T095)."""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from app.services import reservations
from tests.support import auth
from tests.support.concurrency import run_functions
from tests.support.factories import count, create_match, seat
from tests.support.waiting_room import admit_fans

pytestmark = pytest.mark.concurrency


def test_parallel_expiry_with_new_holds(base_url: str, db: Any) -> None:
    match = create_match(db, {"Tribuna": ("250.00", 20, 10)})
    owners = [f"old-{i}" for i in range(200)]
    newcomers = [f"new-{i}" for i in range(50)]
    admit_fans(match.id, owners + newcomers)
    seats = [seat(row=chr(65 + i // 10), number=i % 10 + 1) for i in range(200)]
    with httpx.Client(base_url=base_url, timeout=30) as c:
        for owner, s in zip(owners, seats, strict=True):
            r = c.post(
                f"/v1/matches/{match.id}/reservations",
                json={"seats": [s]},
                headers=auth.headers(owner),
            )
            assert r.status_code == 201, r.text
    db.execute(
        "UPDATE reservations SET created_at = now() - interval '301 seconds',"
        " expires_at = now() - interval '1 second'"
    )
    db.execute(
        "UPDATE seats SET hold_expires_at = now() - interval '1 second' WHERE status = 'HELD'"
    )

    def newcomer(i: int) -> Any:
        def call() -> int:
            with httpx.Client(base_url=base_url, timeout=30) as c:
                return c.post(
                    f"/v1/matches/{match.id}/reservations",
                    json={"seats": [seats[i]]},
                    headers=auth.headers(newcomers[i]),
                ).status_code

        return call

    results = run_functions(
        [reservations.expire_due, reservations.expire_due] + [newcomer(i) for i in range(50)]
    )
    assert not [r for r in results if isinstance(r, BaseException)], results
    assert all(code in (201, 409) for code in results[2:])
    reservations.expire_due()
    assert count(db, "reservations", "user_id LIKE 'old-%%' AND status = 'EXPIRED'") == 200
    dup = db.execute(
        "SELECT seat_id FROM reservation_seats rs JOIN reservations r ON r.id = rs.reservation_id"
        " WHERE r.status = 'ACTIVE' GROUP BY seat_id HAVING count(*) > 1"
    ).fetchall()
    assert dup == []
    expected_held = sum(1 for code in results[2:] if code == 201)
    assert count(db, "seats", "status = 'HELD'") == expected_held
