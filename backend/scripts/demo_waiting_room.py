"""Demo de la sala de espera con capacidad 1 (T122).

Uso:  docker compose exec api python scripts/demo_waiting_room.py
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _demo import call, create_demo_match, database_url, token  # noqa: E402


def states(match: str, fans: list[str], urls: dict[str, str]) -> None:
    for f in fans:
        body = call("GET", urls[f], token(f)).body
        extra = f"posición {body['position']}" if body["state"] == "WAITING" else ""
        reason = body.get("ended_reason") or ""
        print(f"   {f}: {body['state']} {extra}{reason}")


def main() -> None:
    match = create_demo_match(capacity=5)
    import psycopg

    with psycopg.connect(database_url(), autocommit=True) as conn:
        conn.execute("UPDATE waiting_rooms SET capacity = 1 WHERE match_id = %s", (match,))
    print(f"Partido de demo {match}: capacidad bajada a 1 con un UPDATE, sin redesplegar")
    fans = ["ana", "beto", "carla", "dario"]
    urls = {}
    for f in fans:
        reply = call("POST", f"/v1/matches/{match}/turns", token(f))
        urls[f] = reply.headers["Location"]
        print(
            f"   {f} ingresa: HTTP {reply.status}, Retry-After {reply.headers.get('Retry-After')}"
        )
    time.sleep(2)
    print("\nTras un ciclo de admisión:")
    states(match, fans, urls)

    seat = {"seats": [{"zone": "Tribuna", "row": "A", "number": 1}]}
    denied = call("POST", f"/v1/matches/{match}/reservations", token("beto"), seat)
    print(f"\nbeto intenta apartar mientras espera: HTTP {denied.status} {denied.body['type']}")

    held = call("POST", f"/v1/matches/{match}/reservations", token("ana"), seat)
    rid = held.body["reservation_id"]
    print(f"ana aparta: HTTP {held.status}; compra con tok_approve…")
    call(
        "POST", f"/v1/reservations/{rid}/purchases", token("ana"), {"payment_token": "tok_approve"}
    )
    time.sleep(4)
    print("\nTras la compra de ana (su turno termina y se libera el lugar):")
    states(match, fans, urls)


if __name__ == "__main__":
    main()
