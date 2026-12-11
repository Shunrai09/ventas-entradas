"""Cursores opacos y límites de página (T043)."""

from __future__ import annotations

import pytest

from app.problems import ProblemError
from app.schemas.common import decode_cursor, encode_cursor


def test_cursor_roundtrip() -> None:
    values = {"c": "2026-12-11T10:00:00.123456Z", "i": "3fa85f64-5717-4562-b3fc-2c963f66afa6"}
    assert decode_cursor(encode_cursor(values), ("c", "i")) == values


@pytest.mark.parametrize("cursor", ["%%%", "bm9wZQ", encode_cursor({"x": 1}), "eyJjIjoxfQ"])
def test_tampered_cursor_is_422(cursor: str) -> None:
    with pytest.raises(ProblemError) as err:
        decode_cursor(cursor, ("c", "i"))
    assert err.value.status == 422


def test_none_cursor() -> None:
    assert decode_cursor(None, ("c", "i")) is None


def test_limit_bounds_via_api(client, db) -> None:  # type: ignore[no-untyped-def]
    from tests.support import auth

    headers = {"Authorization": f"Bearer {auth.fan('f1')}"}
    assert client.get("/v1/purchases?limit=0", headers=headers).status_code == 422
    assert client.get("/v1/purchases?limit=101", headers=headers).status_code == 422
    assert client.get("/v1/purchases?limit=100", headers=headers).status_code == 200
