-- One bounded, repeatable-read transaction. Caller supplies the factory's
-- machine number and exact half-open UTC interval; repeat safely after restart.
-- No joins to production records, movements, audits or command evidence.
WITH source AS MATERIALIZED (
    SELECT id, factory_id, machine_no, observed_at, received_at, state, payload_digest
    FROM three_d_printing_telemetry_ticks
    WHERE factory_id = 'huakang-a' AND machine_no = :machine
      AND observed_at >= :lo AND observed_at < :hi
      AND id ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
      AND octet_length(payload_digest) = 32
      AND state IN ('RUNNING','IDLE','FINISH','PAUSE','PREPARE')
), numbered AS (
    SELECT *, (row_number() OVER (
        PARTITION BY factory_id, machine_no, state, left(observed_at,13)
        ORDER BY observed_at, received_at, id
    ) - 1) / 2048 AS piece
    FROM source
), grouped AS (
    SELECT factory_id, machine_no, state, left(observed_at, 13) AS hour_at,
           max(received_at) AS last_received,
           array_agg(CAST(id AS uuid) ORDER BY observed_at,received_at,id) AS ids,
           array_agg(CAST(observed_at AS text) ORDER BY observed_at,received_at,id) AS observed,
           array_agg(CAST(received_at AS text) ORDER BY observed_at,received_at,id) AS received,
           string_agg(payload_digest, CAST('' AS bytea) ORDER BY observed_at,received_at,id) AS body
    FROM numbered GROUP BY factory_id, machine_no, state, left(observed_at,13), piece
), inserted AS (
    INSERT INTO three_d_printing_telemetry_packs
        (factory_id, printer_id, machine_no, session_id, first_seq, last_seq, state, kind,
         hour_at, last_received, ids, observed, received, body, checksum)
    SELECT factory_id, '', machine_no, '', 0, 0, state, 'clock', hour_at, last_received,
           ids, observed, received, body,
           sha256(convert_to('["huakang-a","",' || machine_no || ',"",0,0,' || to_json(state)
               || ',"clock",' || to_json(hour_at) || ',' || to_json(last_received)
               || ',' || array_to_json(ids) || ',' || array_to_json(observed)
               || ',' || array_to_json(received) || ']', 'UTF8') || body)
    FROM grouped
    RETURNING *
), decoded AS MATERIALIZED (
    SELECT CAST(f.id AS text) AS id, p.factory_id, p.machine_no, f.obs, f.arrival, p.state,
           substring(p.body FROM CAST(32 * (f.pos - 1) + 1 AS integer) FOR 32) AS digest
    FROM inserted p
    CROSS JOIN LATERAL unnest(p.ids,p.observed,p.received) WITH ORDINALITY AS f(id,obs,arrival,pos)
), differences AS (
    (SELECT * FROM source EXCEPT ALL SELECT * FROM decoded)
    UNION ALL
    (SELECT * FROM decoded EXCEPT ALL SELECT * FROM source)
)
SELECT (SELECT COUNT(*) FROM source), (SELECT COUNT(*) FROM differences),
       (SELECT array_agg(id) FROM inserted)
