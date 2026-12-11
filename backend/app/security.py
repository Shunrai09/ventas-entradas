"""Autenticación y autorización (Principio V, research R23).

- JWT con RS256 fijo: se rechazan alg=none y HS256 (incluido HS256 firmado con la clave pública).
- Se validan exp, iss y aud.
- La clave pública sale de JWT_PUBLIC_KEY, de JWT_PUBLIC_KEY_FILE (leída al primer uso) o del
  JWKS de Cognito (en caché).
- El rol sale de cognito:groups. Un usuario con los dos grupos se trata como admin.
- 401 cuando falta la identidad o no es válida; 403 cuando falta el permiso.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any

import jwt
from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.config import get_settings
from app.problems import ProblemError

ALGORITHMS = ["RS256"]

_bearer = HTTPBearer(auto_error=False, description="JWT RS256 (Cognito o emisor simulado)")
_key_lock = threading.Lock()
_public_key: str | None = None
_jwks_client: jwt.PyJWKClient | None = None


@dataclass(frozen=True)
class User:
    sub: str
    groups: frozenset[str]

    @property
    def role(self) -> str | None:
        if "admin" in self.groups:
            return "admin"
        if "fan" in self.groups:
            return "fan"
        return None

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"


def reset_key_cache() -> None:
    """Olvida la clave en caché (las pruebas cambian la configuración)."""
    global _public_key, _jwks_client
    with _key_lock:
        _public_key = None
        _jwks_client = None


def _static_public_key() -> str | None:
    global _public_key
    if _public_key is None:
        settings = get_settings()
        with _key_lock:
            if settings.jwt_public_key:
                _public_key = settings.jwt_public_key
            elif settings.jwt_public_key_file:
                _public_key = Path(settings.jwt_public_key_file).read_text(encoding="utf-8")
    return _public_key


def _signing_key(token: str) -> Any:
    static = _static_public_key()
    if static:
        return static
    global _jwks_client
    settings = get_settings()
    if not settings.jwt_jwks_url:
        raise RuntimeError("Falta JWT_PUBLIC_KEY, JWT_PUBLIC_KEY_FILE o JWT_JWKS_URL")
    if _jwks_client is None:
        with _key_lock:
            if _jwks_client is None:
                _jwks_client = jwt.PyJWKClient(settings.jwt_jwks_url, cache_keys=True)
    return _jwks_client.get_signing_key_from_jwt(token).key


def _unauthorized(detail: str) -> ProblemError:
    return ProblemError(
        "unauthorized", detail=detail, headers={"WWW-Authenticate": 'Bearer realm="ventas"'}
    )


def decode_token(token: str) -> User:
    settings = get_settings()
    try:
        header = jwt.get_unverified_header(token)
        if header.get("alg") not in ALGORITHMS:
            raise _unauthorized("Algoritmo de firma no permitido.")
        claims = jwt.decode(
            token,
            key=_signing_key(token),
            algorithms=ALGORITHMS,
            audience=settings.jwt_audience,
            issuer=settings.jwt_issuer,
            options={"require": ["exp", "iss", "aud", "sub"]},
        )
    except ProblemError:
        raise
    except jwt.ExpiredSignatureError as exc:
        raise _unauthorized("El token venció.") from exc
    except (jwt.InvalidTokenError, jwt.PyJWKClientError, ValueError) as exc:
        raise _unauthorized("El token no es válido.") from exc
    groups = claims.get("cognito:groups") or []
    if isinstance(groups, str):
        groups = [groups]
    return User(sub=str(claims["sub"]), groups=frozenset(str(g) for g in groups))


def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> User:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise _unauthorized("Falta el encabezado Authorization: Bearer <token>.")
    user = decode_token(credentials.credentials)
    if user.role is None:
        raise ProblemError("forbidden", detail="El usuario no tiene un rol válido.")
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def require_fan(user: CurrentUser) -> User:
    if user.role != "fan":
        raise ProblemError("forbidden", detail="Esta operación es solo para aficionados.")
    return user


def require_admin(user: CurrentUser) -> User:
    if user.role != "admin":
        raise ProblemError("forbidden", detail="Esta operación es solo para administradores.")
    return user


FanUser = Annotated[User, Depends(require_fan)]
AdminUser = Annotated[User, Depends(require_admin)]


def ensure_owner_or_admin(user: User, owner_id: str) -> None:
    """403 sin datos del recurso si no es del usuario ni es administrador."""
    if user.is_admin or user.sub == owner_id:
        return
    raise ProblemError("forbidden", detail="El recurso no pertenece al usuario.")
