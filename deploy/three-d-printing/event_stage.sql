-- Only empty shadow tables are created. The public event table remains authoritative.
CREATE SCHEMA rr3d_stage;
CREATE TABLE rr3d_stage.progress (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    phase text NOT NULL DEFAULT 'pins',
    started text NOT NULL DEFAULT to_char((now() AT TIME ZONE 'UTC') - interval '1 day',
                                        'YYYY-MM-DD"T"HH24:MI:SS.MS"+00:00"'),
    cutoff text NOT NULL DEFAULT to_char((now() AT TIME ZONE 'UTC') - interval '7 days',
                                       'YYYY-MM-DD"T"HH24:MI:SS.MS"+00:00"'),
    source_oid oid NOT NULL, source_file oid NOT NULL,
    total_pages bigint NOT NULL, audit_pages bigint NOT NULL,
    cursor_page bigint NOT NULL DEFAULT 0, cold bigint NOT NULL DEFAULT 0,
    hot bigint NOT NULL DEFAULT 0, batches bigint NOT NULL DEFAULT 0,
    last_block bigint NOT NULL DEFAULT 0, receipt bytea NOT NULL DEFAULT ''::bytea
);
CREATE TABLE rr3d_stage.pins (id text PRIMARY KEY);
CREATE TABLE rr3d_stage.delta (id text PRIMARY KEY, revision bigint NOT NULL DEFAULT 1);
CREATE FUNCTION rr3d_stage.changed() RETURNS trigger
LANGUAGE plpgsql SET search_path=pg_catalog AS $$
BEGIN
    IF TG_OP='DELETE' OR (TG_OP='UPDATE' AND OLD.id<>NEW.id) THEN
        INSERT INTO rr3d_stage.delta(id) VALUES (OLD.id)
        ON CONFLICT(id) DO UPDATE SET revision=rr3d_stage.delta.revision+1;
    END IF;
    IF TG_OP<>'DELETE' THEN
        INSERT INTO rr3d_stage.delta(id) VALUES (NEW.id)
        ON CONFLICT(id) DO UPDATE SET revision=rr3d_stage.delta.revision+1;
    END IF;
    RETURN NULL;
END $$;

CREATE TABLE rr3d_stage.three_d_printing_printer_state_events
  (LIKE public.three_d_printing_printer_state_events INCLUDING ALL EXCLUDING INDEXES);

CREATE TABLE rr3d_stage.three_d_printing_event_blocks (
    id bigserial PRIMARY KEY, factory_id varchar(64) NOT NULL,
    connector_instance_id varchar(96) NOT NULL, printer_id varchar(96) NOT NULL,
    machine_no integer NOT NULL, session_id varchar(96) NOT NULL,
    state varchar(32) NOT NULL, hour_at varchar(13) NOT NULL,
    last_received varchar(32) NOT NULL,
    ids uuid[] NOT NULL, seqs bigint[] NOT NULL, observed text[] NOT NULL, received text[] NOT NULL,
    plain_size integer NOT NULL, body bytea NOT NULL, checksum bytea NOT NULL,
    CONSTRAINT ck_3d_block_bounds CHECK (
       factory_id='huakang-a' AND state IN ('IDLE','FINISH','PAUSE','RUNNING','PREPARE')
       AND cardinality(ids) BETWEEN 1 AND 2048 AND cardinality(ids)=cardinality(seqs)
       AND cardinality(ids)=cardinality(observed) AND cardinality(ids)=cardinality(received)
       AND octet_length(checksum)=32 AND plain_size BETWEEN 1 AND 4194304),
    CONSTRAINT fk_3d_block_printer FOREIGN KEY(printer_id,factory_id)
       REFERENCES public.three_d_printing_printers(id,factory_id) ON DELETE RESTRICT,
    CONSTRAINT fk_3d_block_connector FOREIGN KEY(connector_instance_id,factory_id)
       REFERENCES public.three_d_printing_connector_instances(id,factory_id) ON DELETE RESTRICT
);
ALTER TABLE rr3d_stage.three_d_printing_event_blocks ALTER COLUMN body SET STORAGE EXTERNAL;
CREATE TABLE rr3d_stage.three_d_printing_event_keys (
    id uuid NOT NULL, block_id bigint NOT NULL REFERENCES rr3d_stage.three_d_printing_event_blocks(id)
);
COMMENT ON TABLE rr3d_stage.three_d_printing_event_blocks IS 'rr-three-d-events-zstd-v1';
COMMENT ON TABLE rr3d_stage.three_d_printing_event_keys IS 'rr-three-d-events-zstd-v1';

-- Preserve both parent references immediately, while the shadow table is empty.
ALTER TABLE rr3d_stage.three_d_printing_printer_state_events
    ADD CONSTRAINT fk_3d_event_printer FOREIGN KEY(printer_id,factory_id)
       REFERENCES public.three_d_printing_printers(id,factory_id) ON DELETE RESTRICT,
    ADD CONSTRAINT fk_3d_event_connector FOREIGN KEY(connector_instance_id,factory_id)
       REFERENCES public.three_d_printing_connector_instances(id,factory_id) ON DELETE RESTRICT;
CREATE TRIGGER rr3d_event_change AFTER INSERT OR UPDATE OR DELETE
    ON public.three_d_printing_printer_state_events FOR EACH ROW EXECUTE FUNCTION rr3d_stage.changed();
INSERT INTO rr3d_stage.progress(source_oid,source_file,total_pages,audit_pages)
SELECT e,pg_relation_filenode(e),pg_relation_size(e)/8192,
       pg_relation_size('public.three_d_printing_audit_events')/8192
FROM (SELECT 'public.three_d_printing_printer_state_events'::regclass e) r;
