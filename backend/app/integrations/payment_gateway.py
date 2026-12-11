"""Pasarela de pago simulada (research R24), determinista según el token.

| Token        | Comportamiento                                            |
|--------------|-----------------------------------------------------------|
| tok_approve  | Aprueba                                                   |
| tok_decline  | Rechaza (error de negocio: no se reintenta)               |
| tok_flaky    | Falla 2 veces con un error transitorio y luego aprueba    |
| tok_timeout  | Siempre agota el tiempo (error transitorio)               |
| tok_slow     | Aprueba después de GATEWAY_SLOW_DELAY_SECONDS             |
| otro         | Rechaza                                                   |

La referencia del cobro se deriva de la clave de idempotencia: la misma clave devuelve la misma
referencia y no cobra otra vez. Lleva un registro en memoria de cobros y reembolsos, para medir
SC-002 en las pruebas.
"""

from __future__ import annotations

import hashlib
import threading
import time
from dataclasses import dataclass
from decimal import Decimal

from app.config import get_settings
from app.services.retry import TransientError


@dataclass(frozen=True)
class ChargeResult:
    approved: bool
    reference: str | None
    reason: str | None


@dataclass
class _Charge:
    key: str
    amount: Decimal
    result: ChargeResult


_lock = threading.Lock()
_charges: dict[str, _Charge] = {}
_refunds: dict[str, str] = {}
_attempts: dict[str, int] = {}

FLAKY_FAILURES = 2

# Comportamiento de cada token simulado (no son secretos: son los valores de prueba de R24).
_BEHAVIOR = {
    "tok_approve": "approve",
    "tok_decline": "decline",
    "tok_flaky": "flaky",
    "tok_timeout": "timeout",
    "tok_slow": "slow",
}


def _reference(prefix: str, key: str) -> str:
    return f"{prefix}_{hashlib.sha256(key.encode()).hexdigest()[:20]}"


def charge(*, key: str, token: str, amount: Decimal) -> ChargeResult:
    with _lock:
        existing = _charges.get(key)
        if existing is not None:
            return existing.result
        attempt = _attempts.get(key, 0) + 1
        _attempts[key] = attempt
    behavior = _BEHAVIOR.get(token, "decline")
    if behavior == "timeout":
        raise TransientError("La pasarela no respondió a tiempo")
    if behavior == "flaky" and attempt <= FLAKY_FAILURES:
        raise TransientError("La pasarela respondió 503")
    if behavior == "slow":
        time.sleep(get_settings().gateway_slow_delay_seconds)
    if behavior in ("approve", "flaky", "slow"):
        result = ChargeResult(approved=True, reference=_reference("ch", key), reason=None)
    else:
        result = ChargeResult(approved=False, reference=None, reason="PAYMENT_DECLINED")
    with _lock:
        # Si otra entrega cobró mientras tanto, gana la primera: un solo cobro por clave.
        stored = _charges.setdefault(key, _Charge(key=key, amount=amount, result=result))
    return stored.result


def refund(*, key: str, charge_key: str) -> str | None:
    """Revierte el cobro de charge_key. Idempotente por key; sin cobro aprobado no hace nada."""
    with _lock:
        if key in _refunds:
            return _refunds[key]
        charged = _charges.get(charge_key)
        if charged is None or not charged.result.approved:
            _refunds[key] = ""
            return None
        reference = _reference("rf", key)
        _refunds[key] = reference
        return reference


# --- Inspección (pruebas y demos) ----------------------------------------------------------------


def approved_charges(key: str) -> int:
    with _lock:
        c = _charges.get(key)
        return 1 if c is not None and c.result.approved else 0


def refunded(key: str) -> bool:
    with _lock:
        return bool(_refunds.get(key))


def attempts(key: str) -> int:
    with _lock:
        return _attempts.get(key, 0)


def reset() -> None:
    with _lock:
        _charges.clear()
        _refunds.clear()
        _attempts.clear()
