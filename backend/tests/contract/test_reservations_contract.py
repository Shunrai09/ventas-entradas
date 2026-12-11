"""Contrato de POST /v1/matches/{matchId}/reservations (T050)."""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from app.problems import all_problem_types
from tests.support import auth
from tests.support.factories import create_match, seat
from tests.support.flows import hold
from tests.support.waiting_room import admit_fan

CATALOG = {f"/problems/{p.code}" for p in all_problem_types()}


def test_201_receipt(client: httpx.Client, db: Any) -> None:
    match = create_match(db)
    resp = hold(client, "fan-1", match.id, [seat(number=1), seat(number=2)])
    assert resp.status_code == 201
    body = resp.json()
    assert resp.headers["Location"] == f"/v1/reservations/{body['reservation_id']}"
    assert set(body) == {
        "reservation_id",
        "match_id",
        "seats",
        "amount",
        "created_at",
        "expires_at",
    }
    assert "status" not in body
    assert body["amount"] == "500.00"
    assert body["seats"][0] == {"zone": "Tribuna", "row": "A", "number": 1, "price": "250.00"}
    assert body["expires_at"].endswith("Z")


@pytest.mark.parametrize(
    "payload",
    [
        {"seats": [seat(number=n) for n in range(1, 6)]},
        {"seats": [seat(number=1), seat(number=1)]},
        {"seats": [seat(number=0)]},
        {"seats": []},
        {"seats": [seat()], "otro": 1},
        {"seats": [{**seat(), "extra": True}]},
    ],
    ids=["mas-de-4", "repetidos", "numero-0", "vacio", "campo-desconocido", "campo-en-asiento"],
)
def test_422_cases(client: httpx.Client, db: Any, payload: dict[str, Any]) -> None:
    match = create_match(db)
    admit_fan(match.id, "fan-1")
    resp = client.post(
        f"/v1/matches/{match.id}/reservations", json=payload, headers=auth.headers("fan-1")
    )
    assert resp.status_code == 422
    assert resp.headers["content-type"].startswith("application/problem+json")
    assert resp.json()["type"] == "/problems/validation-error"


def test_missing_idempotency_key_is_422(client: httpx.Client, db: Any) -> None:
    match = create_match(db)
    admit_fan(match.id, "fan-1")
    resp = client.post(
        f"/v1/matches/{match.id}/reservations",
        json={"seats": [seat()]},
        headers=auth.headers("fan-1", with_key=False),
    )
    assert resp.status_code == 422
    assert resp.json()["type"] == "/problems/validation-error"


def test_errors_are_problem_details_from_catalog(client: httpx.Client, db: Any) -> None:
    match = create_match(db)
    hold(client, "fan-1", match.id, [seat()])
    responses = [
        hold(client, "fan-2", match.id, [seat()]),  # 409
        hold(client, "fan-3", match.id, [seat(number=999)]),  # 404
        hold(client, "fan-4", match.id, [seat(number=5)], admit=False),  # 403
        client.post(f"/v1/matches/{match.id}/reservations", json={"seats": [seat()]}),  # 401
    ]
    for resp in responses:
        assert resp.status_code >= 400
        assert resp.headers["content-type"].startswith("application/problem+json")
        body = resp.json()
        assert body["type"] in CATALOG
        assert {"title", "status", "detail", "instance", "correlation_id"} <= set(body)
