CREATE TABLE energy_schedule(
 id TEXT PRIMARY KEY, created_at TEXT NOT NULL, actor TEXT NOT NULL, name TEXT NOT NULL,
 source_id TEXT NOT NULL REFERENCES energy_source(id), model_id TEXT NOT NULL REFERENCES energy_model(id),
 bundle_id TEXT NOT NULL REFERENCES energy_bundle(id), baseline_id TEXT REFERENCES energy_run(id),
 day TEXT NOT NULL, cutoff_at TEXT NOT NULL, request_json TEXT NOT NULL CHECK(json_valid(request_json)),
 check_seconds INTEGER NOT NULL CHECK(check_seconds BETWEEN 10 AND 86400),
 retry_limit INTEGER NOT NULL CHECK(retry_limit BETWEEN 0 AND 3), reason TEXT NOT NULL);
CREATE TABLE energy_schedule_dispatch(
 id TEXT PRIMARY KEY, schedule_id TEXT NOT NULL REFERENCES energy_schedule(id), created_at TEXT NOT NULL,
 fingerprint TEXT NOT NULL, attempt INTEGER NOT NULL CHECK(attempt>=0),
 input_json TEXT NOT NULL CHECK(json_valid(input_json)), request_key TEXT NOT NULL UNIQUE,
 UNIQUE(schedule_id,fingerprint,attempt));
CREATE TABLE energy_schedule_event(
 id INTEGER PRIMARY KEY AUTOINCREMENT, schedule_id TEXT NOT NULL REFERENCES energy_schedule(id),
 at TEXT NOT NULL, actor TEXT NOT NULL, kind TEXT NOT NULL, message TEXT NOT NULL,
 detail_json TEXT NOT NULL CHECK(json_valid(detail_json)));
CREATE INDEX energy_schedule_event_scope ON energy_schedule_event(schedule_id,id);
CREATE TABLE serving_energy_schedule(
 schedule_id TEXT PRIMARY KEY REFERENCES energy_schedule(id), enabled INTEGER NOT NULL DEFAULT 0 CHECK(enabled IN (0,1)),
 state TEXT NOT NULL DEFAULT 'paused' CHECK(state IN ('paused','waiting_input','checking','blocked_assets','blocked_inputs','blocked_permission','input_version_changed','submitted','running','completed','execution_failed','submission_failed')),
 next_check_at TEXT NOT NULL, lease_token TEXT, lease_until TEXT,
 check_count INTEGER NOT NULL DEFAULT 0, active_dispatch_id TEXT REFERENCES energy_schedule_dispatch(id),
 receipt_id TEXT, retry_requested INTEGER NOT NULL DEFAULT 0 CHECK(retry_requested IN (0,1)),
 message TEXT NOT NULL, updated_at TEXT NOT NULL,
 CHECK((lease_token IS NULL)=(lease_until IS NULL)));
CREATE INDEX serving_energy_schedule_due ON serving_energy_schedule(enabled,next_check_at,lease_until);
CREATE INDEX energy_schedule_owner ON energy_schedule(actor,source_id);
CREATE INDEX energy_schedule_snapshot_scope ON energy_feature_snapshot(source_id,module,cutoff_at,mode,start_at);
CREATE INDEX energy_schedule_impact_scope ON energy_data_impact(source_id,model_id,kind);
CREATE TRIGGER energy_schedule_no_update BEFORE UPDATE ON energy_schedule BEGIN SELECT RAISE(ABORT,'append-only schedule'); END;
CREATE TRIGGER energy_schedule_no_delete BEFORE DELETE ON energy_schedule BEGIN SELECT RAISE(ABORT,'append-only schedule'); END;
CREATE TRIGGER energy_schedule_dispatch_no_update BEFORE UPDATE ON energy_schedule_dispatch BEGIN SELECT RAISE(ABORT,'append-only dispatch'); END;
CREATE TRIGGER energy_schedule_dispatch_no_delete BEFORE DELETE ON energy_schedule_dispatch BEGIN SELECT RAISE(ABORT,'append-only dispatch'); END;
CREATE TRIGGER energy_schedule_event_no_update BEFORE UPDATE ON energy_schedule_event BEGIN SELECT RAISE(ABORT,'append-only schedule event'); END;
CREATE TRIGGER energy_schedule_event_no_delete BEFORE DELETE ON energy_schedule_event BEGIN SELECT RAISE(ABORT,'append-only schedule event'); END;
CREATE TRIGGER energy_schedule_scope BEFORE INSERT ON energy_schedule WHEN
 NOT EXISTS(SELECT 1 FROM energy_model WHERE id=NEW.model_id AND source_id=NEW.source_id) OR
 NOT EXISTS(SELECT 1 FROM energy_bundle WHERE id=NEW.bundle_id AND source_id=NEW.source_id AND day=NEW.day AND cutoff_at=NEW.cutoff_at) OR
 (NEW.baseline_id IS NOT NULL AND NOT EXISTS(SELECT 1 FROM energy_run WHERE id=NEW.baseline_id AND source_id=NEW.source_id AND day=NEW.day))
 BEGIN SELECT RAISE(ABORT,'schedule binding mismatch'); END;
CREATE TRIGGER energy_schedule_dispatch_owner BEFORE UPDATE OF active_dispatch_id ON serving_energy_schedule
 WHEN NEW.active_dispatch_id IS NOT NULL AND NOT EXISTS(SELECT 1 FROM energy_schedule_dispatch WHERE id=NEW.active_dispatch_id AND schedule_id=NEW.schedule_id)
 BEGIN SELECT RAISE(ABORT,'schedule dispatch mismatch'); END;
