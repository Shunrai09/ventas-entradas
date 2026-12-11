-- Compras y entradas (data-model.md, Principios I y III).

-- migrate:up
CREATE TABLE purchases (
    id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    reservation_id    uuid NOT NULL REFERENCES reservations (id),
    user_id           text NOT NULL,
    amount            numeric(12, 2) NOT NULL CHECK (amount >= 0),
    -- Dato de pago simulado: nunca se devuelve ni se registra en logs.
    payment_token     text NOT NULL,
    status            text NOT NULL DEFAULT 'PENDING'
                      CHECK (status IN ('PENDING', 'CONFIRMED', 'REJECTED', 'EXPIRED')),
    status_reason     text,
    payment_attempted boolean NOT NULL DEFAULT false,
    payment_reference text,
    refund_status     text NOT NULL DEFAULT 'NOT_REQUIRED'
                      CHECK (refund_status IN ('NOT_REQUIRED', 'PENDING', 'REFUNDED')),
    created_at        timestamptz NOT NULL DEFAULT now(),
    finalized_at      timestamptz,
    CONSTRAINT purchases_final_ck CHECK ((status = 'PENDING') = (finalized_at IS NULL))
);

-- Como máximo una compra no rechazada por reserva, aunque se confirme desde dos pestañas (FR-011).
CREATE UNIQUE INDEX purchases_one_open_uq ON purchases (reservation_id) WHERE status <> 'REJECTED';
-- Listado del aficionado.
CREATE INDEX purchases_user_created_ix ON purchases (user_id, created_at DESC, id DESC);
-- Compras de una reserva y listado del administrador por partido (une con reservations).
CREATE INDEX purchases_reservation_ix ON purchases (reservation_id);
-- El ticker vence las compras pendientes cuya reserva venció (FR-017).
CREATE INDEX purchases_pending_ix ON purchases (created_at) WHERE status = 'PENDING';

CREATE TABLE tickets (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    match_id    uuid NOT NULL REFERENCES matches (id),
    seat_id     bigint NOT NULL REFERENCES seats (id),
    user_id     text NOT NULL,
    purchase_id uuid NOT NULL REFERENCES purchases (id),
    created_at  timestamptz NOT NULL DEFAULT now(),
    -- Cero sobreventa en la base, aunque falle cualquier otra capa (Principio I, FR-007).
    CONSTRAINT tickets_seat_uq UNIQUE (match_id, seat_id)
);

-- Tope de 4 entradas por aficionado y partido, al apartar y al ingresar a la sala (FR-006, FR-032).
CREATE INDEX tickets_user_match_ix ON tickets (user_id, match_id);

-- migrate:down
DROP TABLE tickets;
DROP TABLE purchases;
