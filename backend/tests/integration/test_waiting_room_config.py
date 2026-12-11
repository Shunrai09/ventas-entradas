"""Configuración de la sala sin redesplegar (T105)."""

from __future__ import annotations

import uuid
from typing import Any

import httpx
import pytest

from app.config import get_settings
from app.services import waiting_room
from tests.support import auth
from tests.support.factories import count, create_match, one


def _join_many(client: httpx.Client, match_id: Any, n: int) -> None:
    for i in range(n):
        client.post(f"/v1/matches/{match_id}/turns", headers=auth.headers(f"fan-{i}"))


def test_capacity_change_applies_next_cycle(client: httpx.Client, db: Any) -> None:
    match = create_match(db, room_capacity=2)
    _join_many(client, match.id, 8)
    waiting_room.run_admission_cycle(match.id)
    assert count(db, "turns", "state = 'ADMITTED'") == 2
    db.execute("UPDATE waiting_rooms SET capacity = 5 WHERE match_id = %s", (match.id,))
    waiting_room.run_admission_cycle(match.id)
    assert count(db, "turns", "state = 'ADMITTED'") == 5


def test_access_ttl_change(client: httpx.Client, db: Any) -> None:
    match = create_match(db, room_capacity=5)
    db.execute("UPDATE waiting_rooms SET access_ttl_seconds = 30 WHERE match_id = %s", (match.id,))
    _join_many(client, match.id, 1)
    waiting_room.run_admission_cycle(match.id)
    row = one(db, "SELECT extract(epoch FROM access_expires_at - admitted_at) AS ttl FROM turns")
    assert float(row["ttl"]) == 30.0


def test_new_room_takes_defaults(db: Any) -> None:
    match = create_match(db)
    waiting_room.create_room(match.id)
    row = one(
        db, "SELECT capacity, access_ttl_seconds FROM waiting_rooms WHERE match_id = %s", match.id
    )
    settings = get_settings()
    assert row["capacity"] == settings.waiting_room_default_capacity == 1000
    assert row["access_ttl_seconds"] == settings.waiting_room_access_ttl_seconds == 120


def test_poll_cuts_change_retry_after(
    client: httpx.Client, db: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    match = create_match(db, room_capacity=1)
    monkeypatch.setenv("POLL_NEAR_POSITION", "1")
    monkeypatch.setenv("POLL_NEAR_SECONDS", "2")
    monkeypatch.setenv("POLL_MID_SECONDS", "7")
    get_settings.cache_clear()
    try:
        client.post(f"/v1/matches/{match.id}/turns", headers=auth.headers("fan-a"))
        client.post(f"/v1/matches/{match.id}/turns", headers=auth.headers("fan-b"))
        third = client.post(f"/v1/matches/{match.id}/turns", headers=auth.headers("fan-c"))
        assert third.headers["Retry-After"] == "7"  # posición 3 > corte 1
        assert uuid.UUID(third.json()["turn_id"])
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()
