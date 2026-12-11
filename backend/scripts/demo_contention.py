"""Demo de SC-001: 1 000 aficionados admitidos piden el mismo asiento a la vez (T121).

Uso:  docker compose exec api python scripts/demo_contention.py [--fans 1000]
"""

from __future__ import annotations

import argparse
import sys
import threading
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _demo import call, create_demo_match, database_url, token  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--fans", type=int, default=1000)
    args = parser.parse_args()
    n = args.fans
    match = create_demo_match(capacity=n)
    fans = [f"contienda-{i}" for i in range(n)]
    tokens = [token(f) for f in fans]
    print(f"Partido de demo {match}; {n} aficionados ingresan a la sala…")
    for tok in tokens:
        call("POST", f"/v1/matches/{match}/turns", tok)
    time.sleep(3)  # el ticker admite a todos (capacidad = n)

    barrier = threading.Barrier(n)
    codes: list[int] = [0] * n
    seat = {"seats": [{"zone": "Tribuna", "row": "A", "number": 1}]}

    def worker(i: int) -> None:
        barrier.wait()
        codes[i] = call("POST", f"/v1/matches/{match}/reservations", tokens[i], seat).status

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(n)]
    started = time.monotonic()
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    elapsed = time.monotonic() - started
    summary = Counter(codes)
    print(f"\nResultados en {elapsed:.1f} s: {dict(summary)}")

    import psycopg

    with psycopg.connect(database_url()) as conn:
        row = conn.execute(
            "SELECT s.status, r.user_id, (SELECT count(*) FROM reservation_seats rs"
            " WHERE rs.seat_id = s.id) AS holds"
            " FROM seats s JOIN zones z ON z.id = s.zone_id"
            " LEFT JOIN reservations r ON r.id = s.reservation_id"
            " WHERE s.match_id = %s AND z.name = 'Tribuna' AND s.row_label = 'A'"
            " AND s.seat_number = 1",
            (match,),
        ).fetchone()
    print(f"Asiento Tribuna A-1 en la base: estado {row[0]}, dueño {row[1]}, reservas {row[2]}")
    ok = summary.get(201) == 1 and summary.get(409) == n - 1
    print("SC-001 cumplido" if ok else "SC-001 NO cumplido")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
