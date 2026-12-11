"""Demo del recorrido completo contra la API de compose (T120).

Ingreso → admisión → apartado → pago rechazado → pago aprobado → consulta.
Uso:  docker compose exec api python scripts/demo_flow.py
"""

from __future__ import annotations

import random
import sys
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _demo import SEED_MATCH_ID, call, token  # noqa: E402


def wait_for(path: str, tok: str, field: str, values: set[str], seconds: float = 30) -> dict:  # type: ignore[type-arg]
    deadline = time.monotonic() + seconds
    while True:
        reply = call("GET", path, tok)
        if reply.body.get(field) in values or time.monotonic() > deadline:
            return reply.body  # type: ignore[no-any-return]
        time.sleep(0.5)


def main() -> None:
    fan = f"fan-demo-{uuid.uuid4().hex[:6]}"
    tok = token(fan)
    match = SEED_MATCH_ID
    print(f"Aficionado {fan}, partido {match}")

    joined = call("POST", f"/v1/matches/{match}/turns", tok).show("1. Ingresar a la sala")
    turn_url = joined.headers["Location"]
    turn = wait_for(turn_url, tok, "state", {"ADMITTED"})
    print(f"\n== 2. Turno: {turn['state']}, acceso hasta {turn['access_expires_at']}")

    row = random.choice("ABCDEFGHIJ")  # noqa: S311 - demo
    first = random.randint(1, 240)  # noqa: S311 - demo
    seats = [{"zone": "General", "row": row, "number": n} for n in (first, first + 1)]
    held = call("POST", f"/v1/matches/{match}/reservations", tok, {"seats": seats}).show(
        "3. Apartar 2 asientos"
    )
    if held.status != 201:
        print("No se pudo apartar (asientos tomados); vuelva a correr la demo.")
        return
    rid = held.body["reservation_id"]

    declined = call(
        "POST", f"/v1/reservations/{rid}/purchases", tok, {"payment_token": "tok_decline"}
    ).show("4. Comprar con tok_decline")
    status = wait_for(declined.headers["Location"], tok, "status", {"REJECTED"})
    print(f"   Compra: {status['status']} ({status['status_reason']})")
    print(f"   Reserva: {call('GET', f'/v1/reservations/{rid}', tok).body['status']}")

    approved = call(
        "POST", f"/v1/reservations/{rid}/purchases", tok, {"payment_token": "tok_approve"}
    ).show("5. Comprar con tok_approve")
    if approved.status != 202:
        print("La compra anterior sigue en curso; ¿está corriendo payments-consumer?")
        return
    final = wait_for(approved.headers["Location"], tok, "status", {"CONFIRMED", "EXPIRED"})
    print(f"   Compra: {final['status']}, reembolso {final['refund_status']}")
    call("GET", f"/v1/reservations/{rid}", tok).show("6. Estado final de la reserva")
    call("GET", turn_url, tok).show("7. Estado final del turno")


if __name__ == "__main__":
    main()
