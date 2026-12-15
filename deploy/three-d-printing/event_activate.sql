-- Run only with drained writers, after the final delta and protected-reference checks.
CREATE SCHEMA rr3d_retired;
DROP TRIGGER rr3d_event_change ON public.three_d_printing_printer_state_events;
ALTER TABLE public.three_d_printing_inventory_movements DROP CONSTRAINT fk_3d_movement_event;
ALTER TABLE public.three_d_printing_printer_state_events SET SCHEMA rr3d_retired;
ALTER TABLE rr3d_stage.three_d_printing_printer_state_events SET SCHEMA public;
ALTER TABLE rr3d_stage.three_d_printing_event_blocks SET SCHEMA public;
ALTER TABLE rr3d_stage.three_d_printing_event_keys SET SCHEMA public;
ALTER TABLE public.three_d_printing_inventory_movements
    ADD CONSTRAINT fk_3d_movement_event FOREIGN KEY(source_event_id,factory_id)
    REFERENCES public.three_d_printing_printer_state_events(id,factory_id) ON DELETE RESTRICT;

CREATE FUNCTION public.three_d_printing_reserved_event() RETURNS trigger
LANGUAGE plpgsql SET search_path=pg_catalog AS $$
BEGIN
    IF NEW.id ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$' THEN
        IF EXISTS(SELECT 1 FROM public.three_d_printing_event_keys WHERE id=NEW.id::uuid) THEN
            RAISE EXCEPTION 'reserved 3D event id' USING ERRCODE='23505';
        END IF;
    END IF;
    IF EXISTS(SELECT 1 FROM public.three_d_printing_event_blocks b
              WHERE b.printer_id=NEW.printer_id AND b.session_id=NEW.connection_session_id
                AND NEW.sequence=ANY(b.seqs)) THEN
        RAISE EXCEPTION 'reserved 3D sequence' USING ERRCODE='23505';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER rr3d_reserved_event BEFORE INSERT OR UPDATE OF id,printer_id,connection_session_id,sequence
    ON public.three_d_printing_printer_state_events FOR EACH ROW
    EXECUTE FUNCTION public.three_d_printing_reserved_event();
-- Capture all changes through the acceptance window. Rollback is allowed only before any new write.
CREATE TRIGGER rr3d_after_switch AFTER INSERT OR UPDATE OR DELETE
    ON public.three_d_printing_printer_state_events FOR EACH ROW EXECUTE FUNCTION rr3d_stage.changed();
UPDATE rr3d_stage.progress SET phase='switched';
