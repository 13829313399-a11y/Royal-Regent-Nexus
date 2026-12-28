-- PostgreSQL 16. Run after pack_schema.py and before a large clock import.
-- Limit the pending GIN list on this index only. No table or row is rewritten.
BEGIN;
SET LOCAL lock_timeout = '300ms';
SET LOCAL statement_timeout = '2s';
DO $tune$
BEGIN
    IF NOT pg_try_advisory_xact_lock(531603704)
       OR NOT pg_try_advisory_xact_lock(531603705)
       OR NOT pg_try_advisory_xact_lock(531603706) THEN
        RAISE EXCEPTION '3D storage maintenance already active';
    END IF;
    IF NOT EXISTS (
        SELECT 1
          FROM pg_index x
          JOIN pg_class i ON i.oid = x.indexrelid
          JOIN pg_am a ON i.relam = a.oid
         WHERE x.indexrelid = 'public.ix_3d_pack_ids'::regclass
           AND x.indrelid = 'public.three_d_printing_telemetry_packs'::regclass
           AND obj_description(x.indrelid, 'pg_class') = 'rr-three-d-packs-v1'
           AND x.indisvalid AND x.indisready AND a.amname = 'gin'
           AND x.indnatts = 1 AND pg_get_indexdef(i.oid, 1, true) = 'ids'
           AND (i.reloptions IS NULL OR i.reloptions = ARRAY['gin_pending_list_limit=128'])
    ) THEN
        RAISE EXCEPTION 'Unexpected 3D ID index or configuration';
    END IF;
    ALTER INDEX public.ix_3d_pack_ids SET (gin_pending_list_limit = 128);
END
$tune$;
COMMIT;
