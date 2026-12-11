"""Posición, Retry-After y proyección del turno (T100)."""

from __future__ import annotations

import pytest

from app.config import Settings
from app.services.waiting_room import position, project_state, retry_after_seconds


@pytest.mark.parametrize(
    ("queue_number", "watermark", "expected"),
    [(10, 0, 10), (10, 7, 3), (10, 10, 1), (10, 25, 1), (1, 0, 1)],
)
def test_position(queue_number: int, watermark: int, expected: int) -> None:
    assert position(queue_number, watermark) == expected


def test_position_never_increases_as_watermark_advances() -> None:
    positions = [position(5000, w) for w in range(0, 6000, 250)]
    assert positions == sorted(positions, reverse=True)


def test_retry_after_cuts() -> None:
    s = Settings()
    assert retry_after_seconds(1, s) == 3
    assert retry_after_seconds(1000, s) == 3
    assert retry_after_seconds(1001, s) == 15
    assert retry_after_seconds(10000, s) == 15
    assert retry_after_seconds(10001, s) == 60


@pytest.mark.parametrize(
    ("state", "pending", "expected"),
    [
        ("WAITING", None, ("WAITING", None)),
        ("ADMITTED", None, ("ADMITTED", None)),
        ("ADMITTED", "ACCESS_EXPIRED", ("ENDED", "ACCESS_EXPIRED")),
        ("ADMITTED", "PURCHASED", ("ENDED", "PURCHASED")),
        ("ADMITTED", "RESERVATION_EXPIRED", ("ENDED", "RESERVATION_EXPIRED")),
        ("ENDED", None, ("ENDED", None)),
    ],
)
def test_projection(state: str, pending: str | None, expected: tuple[str, str | None]) -> None:
    assert project_state(state, pending) == expected
