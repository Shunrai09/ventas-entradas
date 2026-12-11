-- Reservas, asientos y asientos de cada reserva (data-model.md, Principios I y II).

-- migrate:up
CREATE TABLE reservations (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    match_id     uuid NOT NULL REFERENCES matches (id),
    user_id      text NOT NULL,
    status       text NOT NULL
                 CHECK (status IN ('ACTIVE', 'CONFIRMED', 'EXPIRED', 'CANCELLED')),
    created_at   timestamptz NOT NULL DEFAULT now(),
    -- now() + 300 s en el mismo INSERT (FR-003).
    expires_at   timestamptz NOT NULL,
    confirmed_at timestamptz,
    expired_at   timestamptz,
    CONSTRAINT reservations_expiry_ck CHECK (expires_at > created_at),
    CONSTRAINT reservations_confirmed_ck CHECK ((status = 'CONFIRMED') = (confirmed_at IS NOT NULL)),
    CONSTRAINT reservations_expired_ck CHECK (expired_at IS NULL OR status = 'EXPIRED')
);

-- Una reserva activa por aficionado y partido (FR-006).
CREATE UNIQUE INDEX reservations_one_active_uq
    ON reservations (user_id, match_id) WHERE status = 'ACTIVE';
-- El ticker persiste los vencimientos (US4).
CREATE INDEX reservations_active_expiry_ix
    ON reservations (expires_at) WHERE status = 'ACTIVE';
-- Listados por cursor del administrador (por partido) y del aficionado (FR-020, FR-021).
CREATE INDEX reservations_match_created_ix ON reservations (match_id, created_at DESC, id DESC);
CREATE INDEX reservations_user_created_ix ON reservations (user_id, created_at DESC, id DESC);

CREATE TABLE seats (
    -- bigint de identidad: orden determinista de bloqueo (Principio I).
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    match_id        uuid NOT NULL REFERENCES matches (id),
    zone_id         uuid NOT NULL,
    row_label       text NOT NULL,
    seat_number     integer NOT NULL CHECK (seat_number > 0),
    status          text NOT NULL DEFAULT 'AVAILABLE'
                    CHECK (status IN ('AVAILABLE', 'HELD', 'SOLD')),
    reservation_id  uuid REFERENCES reservations (id),
    -- Copia de reservations.expires_at: la disponibilidad se evalúa sin unir con reservations.
    hold_expires_at timestamptz,
    CONSTRAINT seats_zone_fk FOREIGN KEY (zone_id, match_id) REFERENCES zones (id, match_id),
    -- Resuelve los asientos pedidos por zona, fila y número (FR-001).
    CONSTRAINT seats_position_uq UNIQUE (match_id, zone_id, row_label, seat_number),
    CONSTRAINT seats_state_ck CHECK (
        (status = 'AVAILABLE' AND reservation_id IS NULL AND hold_expires_at IS NULL)
        OR (status = 'HELD' AND reservation_id IS NOT NULL AND hold_expires_at IS NOT NULL)
        OR (status = 'SOLD' AND reservation_id IS NOT NULL AND hold_expires_at IS NULL)
    )
);

-- El ticker encuentra los apartados vencidos para devolverlos a AVAILABLE (US4).
CREATE INDEX seats_held_expiry_ix ON seats (hold_expires_at) WHERE status = 'HELD';
-- Confirmar y liberar actúan sobre los asientos de una reserva.
CREATE INDEX seats_reservation_ix ON seats (reservation_id) WHERE reservation_id IS NOT NULL;

CREATE TABLE reservation_seats (
    reservation_id uuid NOT NULL REFERENCES reservations (id),
    seat_id        bigint NOT NULL REFERENCES seats (id),
    -- Precio de la zona al apartar; la suma es el monto de la compra.
    price          numeric(12, 2) NOT NULL CHECK (price >= 0),
    PRIMARY KEY (reservation_id, seat_id)
);

-- migrate:down
DROP TABLE reservation_seats;
DROP TABLE seats;
DROP TABLE reservations;
