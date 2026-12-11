"""SC-010: dueño, administrador, 403 sin datos y 401 sin token (T084)."""

from __future__ import annotations

import uuid
from typing import Any

import httpx

from tests.support import auth
from tests.support.factories import create_match, seat
from tests.support.flows import hold, purchase


def _setup(client: httpx.Client, db: Any) -> tuple[str, str]:
    match = create_match(db)
    rid = hold(client, "fan-1", match.id, [seat()]).json()["reservation_id"]
    pid = purchase(client, "fan-1", rid).json()["purchase_id"]
    return rid, pid


def test_foreign_resources_are_403_without_data(client: httpx.Client, db: Any) -> None:
    rid, pid = _setup(client, db)
    h = {"Authorization": f"Bearer {auth.fan('fan-2')}"}
    for url in (f"/v1/reservations/{rid}", f"/v1/purchases/{pid}"):
        resp = client.get(url, headers=h)
        assert resp.status_code == 403
        assert resp.json()["type"] == "/problems/forbidden"
        assert "fan-1" not in resp.text
        assert "Tribuna" not in resp.text


def test_missing_is_404(client: httpx.Client, db: Any) -> None:
    h = {"Authorization": f"Bearer {auth.fan('fan-1')}"}
    assert client.get(f"/v1/reservations/{uuid.uuid4()}", headers=h).status_code == 404
    assert client.get(f"/v1/purchases/{uuid.uuid4()}", headers=h).status_code == 404


def test_admin_gets_200(client: httpx.Client, db: Any) -> None:
    rid, pid = _setup(client, db)
    h = {"Authorization": f"Bearer {auth.admin()}"}
    assert client.get(f"/v1/reservations/{rid}", headers=h).status_code == 200
    assert client.get(f"/v1/purchases/{pid}", headers=h).status_code == 200


def test_all_gets_require_token(client: httpx.Client, db: Any) -> None:
    rid, pid = _setup(client, db)
    match_id = uuid.uuid4()
    for url in (
        f"/v1/reservations/{rid}",
        "/v1/reservations",
        f"/v1/purchases/{pid}",
        "/v1/purchases",
        f"/v1/matches/{match_id}/turns",
        f"/v1/matches/{match_id}/turns/{uuid.uuid4()}",
    ):
        resp = client.get(url)
        assert resp.status_code == 401, url
        assert resp.headers["WWW-Authenticate"].startswith("Bearer")
