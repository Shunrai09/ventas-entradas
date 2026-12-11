"""Validación del JWT y roles (T041)."""

from __future__ import annotations

import pytest

from app.problems import ProblemError
from app.security import decode_token, require_admin, require_fan
from tests.support import auth


def test_valid_token_is_accepted() -> None:
    user = decode_token(auth.fan("fan-1"))
    assert user.sub == "fan-1"
    assert user.role == "fan"


@pytest.mark.parametrize(
    "token",
    [
        auth.alg_none(),
        auth.hs256_with_public_key(),
        auth.foreign_signature(),
        auth.wrong_issuer(),
        auth.wrong_audience(),
        auth.expired(),
        "no-es-un-jwt",
    ],
    ids=["alg-none", "hs256-clave-publica", "firma-ajena", "iss", "aud", "vencido", "basura"],
)
def test_invalid_tokens_are_rejected(token: str) -> None:
    with pytest.raises(ProblemError) as err:
        decode_token(token)
    assert err.value.code == "unauthorized"
    assert err.value.status == 401
    assert err.value.headers["WWW-Authenticate"].startswith("Bearer")


def test_roles() -> None:
    assert decode_token(auth.token("a", ("fan",))).role == "fan"
    assert decode_token(auth.token("a", ("admin",))).role == "admin"
    both = decode_token(auth.token("a", ("fan", "admin")))
    assert both.role == "admin"
    assert decode_token(auth.no_groups()).role is None


def test_require_role_dependencies() -> None:
    fan = decode_token(auth.fan("f"))
    admin = decode_token(auth.admin("a"))
    assert require_fan(fan) is fan
    assert require_admin(admin) is admin
    with pytest.raises(ProblemError) as err:
        require_fan(admin)
    assert err.value.status == 403
    with pytest.raises(ProblemError) as err:
        require_admin(fan)
    assert err.value.status == 403
