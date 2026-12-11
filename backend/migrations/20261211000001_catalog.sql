-- Catálogo: partidos y zonas con precio (data-model.md). Datos iniciales; administrar el
-- catálogo queda fuera de alcance.

-- migrate:up
CREATE TABLE matches (
    id        uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name      text NOT NULL,
    venue     text NOT NULL,
    starts_at timestamptz NOT NULL
);

CREATE TABLE zones (
    id       uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    match_id uuid NOT NULL REFERENCES matches (id),
    name     text NOT NULL,
    price    numeric(12, 2) NOT NULL CHECK (price >= 0),
    -- Resuelve la zona por nombre al apartar (FR-001).
    CONSTRAINT zones_match_name_uq UNIQUE (match_id, name),
    -- Destino de la FK compuesta de seats: un asiento solo puede estar en una zona de su partido.
    CONSTRAINT zones_id_match_uq UNIQUE (id, match_id)
);

-- migrate:down
DROP TABLE zones;
DROP TABLE matches;
