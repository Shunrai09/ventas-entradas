"""Tokens de prueba: un par RSA propio de la sesión, inyectado en Settings por conftest.py."""

from __future__ import annotations

import time
import uuid
from typing import Any

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

ISSUER = "ventas-entradas-test"
AUDIENCE = "ventas-entradas-api-test"


def _pair() -> tuple[str, str]:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    private = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()
    public = (
        key.public_key()
        .public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
        .decode()
    )
    return private, public


PRIVATE_KEY, PUBLIC_KEY = _pair()
OTHER_PRIVATE_KEY, _ = _pair()


def claims(sub: str, roles: tuple[str, ...] = ("fan",), **overrides: Any) -> dict[str, Any]:
    now = int(time.time())
    data: dict[str, Any] = {
        "sub": sub,
        "cognito:groups": list(roles),
        "iss": ISSUER,
        "aud": AUDIENCE,
        "iat": now,
        "exp": now + 3600,
    }
    data.update(overrides)
    return {k: v for k, v in data.items() if v is not None}


def token(sub: str, roles: tuple[str, ...] = ("fan",), **overrides: Any) -> str:
    return jwt.encode(claims(sub, roles, **overrides), PRIVATE_KEY, algorithm="RS256")


def fan(sub: str) -> str:
    return token(sub, ("fan",))


def admin(sub: str = "admin-1") -> str:
    return token(sub, ("admin",))


def new_key() -> str:
    return str(uuid.uuid4())


def headers(
    sub: str, role: str = "fan", key: str | None = None, *, with_key: bool = True
) -> dict[str, str]:
    roles = ("fan", "admin") if role == "both" else (role,)
    h = {"Authorization": f"Bearer {token(sub, roles)}"}
    if with_key:
        h["Idempotency-Key"] = key or new_key()
    return h


# --- Tokens inválidos ----------------------------------------------------------------------------


def expired(sub: str = "fan-x") -> str:
    past = int(time.time()) - 7200
    return token(sub, iat=past, exp=past + 60)


def foreign_signature(sub: str = "fan-x") -> str:
    return jwt.encode(claims(sub), OTHER_PRIVATE_KEY, algorithm="RS256")


def alg_none(sub: str = "fan-x") -> str:
    return jwt.encode(claims(sub), key=None, algorithm="none")  # type: ignore[arg-type]


def hs256_with_public_key(sub: str = "fan-x") -> str:
    """Ataque de confusión de algoritmo: HS256 firmado con la clave pública como secreto."""
    import base64
    import hashlib
    import hmac
    import json

    def b64(data: bytes) -> str:
        return base64.urlsafe_b64encode(data).decode().rstrip("=")

    header = b64(json.dumps({"alg": "HS256", "typ": "JWT"}).encode())
    payload = b64(json.dumps(claims(sub)).encode())
    signing_input = f"{header}.{payload}".encode()
    signature = hmac.new(PUBLIC_KEY.encode(), signing_input, hashlib.sha256).digest()
    return f"{header}.{payload}.{b64(signature)}"


def wrong_issuer(sub: str = "fan-x") -> str:
    return token(sub, iss="otro-emisor")


def wrong_audience(sub: str = "fan-x") -> str:
    return token(sub, aud="otra-api")


def no_groups(sub: str = "fan-x") -> str:
    return token(sub, roles=())


def bearer(tok: str, key: str | None = None) -> dict[str, str]:
    return {"Authorization": f"Bearer {tok}", "Idempotency-Key": key or new_key()}
