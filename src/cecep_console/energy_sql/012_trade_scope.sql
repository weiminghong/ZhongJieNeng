CREATE TABLE energy_trade_book(
 id TEXT PRIMARY KEY NOT NULL, source_id TEXT NOT NULL REFERENCES energy_source,
 environment TEXT NOT NULL CHECK(environment IN ('synthetic','research')),
 scenario_key TEXT NOT NULL, entity_key TEXT NOT NULL, market TEXT NOT NULL,
 event_id INTEGER NOT NULL REFERENCES energy_action,
 UNIQUE(environment,scenario_key,entity_key,market));
CREATE TABLE energy_trade_unit(
 id TEXT PRIMARY KEY NOT NULL, book_id TEXT NOT NULL REFERENCES energy_trade_book,
 unit_key TEXT NOT NULL, UNIQUE(book_id,unit_key));
CREATE TABLE energy_trade_scope(
 id TEXT PRIMARY KEY NOT NULL, unit_id TEXT NOT NULL REFERENCES energy_trade_unit,
 product TEXT NOT NULL, node TEXT NOT NULL, day TEXT NOT NULL,
 UNIQUE(unit_id,product,node,day));
CREATE TABLE energy_trade_slot(
 id TEXT PRIMARY KEY NOT NULL, scope_id TEXT NOT NULL REFERENCES energy_trade_scope,
 start_us INTEGER NOT NULL, end_us INTEGER NOT NULL CHECK(end_us>start_us),
 UNIQUE(scope_id,start_us));
CREATE TRIGGER energy_trade_slot_range BEFORE INSERT ON energy_trade_slot
 WHEN EXISTS(SELECT 1 FROM energy_trade_slot WHERE scope_id=NEW.scope_id
 AND start_us<NEW.end_us AND end_us>NEW.start_us)
 BEGIN SELECT RAISE(ABORT,'overlapping delivery interval'); END;
CREATE TABLE energy_trade_grant_event(
 scope_id TEXT NOT NULL REFERENCES energy_trade_scope, principal TEXT NOT NULL,
 permission TEXT NOT NULL, allowed INTEGER NOT NULL CHECK(allowed IN (0,1)),
 event_id INTEGER NOT NULL REFERENCES energy_action, PRIMARY KEY(scope_id,principal,permission,event_id));
CREATE TABLE energy_trade_scope_event(
 scope_id TEXT NOT NULL REFERENCES energy_trade_scope, state TEXT NOT NULL
 CHECK(state IN ('shadow','freezing','active','restricted')),
 clock_us INTEGER NOT NULL,event_id INTEGER NOT NULL REFERENCES energy_action,
 PRIMARY KEY(scope_id,event_id));
CREATE TABLE energy_trade_evidence_set(
 id TEXT PRIMARY KEY NOT NULL, scope_id TEXT NOT NULL REFERENCES energy_trade_scope,
 bundle_id TEXT NOT NULL REFERENCES energy_bundle, cutoff_us INTEGER NOT NULL,
 digest TEXT NOT NULL, event_id INTEGER NOT NULL REFERENCES energy_action,
 UNIQUE(scope_id,bundle_id));
CREATE TABLE energy_trade_evidence_run(
 set_id TEXT NOT NULL REFERENCES energy_trade_evidence_set, slot_id TEXT NOT NULL REFERENCES energy_trade_slot,
 role TEXT NOT NULL, run_id TEXT NOT NULL,prediction_start TEXT NOT NULL,
 FOREIGN KEY(run_id,prediction_start) REFERENCES energy_prediction(run_id,start_at),
 PRIMARY KEY(set_id,slot_id,role));
CREATE TRIGGER energy_trade_evidence_guard BEFORE INSERT ON energy_trade_evidence_run
 WHEN NOT EXISTS(SELECT 1 FROM energy_trade_evidence_set e JOIN energy_trade_slot t ON t.scope_id=e.scope_id
 JOIN energy_bundle_module m ON m.bundle_id=e.bundle_id
 JOIN energy_prediction p ON p.run_id=m.run_id
 WHERE e.id=NEW.set_id AND t.id=NEW.slot_id AND m.module=NEW.role AND m.run_id=NEW.run_id
 AND p.start_at=NEW.prediction_start AND unixepoch(p.start_at)*1000000=t.start_us
 AND unixepoch(p.end_at)*1000000=t.end_us)
 BEGIN SELECT RAISE(ABORT,'prediction scope mismatch'); END;
CREATE TABLE energy_trade_import_link(
 source_kind TEXT NOT NULL,source_key TEXT NOT NULL,source_revision TEXT NOT NULL,
 target_key TEXT NOT NULL,content_hash TEXT NOT NULL,event_id INTEGER NOT NULL REFERENCES energy_action,
 PRIMARY KEY(source_kind,source_key,source_revision,target_key));
CREATE TRIGGER energy_trade_book_update BEFORE UPDATE ON energy_trade_book BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
CREATE TRIGGER energy_trade_book_delete BEFORE DELETE ON energy_trade_book BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
CREATE TRIGGER energy_trade_unit_update BEFORE UPDATE ON energy_trade_unit BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
CREATE TRIGGER energy_trade_unit_delete BEFORE DELETE ON energy_trade_unit BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
CREATE TRIGGER energy_trade_scope_update BEFORE UPDATE ON energy_trade_scope BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
CREATE TRIGGER energy_trade_scope_delete BEFORE DELETE ON energy_trade_scope BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
CREATE TRIGGER energy_trade_slot_update BEFORE UPDATE ON energy_trade_slot BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
CREATE TRIGGER energy_trade_slot_delete BEFORE DELETE ON energy_trade_slot BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
CREATE TRIGGER energy_trade_grant_event_update BEFORE UPDATE ON energy_trade_grant_event BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
CREATE TRIGGER energy_trade_grant_event_delete BEFORE DELETE ON energy_trade_grant_event BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
CREATE TRIGGER energy_trade_scope_event_update BEFORE UPDATE ON energy_trade_scope_event BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
CREATE TRIGGER energy_trade_scope_event_delete BEFORE DELETE ON energy_trade_scope_event BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
CREATE TRIGGER energy_trade_evidence_set_update BEFORE UPDATE ON energy_trade_evidence_set BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
CREATE TRIGGER energy_trade_evidence_set_delete BEFORE DELETE ON energy_trade_evidence_set BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
CREATE TRIGGER energy_trade_evidence_run_update BEFORE UPDATE ON energy_trade_evidence_run BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
CREATE TRIGGER energy_trade_evidence_run_delete BEFORE DELETE ON energy_trade_evidence_run BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
CREATE TRIGGER energy_trade_import_link_update BEFORE UPDATE ON energy_trade_import_link BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
CREATE TRIGGER energy_trade_import_link_delete BEFORE DELETE ON energy_trade_import_link BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
