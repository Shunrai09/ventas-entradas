"""Pasarela simulada (T064)."""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.integrations import payment_gateway as gw
from app.services.retry import TransientError


def test_approve_and_decline() -> None:
    ok = gw.charge(key="k1", token="tok_approve", amount=Decimal(10))
    assert ok.approved and ok.reference
    ko = gw.charge(key="k2", token="tok_decline", amount=Decimal(10))
    assert not ko.approved and ko.reason == "PAYMENT_DECLINED"


def test_flaky_fails_twice_then_approves() -> None:
    for _ in range(2):
        with pytest.raises(TransientError):
            gw.charge(key="k3", token="tok_flaky", amount=Decimal(10))
    assert gw.charge(key="k3", token="tok_flaky", amount=Decimal(10)).approved


def test_timeout_always_fails() -> None:
    for _ in range(4):
        with pytest.raises(TransientError):
            gw.charge(key="k4", token="tok_timeout", amount=Decimal(10))
    assert gw.approved_charges("k4") == 0


def test_slow_approves() -> None:
    assert gw.charge(key="k5", token="tok_slow", amount=Decimal(10)).approved


def test_same_key_same_reference_single_charge() -> None:
    a = gw.charge(key="k6", token="tok_approve", amount=Decimal(10))
    b = gw.charge(key="k6", token="tok_approve", amount=Decimal(10))
    assert a.reference == b.reference
    assert gw.approved_charges("k6") == 1
    assert gw.attempts("k6") == 1


def test_refund_is_idempotent_and_noop_without_charge() -> None:
    gw.charge(key="k7", token="tok_approve", amount=Decimal(10))
    r1 = gw.refund(key="refund:k7", charge_key="k7")
    r2 = gw.refund(key="refund:k7", charge_key="k7")
    assert r1 and r1 == r2
    assert gw.refunded("refund:k7")
    assert gw.refund(key="refund:nada", charge_key="nada") is None
    assert not gw.refunded("refund:nada")
