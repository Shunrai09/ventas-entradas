"""Listados por cursor y filtros (T083)."""

from __future__ import annotations

from typing import Any

import httpx

from tests.support import auth
from tests.support.factories import create_match, give_tickets


def _purchases_for(
    db: Any, n: int, user: str, zones: dict[str, tuple[str, int, int]] | None = None
) -> Any:
    match = create_match(db, zones or {"General": ("80.00", 30, 10)})
    for _ in range(n):
        give_tickets(db, match, user, 1)
    return match


def test_25_purchases_in_3_pages(client: httpx.Client, db: Any) -> None:
    _purchases_for(db, 25, "fan-1")
    _purchases_for(db, 3, "fan-2")
    h = {"Authorization": f"Bearer {auth.fan('fan-1')}"}
    seen: list[tuple[str, str]] = []
    url = "/v1/purchases?limit=10"
    pages = 0
    while url:
        body = client.get(url, headers=h).json()
        pages += 1
        seen.extend((i["created_at"], i["purchase_id"]) for i in body["items"])
        url = f"/v1/purchases?limit=10&cursor={body['next_cursor']}" if body["next_cursor"] else ""
    assert pages == 3
    assert len(seen) == 25
    assert len(set(seen)) == 25
    assert seen == sorted(seen, reverse=True)


def test_fan_sees_only_own_even_with_user_id(client: httpx.Client, db: Any) -> None:
    _purchases_for(db, 2, "fan-1")
    _purchases_for(db, 3, "fan-2")
    h = {"Authorization": f"Bearer {auth.fan('fan-1')}"}
    body = client.get("/v1/purchases?user_id=fan-2", headers=h).json()
    assert len(body["items"]) == 2
    reservations = client.get("/v1/reservations?user_id=fan-2", headers=h).json()
    assert len(reservations["items"]) == 2


def test_admin_filters(client: httpx.Client, db: Any) -> None:
    m1 = _purchases_for(db, 2, "fan-1")
    _purchases_for(db, 3, "fan-2")
    h = {"Authorization": f"Bearer {auth.admin()}"}
    assert len(client.get("/v1/purchases", headers=h).json()["items"]) == 5
    assert len(client.get(f"/v1/purchases?match_id={m1.id}", headers=h).json()["items"]) == 2
    assert len(client.get("/v1/purchases?user_id=fan-2", headers=h).json()["items"]) == 3
    assert len(client.get("/v1/purchases?status=CONFIRMED", headers=h).json()["items"]) == 5
    assert client.get("/v1/purchases?status=REJECTED", headers=h).json()["items"] == []
    assert len(client.get("/v1/reservations?status=CONFIRMED", headers=h).json()["items"]) == 5


def test_bad_cursor_and_limit(client: httpx.Client, db: Any) -> None:
    h = {"Authorization": f"Bearer {auth.fan('fan-1')}"}
    assert client.get("/v1/purchases?cursor=alterado!!", headers=h).status_code == 422
    assert client.get("/v1/reservations?limit=101", headers=h).status_code == 422
    assert client.get("/v1/purchases?status=OTRO", headers=h).status_code == 422
