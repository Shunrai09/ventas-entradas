"""Emisor simulado de JWT para desarrollo local (research R23).

Si falta, genera un par de claves RSA de desarrollo en .dev-keys/ (en la raíz del repositorio,
ignorada por git) y emite un JWT RS256 con los claims que valida la API: sub, cognito:groups, iss,
aud, iat y exp (1 hora). La API lee la clave pública de JWT_PUBLIC_KEY_FILE.

Uso, desde backend/:
    uv run python scripts/issue_token.py --sub fan-1 --role fan
    uv run python scripts/issue_token.py --sub admin-1 --role admin
    uv run python scripts/issue_token.py --sub ambos-1 --role fan --role admin
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

DEFAULT_KEYS_DIR = Path(__file__).resolve().parents[2] / ".dev-keys"
PRIVATE_KEY_FILE = "jwt_private.pem"
PUBLIC_KEY_FILE = "jwt_public.pem"
DEFAULT_TTL_SECONDS = 3600
ROLES = ("fan", "admin")


def ensure_key_pair(keys_dir: Path) -> bytes:
    """Devuelve la clave privada en PEM. Si falta alguna de las dos claves, crea un par nuevo."""
    private_path = keys_dir / PRIVATE_KEY_FILE
    public_path = keys_dir / PUBLIC_KEY_FILE
    if private_path.exists() and public_path.exists():
        return private_path.read_bytes()

    keys_dir.mkdir(parents=True, exist_ok=True)
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    private_pem = key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    public_pem = key.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    private_path.write_bytes(private_pem)
    private_path.chmod(0o600)
    public_path.write_bytes(public_pem)
    print(f"Par de claves de desarrollo creado en {keys_dir}", file=sys.stderr)
    return private_pem


def issue_token(
    private_pem: bytes | rsa.RSAPrivateKey,
    *,
    sub: str,
    roles: list[str],
    issuer: str,
    audience: str,
    ttl_seconds: int,
) -> str:
    """Firma un JWT RS256 con los claims que espera la API."""
    issued_at = int(time.time())
    claims = {
        "sub": sub,
        "cognito:groups": roles,
        "iss": issuer,
        "aud": audience,
        "iat": issued_at,
        "exp": issued_at + ttl_seconds,
    }
    return jwt.encode(claims, private_pem, algorithm="RS256")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Emite un JWT RS256 de desarrollo.")
    parser.add_argument("--sub", required=True, help="Identificador del usuario (claim sub)")
    parser.add_argument(
        "--role",
        action="append",
        choices=ROLES,
        dest="roles",
        help="Grupo de cognito:groups; se puede repetir. Por defecto, fan.",
    )
    parser.add_argument("--issuer", default=os.environ.get("JWT_ISSUER", "ventas-entradas-local"))
    parser.add_argument("--audience", default=os.environ.get("JWT_AUDIENCE", "ventas-entradas-api"))
    parser.add_argument(
        "--ttl", type=int, default=DEFAULT_TTL_SECONDS, help="Vigencia en segundos (1 hora)"
    )
    parser.add_argument(
        "--keys-dir",
        type=Path,
        default=Path(os.environ.get("DEV_KEYS_DIR", DEFAULT_KEYS_DIR)),
        help="Carpeta de las claves de desarrollo",
    )
    args = parser.parse_args(argv)
    if args.ttl <= 0:
        parser.error("--ttl debe ser mayor que 0")
    return args


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    private_pem = ensure_key_pair(args.keys_dir)
    roles: list[str] = sorted(set(args.roles or ["fan"]))
    token = issue_token(
        private_pem,
        sub=args.sub,
        roles=roles,
        issuer=args.issuer,
        audience=args.audience,
        ttl_seconds=args.ttl,
    )
    print(token)


if __name__ == "__main__":
    main()
