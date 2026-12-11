"""Huella de la petición y validación de la clave (T042)."""

from __future__ import annotations

import pytest

from app.problems import ProblemError
from app.services.idempotency import fingerprint, validate_key


def test_fingerprint_ignores_key_order_and_spaces() -> None:
    a = fingerprint("/v1/x", {"seats": [{"zone": "A", "row": "1", "number": 2}]})
    b = fingerprint("/v1/x", {"seats": [{"number": 2, "row": "1", "zone": "A"}]})
    assert a == b


def test_fingerprint_changes_with_body_or_path() -> None:
    base = fingerprint("/v1/x", {"a": 1})
    assert fingerprint("/v1/x", {"a": 2}) != base
    assert fingerprint("/v1/y", {"a": 1}) != base


@pytest.mark.parametrize("key", ["12345678", "a" * 128, "3fa85f64-5717-4562-b3fc-2c963f66afa6"])
def test_valid_keys(key: str) -> None:
    assert validate_key(key) == key


@pytest.mark.parametrize("key", [None, "", "1234567", "a" * 129, "con espacio1", "tab\tkey12"])
def test_invalid_keys(key: str | None) -> None:
    with pytest.raises(ProblemError) as err:
        validate_key(key)
    assert err.value.code == "validation-error"
