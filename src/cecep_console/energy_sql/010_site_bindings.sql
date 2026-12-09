CREATE TABLE energy_site_archive(
 site_id TEXT NOT NULL,version INTEGER NOT NULL CHECK(version>0),
 kind TEXT NOT NULL CHECK(kind IN ('pilot','display')),
 created_at TEXT NOT NULL,actor TEXT NOT NULL CHECK(length(trim(actor))>0),
 record_json TEXT NOT NULL CHECK(json_valid(record_json)),content_hash TEXT NOT NULL,
 PRIMARY KEY(site_id,version),
 CHECK(json_extract(record_json,'$.id') IS site_id),
 CHECK(kind<>'pilot' OR (site_id='zhenhai-lanneng' AND json_extract(record_json,'$.source_mode') IS 'project_reference'))
);
CREATE TABLE energy_site_source_binding(
 id INTEGER PRIMARY KEY,site_id TEXT NOT NULL,archive_version INTEGER NOT NULL,
 source_id TEXT NOT NULL REFERENCES energy_source(id),source_hash TEXT NOT NULL,
 purpose TEXT NOT NULL CHECK(purpose='prototype_reference'),created_at TEXT NOT NULL,actor TEXT NOT NULL,
 FOREIGN KEY(site_id,archive_version) REFERENCES energy_site_archive(site_id,version)
);
CREATE TABLE energy_site_cycle(
 session_id TEXT PRIMARY KEY,source_binding_id INTEGER NOT NULL REFERENCES energy_site_source_binding(id),
 session_action_id INTEGER NOT NULL UNIQUE REFERENCES energy_action(id),
 day TEXT NOT NULL,cycle_day TEXT NOT NULL,created_at TEXT NOT NULL
);
CREATE INDEX energy_site_cycle_current ON energy_site_cycle(cycle_day,session_action_id);
CREATE TABLE energy_site_cycle_state(
 state_action_id INTEGER PRIMARY KEY REFERENCES energy_action(id),
 session_id TEXT NOT NULL REFERENCES energy_site_cycle(session_id),revision INTEGER NOT NULL CHECK(revision>=0),
 business_time TEXT NOT NULL,captured_at TEXT NOT NULL,
 pv_day_run_id TEXT REFERENCES energy_run(id),price_day_run_id TEXT REFERENCES energy_run(id),
 pv_update_run_id TEXT REFERENCES energy_run(id),price_update_run_id TEXT REFERENCES energy_run(id)
);
CREATE INDEX energy_site_cycle_state_current ON energy_site_cycle_state(session_id,state_action_id);

CREATE TRIGGER energy_site_source_guard BEFORE INSERT ON energy_site_source_binding BEGIN
 SELECT CASE WHEN NOT EXISTS(SELECT 1 FROM energy_site_archive a JOIN energy_source s ON s.id=NEW.source_id
 WHERE a.site_id=NEW.site_id AND a.version=NEW.archive_version AND a.kind='pilot' AND s.content_hash=NEW.source_hash)
 THEN RAISE(ABORT,'invalid pilot source binding') END;
END;
CREATE TRIGGER energy_site_cycle_guard BEFORE INSERT ON energy_site_cycle BEGIN
 SELECT CASE WHEN NOT EXISTS(SELECT 1 FROM energy_action a JOIN energy_site_source_binding b ON b.id=NEW.source_binding_id
 WHERE a.id=NEW.session_action_id AND a.kind='last_day_session_created_v1' AND a.object_id=NEW.session_id
 AND json_extract(a.detail,'$.id')=NEW.session_id AND json_extract(a.detail,'$.source_id')=b.source_id
 AND json_extract(a.detail,'$.source_hash')=b.source_hash AND json_extract(a.detail,'$.day')=NEW.day
 AND json_extract(a.detail,'$.cycle_day')=NEW.cycle_day AND json_extract(a.detail,'$.clock_policy')='beijing_daily_wall_v1')
 THEN RAISE(ABORT,'invalid pilot cycle binding') END;
END;
CREATE TRIGGER energy_site_state_guard BEFORE INSERT ON energy_site_cycle_state BEGIN
 SELECT CASE WHEN NOT EXISTS(SELECT 1 FROM energy_action a WHERE a.id=NEW.state_action_id
 AND a.kind='last_day_session_state_v1' AND a.object_id=NEW.session_id
 AND json_extract(a.detail,'$.session_id')=NEW.session_id AND json_extract(a.detail,'$.revision')=NEW.revision
 AND json_extract(a.detail,'$.business_time')=NEW.business_time)
 THEN RAISE(ABORT,'invalid pilot state binding') END;
 SELECT CASE WHEN NEW.pv_day_run_id IS NOT (SELECT coalesce(json_extract(s.detail,'$.runs.pv_day'),json_extract(a.detail,'$.fixed_day_ahead_runs.pv_day')) FROM energy_site_cycle c JOIN energy_action a ON a.id=c.session_action_id JOIN energy_action s ON s.id=NEW.state_action_id WHERE c.session_id=NEW.session_id)
 OR NEW.price_day_run_id IS NOT (SELECT coalesce(json_extract(s.detail,'$.runs.price_day'),json_extract(a.detail,'$.fixed_day_ahead_runs.price_day')) FROM energy_site_cycle c JOIN energy_action a ON a.id=c.session_action_id JOIN energy_action s ON s.id=NEW.state_action_id WHERE c.session_id=NEW.session_id)
 OR NEW.pv_update_run_id IS NOT (SELECT json_extract(detail,'$.runs.pv_update') FROM energy_action WHERE id=NEW.state_action_id)
 OR NEW.price_update_run_id IS NOT (SELECT json_extract(detail,'$.runs.price_update') FROM energy_action WHERE id=NEW.state_action_id)
 THEN RAISE(ABORT,'pilot run set differs from saved state') END;
 SELECT CASE WHEN NEW.pv_day_run_id IS NOT NULL AND NOT EXISTS(
 SELECT 1 FROM energy_run r JOIN energy_site_cycle c ON c.session_id=NEW.session_id JOIN energy_site_source_binding b ON b.id=c.source_binding_id JOIN energy_action a ON a.id=c.session_action_id
 WHERE r.id=NEW.pv_day_run_id AND r.source_id=b.source_id AND r.day=c.day AND r.module='pv_day'
 AND julianday(r.cutoff_at)<=julianday(json_extract(a.detail,'$.policy.day_ahead_cutoff')) AND r.model_id=json_extract(a.detail,'$.model_ids.pv_day')
 AND ((r.origin='inference' AND json_extract(r.input_json,'$.session_id')=NEW.session_id) OR (r.origin='recorded' AND r.id=json_extract(a.detail,'$.fixed_day_ahead_runs.pv_day'))))
 THEN RAISE(ABORT,'invalid pilot power baseline') END;
 SELECT CASE WHEN NEW.price_day_run_id IS NOT NULL AND NOT EXISTS(
 SELECT 1 FROM energy_run r JOIN energy_site_cycle c ON c.session_id=NEW.session_id JOIN energy_site_source_binding b ON b.id=c.source_binding_id JOIN energy_action a ON a.id=c.session_action_id
 WHERE r.id=NEW.price_day_run_id AND r.source_id=b.source_id AND r.day=c.day AND r.module='price_day'
 AND julianday(r.cutoff_at)<=julianday(json_extract(a.detail,'$.policy.day_ahead_cutoff')) AND r.model_id=json_extract(a.detail,'$.model_ids.price_day')
 AND ((r.origin='inference' AND json_extract(r.input_json,'$.session_id')=NEW.session_id) OR (r.origin='recorded' AND r.id=json_extract(a.detail,'$.fixed_day_ahead_runs.price_day'))))
 THEN RAISE(ABORT,'invalid pilot price baseline') END;
 SELECT CASE WHEN NEW.pv_update_run_id IS NOT NULL AND NOT EXISTS(
 SELECT 1 FROM energy_run r JOIN energy_site_cycle c ON c.session_id=NEW.session_id JOIN energy_site_source_binding b ON b.id=c.source_binding_id JOIN energy_action a ON a.id=c.session_action_id
 WHERE r.id=NEW.pv_update_run_id AND r.source_id=b.source_id AND r.day=c.day AND r.module='pv_update'
 AND julianday(r.cutoff_at)<=julianday(NEW.business_time) AND r.model_id=json_extract(a.detail,'$.model_ids.pv_update') AND r.origin='inference'
 AND json_extract(r.input_json,'$.session_id')=NEW.session_id AND r.baseline_id=NEW.pv_day_run_id)
 THEN RAISE(ABORT,'invalid pilot power revision') END;
 SELECT CASE WHEN NEW.price_update_run_id IS NOT NULL AND NOT EXISTS(
 SELECT 1 FROM energy_run r JOIN energy_site_cycle c ON c.session_id=NEW.session_id JOIN energy_site_source_binding b ON b.id=c.source_binding_id JOIN energy_action a ON a.id=c.session_action_id
 WHERE r.id=NEW.price_update_run_id AND r.source_id=b.source_id AND r.day=c.day AND r.module='price_update'
 AND julianday(r.cutoff_at)<=julianday(NEW.business_time) AND r.model_id=json_extract(a.detail,'$.model_ids.price_update') AND r.origin='inference'
 AND json_extract(r.input_json,'$.session_id')=NEW.session_id AND r.baseline_id=NEW.price_day_run_id)
 THEN RAISE(ABORT,'invalid pilot price revision') END;
END;
CREATE TRIGGER energy_site_archive_no_update BEFORE UPDATE ON energy_site_archive BEGIN SELECT RAISE(ABORT,'append-only site archive'); END;
CREATE TRIGGER energy_site_archive_no_delete BEFORE DELETE ON energy_site_archive BEGIN SELECT RAISE(ABORT,'append-only site archive'); END;
CREATE TRIGGER energy_site_source_no_update BEFORE UPDATE ON energy_site_source_binding BEGIN SELECT RAISE(ABORT,'append-only site source'); END;
CREATE TRIGGER energy_site_source_no_delete BEFORE DELETE ON energy_site_source_binding BEGIN SELECT RAISE(ABORT,'append-only site source'); END;
CREATE TRIGGER energy_site_cycle_no_update BEFORE UPDATE ON energy_site_cycle BEGIN SELECT RAISE(ABORT,'append-only site cycle'); END;
CREATE TRIGGER energy_site_cycle_no_delete BEFORE DELETE ON energy_site_cycle BEGIN SELECT RAISE(ABORT,'append-only site cycle'); END;
CREATE TRIGGER energy_site_state_no_update BEFORE UPDATE ON energy_site_cycle_state BEGIN SELECT RAISE(ABORT,'append-only site state'); END;
CREATE TRIGGER energy_site_state_no_delete BEFORE DELETE ON energy_site_cycle_state BEGIN SELECT RAISE(ABORT,'append-only site state'); END;
