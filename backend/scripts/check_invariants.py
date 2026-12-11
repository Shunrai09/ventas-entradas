"""Verifica los invariantes durante y después de la carga (T124).

- Durante la carga (--sample-seconds N): muestrea cada 100 ms el máximo de accesos vigentes por
  sala y lo compara con la capacidad.
- Al final: ningún asiento con dos entradas, admitidos ≤ capacidad y ninguna compra PENDING con la
  reserva vencida hace más de --grace-seconds (el ticker la vence en el ciclo siguiente).

Uso:  docker compose exec api python scripts/check_invariants.py [--sample-seconds 60]
Sale con código 1 si algún invariante falla.
"""

from __future__ import annotations

import argparse
import os
import sys
import time

import psycopg

LIVE_ACCESS_SQL = """
    SELECT w.match_id, w.capacity, count(t.id) AS live
    FROM waiting_rooms w
    LEFT JOIN turns t ON t.match_id = w.match_id AND t.state = 'ADMITTED'
    LEFT JOIN reservations r ON r.id = t.reservation_id
    WHERE t.id IS NULL OR (
        (r.id IS NULL AND t.access_expires_at > now())
        OR (r.status = 'ACTIVE' AND r.expires_at > now())
    )
    GROUP BY w.match_id, w.capacity
"""


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--sample-seconds", type=float, default=0)
    parser.add_argument("--grace-seconds", type=int, default=5)
    args = parser.parse_args()
    url = os.environ.get("DATABASE_URL", "postgresql://ventas:ventas_dev@localhost:5433/ventas")
    failures: list[str] = []
    max_seen: dict[str, tuple[int, int]] = {}
    with psycopg.connect(url, autocommit=True) as conn:
        deadline = time.monotonic() + args.sample_seconds
        samples = 0
        while True:
            for match_id, capacity, live in conn.execute(LIVE_ACCESS_SQL).fetchall():
                prev = max_seen.get(str(match_id), (0, capacity))[0]
                max_seen[str(match_id)] = (max(prev, live), capacity)
            samples += 1
            if time.monotonic() >= deadline:
                break
            time.sleep(0.1)
        for match_id, (seen, capacity) in max_seen.items():
            print(f"Sala {match_id}: máximo de accesos vigentes {seen} / capacidad {capacity}")
            if seen > capacity:
                failures.append(f"La sala {match_id} superó la capacidad ({seen} > {capacity})")
        dup = conn.execute(
            "SELECT count(*) FROM (SELECT 1 FROM tickets GROUP BY match_id, seat_id"
            " HAVING count(*) > 1) d"
        ).fetchone()
        print(f"Asientos con más de una entrada: {dup[0] if dup else 0}")
        if dup and dup[0]:
            failures.append("Hay asientos con más de una entrada")
        stale = conn.execute(
            "SELECT count(*) FROM purchases p JOIN reservations r ON r.id = p.reservation_id"
            " WHERE p.status = 'PENDING' AND r.expires_at <= now() - make_interval(secs => %s)",
            (args.grace_seconds,),
        ).fetchone()
        print(f"Compras PENDING con la reserva vencida: {stale[0] if stale else 0}")
        if stale and stale[0]:
            failures.append("Hay compras PENDING con la reserva vencida")
        print(f"Muestras tomadas: {samples}")
    for f in failures:
        print(f"FALLA: {f}")
    print("Invariantes OK" if not failures else "Invariantes con fallas")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
