"""Salud, correlation_id y Problem Details (T044)."""

from __future__ import annotations

import httpx

from tests.support import auth


def test_health_without_token(client: httpx.Client) -> None:
    resp = client.get("/v1/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_correlation_id_is_returned_or_generated(client: httpx.Client) -> None:
    resp = client.get("/v1/health", headers={"X-Correlation-ID": "abc-123"})
    assert resp.headers["X-Correlation-ID"] == "abc-123"
    generated = client.get("/v1/health").headers["X-Correlation-ID"]
    assert len(generated) >= 32


def test_unknown_route_is_problem_404(client: httpx.Client) -> None:
    resp = client.get("/v1/no-existe")
    assert resp.status_code == 404
    assert resp.headers["content-type"].startswith("application/problem+json")
    assert resp.json()["type"] == "/problems/not-found"


def test_forced_error_is_generic_500(client: httpx.Client) -> None:
    resp = client.get("/v1/_test/boom", headers={"X-Correlation-ID": "cid-500"})
    assert resp.status_code == 500
    body = resp.json()
    assert body["type"] == "/problems/internal-error"
    assert body["correlation_id"] == "cid-500"
    assert "datos internos" not in resp.text
    assert "Traceback" not in resp.text


def test_unknown_field_is_422(client: httpx.Client, db) -> None:  # type: ignore[no-untyped-def]
    from tests.support.factories import create_match, seat

    match = create_match(db)
    resp = client.post(
        f"/v1/matches/{match.id}/reservations",
        json={"seats": [seat()], "extra": True},
        headers=auth.headers("fan-1"),
    )
    assert resp.status_code == 422
    body = resp.json()
    assert body["type"] == "/problems/validation-error"
    assert body["errors"] and {"loc", "msg"} <= set(body["errors"][0])
