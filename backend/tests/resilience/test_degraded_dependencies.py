"""Dependencias degradadas (T127)."""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from app import db as app_db
from app.config import get_settings
from app.integrations import payment_gateway
from app.services import outbox
from app.services.retry import TransientError
from tests.support import auth
from tests.support.factories import create_match, expire_reservation, one, seat
from tests.support.flows import hold, process_payments, purchase

pytestmark = pytest.mark.resilience


def test_relay_stopped_then_resumed(client: httpx.Client, db: Any) -> None:
    match = create_match(db)
    pids = []
    for i in range(3):
        rid = hold(client, f"fan-{i}", match.id, [seat(number=i + 1)]).json()["reservation_id"]
        pids.append(purchase(client, f"fan-{i}", rid).json()["purchase_id"])
    backlog = one(db, "SELECT count(*) AS n FROM outbox WHERE sent_at IS NULL")["n"]
    assert backlog == 3
    for pid in pids:
        assert one(db, "SELECT status FROM purchases WHERE id = %s", pid)["status"] == "PENDING"
    process_payments()
    for pid in pids:
        assert one(db, "SELECT status FROM purchases WHERE id = %s", pid)["status"] == "CONFIRMED"


def test_database_down_is_503(client: httpx.Client, monkeypatch: pytest.MonkeyPatch) -> None:
    good_url = get_settings().database_url
    app_db.close_pool()
    monkeypatch.setenv("DATABASE_URL", "postgresql://ventas:x@127.0.0.1:1/ventas")
    monkeypatch.setenv("DB_POOL_TIMEOUT_SECONDS", "0.5")
    monkeypatch.setenv("DB_CONNECT_TIMEOUT_SECONDS", "1")
    get_settings.cache_clear()
    try:
        health = client.get("/v1/health")
        assert health.status_code == 503
        assert health.json()["type"] == "/problems/service-unavailable"
        assert health.headers["Retry-After"]
        api = client.get("/v1/purchases", headers={"Authorization": f"Bearer {auth.fan('f')}"})
        assert api.status_code == 503
        assert api.headers["Retry-After"]
        assert "127.0.0.1" not in api.text
    finally:
        app_db.close_pool()
        monkeypatch.setenv("DATABASE_URL", str(good_url))
        get_settings.cache_clear()
    assert client.get("/v1/health").status_code == 200


def test_refund_exhausting_retries_stays_pending(
    client: httpx.Client, db: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    match = create_match(db)
    rid = hold(client, "fan-1", match.id, [seat()]).json()["reservation_id"]
    pid = purchase(client, "fan-1", rid).json()["purchase_id"]
    expire_reservation(db, rid)

    def down(**_: Any) -> None:
        raise TransientError("pasarela caída")

    monkeypatch.setattr(payment_gateway, "refund", down)
    process_payments()
    body = client.get(
        f"/v1/purchases/{pid}", headers={"Authorization": f"Bearer {auth.fan('fan-1')}"}
    ).json()
    assert (body["status"], body["refund_status"]) == ("EXPIRED", "PENDING")


def test_slow_gateway_expires_and_refunds(
    client: httpx.Client, db: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    match = create_match(db)
    rid = hold(client, "fan-1", match.id, [seat()]).json()["reservation_id"]
    pid = purchase(client, "fan-1", rid, token="tok_slow").json()["purchase_id"]

    def slow(_seconds: float) -> None:
        # Mientras la pasarela tarda, la reserva vence.
        expire_reservation(db, rid)

    monkeypatch.setattr(payment_gateway.time, "sleep", slow)
    process_payments()
    monkeypatch.undo()
    p = one(db, "SELECT status, refund_status FROM purchases WHERE id = %s", pid)
    assert (p["status"], p["refund_status"]) == ("EXPIRED", "REFUNDED")
    assert outbox  # el reembolso viajó por el outbox
