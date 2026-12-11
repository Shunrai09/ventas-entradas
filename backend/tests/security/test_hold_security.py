"""401 y 403 al apartar (T055)."""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from tests.support import auth
from tests.support.factories import count, create_match, seat
from tests.support.waiting_room import admit_fan


@pytest.mark.parametrize(
    "headers",
    [
        {"Idempotency-Key": "sin-token-123"},
        auth.bearer(auth.foreign_signature("fan-1")),
        auth.bearer(auth.alg_none("fan-1")),
        auth.bearer(auth.wrong_issuer("fan-1")),
        auth.bearer(auth.wrong_audience("fan-1")),
        auth.bearer(auth.expired("fan-1")),
        auth.bearer(auth.hs256_with_public_key("fan-1")),
    ],
    ids=["sin-token", "firma", "alg-none", "iss", "aud", "vencido", "hs256"],
)
def test_401(client: httpx.Client, db: Any, headers: dict[str, str]) -> None:
    match = create_match(db)
    admit_fan(match.id, "fan-1")
    resp = client.post(
        f"/v1/matches/{match.id}/reservations", json={"seats": [seat()]}, headers=headers
    )
    assert resp.status_code == 401
    assert resp.json()["type"] == "/problems/unauthorized"
    assert resp.headers["WWW-Authenticate"].startswith("Bearer")
    assert count(db, "reservations") == 0


def test_admin_is_403(client: httpx.Client, db: Any) -> None:
    match = create_match(db)
    resp = client.post(
        f"/v1/matches/{match.id}/reservations",
        json={"seats": [seat()]},
        headers=auth.headers("admin-1", role="admin"),
    )
    assert resp.status_code == 403
    assert resp.json()["type"] == "/problems/forbidden"
    both = client.post(
        f"/v1/matches/{match.id}/reservations",
        json={"seats": [seat()]},
        headers=auth.headers("admin-2", role="both"),
    )
    assert both.status_code == 403
    assert count(db, "reservations") == 0
