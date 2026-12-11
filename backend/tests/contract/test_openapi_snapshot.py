"""contracts/openapi.json coincide con la aplicación y cubre el contrato (T047, T118)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from scripts.export_openapi import build, default_output, render


@pytest.fixture(scope="module")
def document() -> dict[str, Any]:
    return build()


def test_snapshot_is_up_to_date(document: dict[str, Any]) -> None:
    path: Path = default_output()
    assert path.exists(), "Falta contracts/openapi.json: correr scripts/export_openapi.py"
    assert path.read_text(encoding="utf-8") == render(document), (
        "contracts/openapi.json está desactualizado: correr scripts/export_openapi.py"
    )


EXPECTED = {
    ("get", "/v1/health"): {"200", "503"},
    ("post", "/v1/matches/{matchId}/turns"): {"201", "200", "403", "404", "409", "422"},
    ("get", "/v1/matches/{matchId}/turns/{turnId}"): {"200", "401", "403", "404"},
    ("get", "/v1/matches/{matchId}/turns"): {"200", "401", "403", "404", "422"},
    ("post", "/v1/matches/{matchId}/reservations"): {"201", "401", "403", "404", "409", "422"},
    ("get", "/v1/reservations/{reservationId}"): {"200", "401", "403", "404"},
    ("get", "/v1/reservations"): {"200", "401", "422"},
    ("post", "/v1/reservations/{reservationId}/purchases"): {
        "202",
        "401",
        "403",
        "404",
        "409",
        "422",
    },
    ("get", "/v1/purchases/{purchaseId}"): {"200", "401", "403", "404"},
    ("get", "/v1/purchases"): {"200", "401", "422"},
}


def test_all_contract_routes_and_codes(document: dict[str, Any]) -> None:
    paths = document["paths"]
    for (method, path), codes in EXPECTED.items():
        assert path in paths, path
        responses = paths[path][method]["responses"]
        assert codes <= set(responses), (method, path, codes - set(responses))
        for code, spec in responses.items():
            if code.startswith(("4", "5")):
                assert "application/problem+json" in spec["content"], (path, code)


def test_location_in_creation_responses(document: dict[str, Any]) -> None:
    paths = document["paths"]
    for method, path, code in [
        ("post", "/v1/matches/{matchId}/reservations", "201"),
        ("post", "/v1/reservations/{reservationId}/purchases", "202"),
    ]:
        assert "Location" in paths[path][method]["responses"][code].get("headers", {})


def test_post_requires_idempotency_key(document: dict[str, Any]) -> None:
    for path, item in document["paths"].items():
        if "post" in item:
            params = {p["name"]: p for p in item["post"].get("parameters", [])}
            assert params["Idempotency-Key"]["required"] is True, path


def test_payment_token_never_in_responses(document: dict[str, Any]) -> None:
    for name, schema in document["components"]["schemas"].items():
        if name == "PurchaseRequest":
            continue
        assert "payment_token" not in schema.get("properties", {}), name
