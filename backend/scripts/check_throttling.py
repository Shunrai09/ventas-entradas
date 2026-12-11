"""Verifica SC-009 contra una etapa desplegada en AWS (T130). No corre en local: ahí no hay API
Gateway ni WAF.

Lanza una ráfaga por encima del límite de una ruta y comprueba que el exceso recibe, en menos de
1 s, un 429 Problem Details con Retry-After (GatewayResponses THROTTLED de template.yaml).

Uso (el token lo emite Cognito; nunca se imprime):
    API_URL=https://xxxx.execute-api.us-east-1.amazonaws.com/prod \
    API_TOKEN=... python scripts/check_throttling.py --requests 1500 --concurrency 300

Por defecto ataca GET /v1/matches/{matchId}/turns/{turnId} con un turno inexistente: no escribe
nada en la base, y el throttling de API Gateway actúa antes de invocar la Lambda.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
import uuid
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

SEED_MATCH_ID = "11111111-1111-4111-8111-111111111111"


def _one(url: str, token: str) -> tuple[int, float, dict[str, str], bytes]:
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})  # noqa: S310
    started = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:  # noqa: S310 - URL del operador
            body = resp.read()
            return resp.status, time.monotonic() - started, dict(resp.headers), body
    except urllib.error.HTTPError as err:
        body = err.read()
        return err.code, time.monotonic() - started, dict(err.headers), body


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("--requests", type=int, default=1500)
    parser.add_argument("--concurrency", type=int, default=300)
    parser.add_argument("--match-id", default=SEED_MATCH_ID)
    args = parser.parse_args()
    base = os.environ.get("API_URL", "").rstrip("/")
    token = os.environ.get("API_TOKEN", "")
    if not base.startswith("https://") or not token:
        print("Defina API_URL (https://…/prod) y API_TOKEN.", file=sys.stderr)
        return 2
    url = f"{base}/v1/matches/{args.match_id}/turns/{uuid.uuid4()}"

    with ThreadPoolExecutor(max_workers=args.concurrency) as pool:
        results = list(pool.map(lambda _: _one(url, token), range(args.requests)))

    codes = Counter(code for code, *_ in results)
    throttled = [r for r in results if r[0] == 429]
    print(f"Respuestas: {dict(codes)}")
    failures: list[str] = []
    if not throttled:
        failures.append("Ninguna petición recibió 429: la ráfaga no superó el límite")
    slow = [r for r in throttled if r[1] >= 1.0]
    if slow:
        failures.append(f"{len(slow)} respuestas 429 tardaron 1 s o más")
    for _, _, headers, body in throttled:
        lower = {k.lower(): v for k, v in headers.items()}
        if "retry-after" not in lower:
            failures.append("Un 429 llegó sin Retry-After")
            break
        if not lower.get("content-type", "").startswith("application/problem+json"):
            failures.append("Un 429 llegó sin application/problem+json")
            break
        try:
            problem = json.loads(body)
        except ValueError:
            failures.append("Un 429 llegó con un cuerpo que no es JSON")
            break
        if problem.get("status") != 429 or "type" not in problem:
            failures.append("Un 429 llegó sin los campos de Problem Details")
            break
    if throttled:
        worst = max(r[1] for r in throttled)
        print(f"429 recibidos: {len(throttled)}; el más lento tardó {worst * 1000:.0f} ms")
    for failure in failures:
        print(f"FALLA: {failure}")
    print("SC-009 cumplido" if not failures else "SC-009 NO cumplido")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
