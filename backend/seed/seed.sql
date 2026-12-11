-- Datos iniciales (idempotentes): un partido con tres zonas, 40 000 asientos y su sala de espera.
-- Variables de psql (las pasa el servicio migrate de docker-compose.yml):
--   :room_capacity  capacidad de la sala nueva (WAITING_ROOM_DEFAULT_CAPACITY)
--   :access_ttl     vigencia del acceso en segundos (WAITING_ROOM_ACCESS_TTL_SECONDS)
-- Si la sala ya existe, no se toca: su capacidad se cambia con un UPDATE (Principio IX).

\set ON_ERROR_STOP on

BEGIN;

INSERT INTO matches (id, name, venue, starts_at)
VALUES ('11111111-1111-4111-8111-111111111111', 'Final del Mundial', 'Estadio Central',
        '2026-07-19 19:00:00+00')
ON CONFLICT DO NOTHING;

-- Tres zonas con identificadores fijos: Tribuna (40 filas), Preferencia (56) y General (64), con
-- 250 asientos por fila. En total, 160 filas x 250 = 40 000 asientos.
INSERT INTO zones (id, match_id, name, price)
VALUES ('22222222-2222-4222-8222-000000000001', '11111111-1111-4111-8111-111111111111', 'Tribuna', 250.00),
       ('22222222-2222-4222-8222-000000000002', '11111111-1111-4111-8111-111111111111', 'Preferencia', 150.00),
       ('22222222-2222-4222-8222-000000000003', '11111111-1111-4111-8111-111111111111', 'General', 80.00)
ON CONFLICT DO NOTHING;

-- Filas A..Z, luego AA..AZ, BA..BZ, etc.; números de 1 a 250.
INSERT INTO seats (match_id, zone_id, row_label, seat_number)
SELECT z.match_id,
       z.id,
       CASE WHEN r <= 26 THEN chr(64 + r)
            ELSE chr(64 + (r - 1) / 26) || chr(65 + (r - 1) % 26) END,
       n
FROM (VALUES ('22222222-2222-4222-8222-000000000001'::uuid, 40),
             ('22222222-2222-4222-8222-000000000002'::uuid, 56),
             ('22222222-2222-4222-8222-000000000003'::uuid, 64)) AS zr (zone_id, row_count)
JOIN zones z ON z.id = zr.zone_id
CROSS JOIN LATERAL generate_series(1, zr.row_count) AS r
CROSS JOIN generate_series(1, 250) AS n
ORDER BY z.id, r, n
ON CONFLICT DO NOTHING;

INSERT INTO waiting_rooms (match_id, capacity, access_ttl_seconds)
VALUES ('11111111-1111-4111-8111-111111111111', :room_capacity, :access_ttl)
ON CONFLICT DO NOTHING;

COMMIT;
