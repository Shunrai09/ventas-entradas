"""Admite aficionados por el mismo camino que en producción: ingresar y un ciclo de admisión."""

from __future__ import annotations

import uuid

from app.services import waiting_room

DEFAULT_TEST_CAPACITY = 5000


def ensure_room(match_id: uuid.UUID, capacity: int = DEFAULT_TEST_CAPACITY) -> None:
    waiting_room.create_room(match_id, capacity=capacity)


def join(match_id: uuid.UUID, sub: str) -> uuid.UUID:
    result = waiting_room.join(
        match_id=match_id,
        user_id=sub,
        key=str(uuid.uuid4()),
        path=f"/v1/matches/{match_id}/turns",
    )
    return uuid.UUID(result.response.body["turn_id"])


def admit_fans(match_id: uuid.UUID, subs: list[str]) -> list[uuid.UUID]:
    ensure_room(match_id, max(DEFAULT_TEST_CAPACITY, len(subs)))
    turns = [join(match_id, sub) for sub in subs]
    waiting_room.run_admission_cycle(match_id)
    return turns


def admit_fan(match_id: uuid.UUID, sub: str) -> uuid.UUID:
    return admit_fans(match_id, [sub])[0]
