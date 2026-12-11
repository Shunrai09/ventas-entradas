"""Datos de prueba directo en la base: partidos, asientos, entradas y vencimientos."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

import psycopg
from psycopg.rows import dict_row

DEFAULT_ZONES: dict[str, tuple[str, int, int]] = {
    # zona: (precio, filas, asientos por fila)
    "Tribuna": ("250.00", 2, 10),
    "General": ("80.00", 2, 10),
}


@dataclass
class Match:
    id: uuid.UUID
    zones: dict[str, uuid.UUID] = field(default_factory=dict)


def connect(url: str) -> psycopg.Connection[dict[str, Any]]:
    return psycopg.connect(url, autocommit=True, row_factory=dict_row)


def row_label(i: int) -> str:
    return chr(65 + i) if i < 26 else chr(64 + i // 26) + chr(65 + i % 26)


def create_match(
    db: psycopg.Connection[Any],
    zones: dict[str, tuple[str, int, int]] | None = None,
    *,
    room_capacity: int | None = None,
    access_ttl_seconds: int | None = None,
) -> Match:
    """Partido con zonas y asientos. Si se indica room_capacity, crea también la sala."""
    match = Match(id=uuid.uuid4())
    db.execute(
        "INSERT INTO matches (id, name, venue, starts_at) VALUES (%s, 'Prueba', 'Estadio', now())",
        (match.id,),
    )
    for name, (price, rows, per_row) in (zones or DEFAULT_ZONES).items():
        zone_id = uuid.uuid4()
        match.zones[name] = zone_id
        db.execute(
            "INSERT INTO zones (id, match_id, name, price) VALUES (%s, %s, %s, %s)",
            (zone_id, match.id, name, Decimal(price)),
        )
        db.execute(
            """
            INSERT INTO seats (match_id, zone_id, row_label, seat_number)
            SELECT %s, %s, (%s::text[])[r], n
            FROM generate_series(1, %s) AS r, generate_series(1, %s) AS n
            ORDER BY r, n
            """,
            (match.id, zone_id, [row_label(i) for i in range(rows)], rows, per_row),
        )
    if room_capacity is not None:
        db.execute(
            """
            INSERT INTO waiting_rooms (match_id, capacity, access_ttl_seconds)
            VALUES (%s, %s, %s)
            """,
            (match.id, room_capacity, access_ttl_seconds or 120),
        )
    return match


def seat(zone: str = "Tribuna", row: str = "A", number: int = 1) -> dict[str, Any]:
    return {"zone": zone, "row": row, "number": number}


def seat_row(
    db: psycopg.Connection[Any], match_id: uuid.UUID, zone: str, row: str, number: int
) -> dict[str, Any]:
    found = db.execute(
        """
        SELECT s.* FROM seats s JOIN zones z ON z.id = s.zone_id
        WHERE s.match_id = %s AND z.name = %s AND s.row_label = %s AND s.seat_number = %s
        """,
        (match_id, zone, row, number),
    ).fetchone()
    assert found is not None
    return dict(found)


def give_tickets(
    db: psycopg.Connection[Any], match: Match, user_id: str, count: int, zone: str = "General"
) -> None:
    """Entradas ya compradas: reserva CONFIRMED, compra CONFIRMED, asientos SOLD y tickets."""
    reservation_id = uuid.uuid4()
    purchase_id = uuid.uuid4()
    db.execute(
        """
        INSERT INTO reservations (id, match_id, user_id, status, created_at, expires_at,
                                  confirmed_at)
        VALUES (%s, %s, %s, 'CONFIRMED', now() - interval '1 hour',
                now() - interval '55 minutes', now() - interval '58 minutes')
        """,
        (reservation_id, match.id, user_id),
    )
    seats = db.execute(
        """
        SELECT s.id, z.price FROM seats s JOIN zones z ON z.id = s.zone_id
        WHERE s.match_id = %s AND z.name = %s AND s.status = 'AVAILABLE'
        ORDER BY s.id DESC LIMIT %s
        """,
        (match.id, zone, count),
    ).fetchall()
    for s in seats:
        db.execute(
            "INSERT INTO reservation_seats (reservation_id, seat_id, price) VALUES (%s, %s, %s)",
            (reservation_id, s["id"], s["price"]),
        )
        db.execute(
            "UPDATE seats SET status = 'SOLD', reservation_id = %s WHERE id = %s",
            (reservation_id, s["id"]),
        )
    db.execute(
        """
        INSERT INTO purchases (id, reservation_id, user_id, amount, payment_token, status,
                               payment_attempted, finalized_at)
        VALUES (%s, %s, %s, 0, 'tok_approve', 'CONFIRMED', true, now())
        """,
        (purchase_id, reservation_id, user_id),
    )
    for s in seats:
        db.execute(
            """
            INSERT INTO tickets (match_id, seat_id, user_id, purchase_id)
            VALUES (%s, %s, %s, %s)
            """,
            (match.id, s["id"], user_id, purchase_id),
        )


def expire_reservation(db: psycopg.Connection[Any], reservation_id: uuid.UUID | str) -> None:
    """Mueve el vencimiento al pasado en la base (sin sleep ni reloj simulado)."""
    db.execute(
        """
        UPDATE reservations
        SET created_at = now() - interval '301 seconds', expires_at = now() - interval '1 second'
        WHERE id = %s
        """,
        (reservation_id,),
    )
    db.execute(
        """
        UPDATE seats SET hold_expires_at = now() - interval '1 second'
        WHERE reservation_id = %s AND status = 'HELD'
        """,
        (reservation_id,),
    )


def expire_access(db: psycopg.Connection[Any], turn_id: uuid.UUID | str) -> None:
    db.execute(
        """
        UPDATE turns
        SET admitted_at = now() - interval '200 seconds',
            access_expires_at = now() - interval '1 second'
        WHERE id = %s
        """,
        (turn_id,),
    )


def count(db: psycopg.Connection[Any], table: str, where: str = "true", *params: Any) -> int:
    row = db.execute(
        f"SELECT count(*) AS n FROM {table} WHERE {where}",  # noqa: S608 - solo pruebas
        params,
    ).fetchone()
    assert row is not None
    return int(row["n"])


def one(db: psycopg.Connection[Any], sql: str, *params: Any) -> dict[str, Any]:
    row = db.execute(sql, params).fetchone()  # type: ignore[call-overload]
    assert row is not None
    return dict(row)
