-- Claves de idempotencia y outbox (Principio III).

-- migrate:up
CREATE TABLE idempotency_keys (
    user_id             text NOT NULL,
    key                 text NOT NULL CHECK (length(key) BETWEEN 8 AND 128),
    operation           text NOT NULL,
    request_fingerprint text NOT NULL,
    -- 0 mientras la transacción que la insertó no termina; se reemplaza antes del commit.
    response_status     smallint NOT NULL,
    response_location   text,
    response_body       jsonb NOT NULL,
    created_at          timestamptz NOT NULL DEFAULT now(),
    expires_at          timestamptz NOT NULL DEFAULT now() + interval '24 hours',
    -- La clave solo vale para su dueño.
    PRIMARY KEY (user_id, key)
);

-- El ticker borra las claves vencidas.
CREATE INDEX idempotency_keys_expiry_ix ON idempotency_keys (expires_at);

CREATE TABLE outbox (
    id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    event_id       uuid NOT NULL UNIQUE DEFAULT gen_random_uuid(),
    event_type     text NOT NULL CHECK (event_type IN ('purchase.requested', 'refund.requested')),
    aggregate_id   uuid NOT NULL,
    -- Sin datos de pago (contracts/queue-events.md).
    payload        jsonb NOT NULL,
    correlation_id text NOT NULL,
    created_at     timestamptz NOT NULL DEFAULT now(),
    claimed_until  timestamptz,
    sent_at        timestamptz
);

-- El relé reclama los pendientes en orden y mide el atraso (OutboxOldestAgeSeconds).
CREATE INDEX outbox_pending_ix ON outbox (id) WHERE sent_at IS NULL;

-- migrate:down
DROP TABLE outbox;
DROP TABLE idempotency_keys;
