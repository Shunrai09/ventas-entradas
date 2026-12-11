"""Contrato de las consultas de estado (T081)."""

from __future__ import annotations

from typing import Any

import httpx

from tests.support import auth
from tests.support.factories import create_match, seat
from tests.support.flows import hold, purchase

RESERVATION_FIELDS = {
    "reservation_id",
    "match_id",
    "status",
    "seats",
    "amount",
    "created_at",
    "expires_at",
    "purchases",
    "server_time",
}
PURCHASE_FIELDS = {
    "purchase_id",
    "reservation_id",
    "match_id",
    "status",
    "status_reason",
    "refund_status",
    "seats",
    "amount",
    "reservation_expires_at",
    "created_at",
    "finalized_at",
    "server_time",
}


def _setup(client: httpx.Client, db: Any) -> tuple[str, str]:
    match = create_match(db)
    rid = hold(client, "fan-1", match.id, [seat()]).json()["reservation_id"]
    pid = purchase(client, "fan-1", rid).json()["purchase_id"]
    return rid, pid


def test_fan_views_without_user_id(client: httpx.Client, db: Any) -> None:
    rid, pid = _setup(client, db)
    h = {"Authorization": f"Bearer {auth.fan('fan-1')}"}
    r = client.get(f"/v1/reservations/{rid}", headers=h)
    p = client.get(f"/v1/purchases/{pid}", headers=h)
    assert r.status_code == p.status_code == 200
    assert set(r.json()) == RESERVATION_FIELDS
    assert set(p.json()) == PURCHASE_FIELDS
    assert r.json()["purchases"][0] == {
        "purchase_id": pid,
        "status": "PENDING",
        "url": f"/v1/purchases/{pid}",
    }


def test_admin_views_include_user_id(client: httpx.Client, db: Any) -> None:
    rid, pid = _setup(client, db)
    h = {"Authorization": f"Bearer {auth.admin()}"}
    r = client.get(f"/v1/reservations/{rid}", headers=h).json()
    p = client.get(f"/v1/purchases/{pid}", headers=h).json()
    assert r["user_id"] == p["user_id"] == "fan-1"


def test_payment_token_never_returned(client: httpx.Client, db: Any) -> None:
    rid, pid = _setup(client, db)
    for tok in (auth.fan("fan-1"), auth.admin()):
        h = {"Authorization": f"Bearer {tok}"}
        for url in (
            f"/v1/reservations/{rid}",
            f"/v1/purchases/{pid}",
            "/v1/purchases",
            "/v1/reservations",
        ):
            resp = client.get(url, headers=h)
            assert "payment_token" not in resp.text and "tok_approve" not in resp.text


def test_listings_shape(client: httpx.Client, db: Any) -> None:
    _setup(client, db)
    h = {"Authorization": f"Bearer {auth.fan('fan-1')}"}
    for url in ("/v1/reservations", "/v1/purchases"):
        body = client.get(url, headers=h).json()
        assert set(body) == {"items", "next_cursor"}
        assert len(body["items"]) == 1
