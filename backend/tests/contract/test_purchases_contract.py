"""Contrato de POST /v1/reservations/{id}/purchases (T065)."""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from tests.support import auth
from tests.support.factories import create_match, seat
from tests.support.flows import hold, purchase


def _reservation(client: httpx.Client, db: Any) -> str:
    match = create_match(db)
    resp = hold(client, "fan-1", match.id, [seat()])
    return str(resp.json()["reservation_id"])


def test_202_receipt(client: httpx.Client, db: Any) -> None:
    rid = _reservation(client, db)
    resp = purchase(client, "fan-1", rid)
    assert resp.status_code == 202
    body = resp.json()
    assert resp.headers["Location"] == f"/v1/purchases/{body['purchase_id']}"
    assert set(body) == {"purchase_id", "reservation_id", "amount", "created_at"}
    assert "tok_approve" not in resp.text


@pytest.mark.parametrize(
    "payload",
    [
        {"payment_token": "ab"},
        {"payment_token": "x" * 65},
        {"payment_token": "tok_approve", "x": 1},
        {},
    ],
    ids=["corto", "largo", "campo-desconocido", "vacio"],
)
def test_422(client: httpx.Client, db: Any, payload: dict[str, Any]) -> None:
    rid = _reservation(client, db)
    resp = client.post(
        f"/v1/reservations/{rid}/purchases", json=payload, headers=auth.headers("fan-1")
    )
    assert resp.status_code == 422
    assert resp.json()["type"] == "/problems/validation-error"


def test_missing_key_is_422(client: httpx.Client, db: Any) -> None:
    rid = _reservation(client, db)
    resp = client.post(
        f"/v1/reservations/{rid}/purchases",
        json={"payment_token": "tok_approve"},
        headers=auth.headers("fan-1", with_key=False),
    )
    assert resp.status_code == 422
