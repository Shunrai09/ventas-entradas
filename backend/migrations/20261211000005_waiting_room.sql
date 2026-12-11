-- Sala de espera virtual: salas por partido y turnos (data-model.md, Principio IX).

-- migrate:up
-- Orden de llegada global (research R3).
CREATE SEQUENCE turn_queue_number_seq AS bigint NO CYCLE;

CREATE TABLE waiting_rooms (
    match_id           uuid PRIMARY KEY REFERENCES matches (id),
    -- Se cambian por partido con un UPDATE, sin tocar código (Principio IX).
    capacity           integer NOT NULL CHECK (capacity > 0),
    access_ttl_seconds integer NOT NULL CHECK (access_ttl_seconds > 0),
    -- Mayor queue_number admitido: la posición es max(1, queue_number - admitted_watermark).
    admitted_watermark bigint NOT NULL DEFAULT 0 CHECK (admitted_watermark >= 0),
    updated_at         timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE turns (
    id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    match_id          uuid NOT NULL REFERENCES waiting_rooms (match_id),
    -- sub del JWT (identificador opaco).
    user_id           text NOT NULL,
    queue_number      bigint NOT NULL UNIQUE DEFAULT nextval('turn_queue_number_seq'),
    state             text NOT NULL DEFAULT 'WAITING'
                      CHECK (state IN ('WAITING', 'ADMITTED', 'ENDED')),
    joined_at         timestamptz NOT NULL DEFAULT now(),
    admitted_at       timestamptz,
    access_expires_at timestamptz,
    -- El turno apunta a la reserva; la reserva no conoce a la sala (Principio IX).
    reservation_id    uuid UNIQUE REFERENCES reservations (id),
    ended_at          timestamptz,
    ended_reason      text
                      CHECK (ended_reason IN ('ACCESS_EXPIRED', 'PURCHASED', 'RESERVATION_EXPIRED')),
    CONSTRAINT turns_access_ck CHECK (access_expires_at > admitted_at),
    CONSTRAINT turns_state_ck CHECK (
        (state = 'WAITING' AND admitted_at IS NULL AND access_expires_at IS NULL
            AND reservation_id IS NULL AND ended_at IS NULL AND ended_reason IS NULL)
        OR (state = 'ADMITTED' AND admitted_at IS NOT NULL AND access_expires_at IS NOT NULL
            AND ended_at IS NULL AND ended_reason IS NULL)
        OR (state = 'ENDED' AND admitted_at IS NOT NULL AND ended_at IS NOT NULL
            AND ended_reason IS NOT NULL)
    )
);

ALTER SEQUENCE turn_queue_number_seq OWNED BY turns.queue_number;

-- Un turno vigente por aficionado y partido (FR-032); también busca el turno vigente al ingresar y
-- al apartar.
CREATE UNIQUE INDEX turns_one_current_uq
    ON turns (match_id, user_id) WHERE state IN ('WAITING', 'ADMITTED');
-- La admisión toma los primeros en espera por orden de llegada; el administrador pagina por número.
CREATE INDEX turns_waiting_ix ON turns (match_id, queue_number) WHERE state = 'WAITING';
-- La admisión termina y cuenta los admitidos.
CREATE INDEX turns_admitted_ix ON turns (match_id) WHERE state = 'ADMITTED';

-- migrate:down
DROP TABLE turns;
DROP TABLE waiting_rooms;
DROP SEQUENCE IF EXISTS turn_queue_number_seq;
