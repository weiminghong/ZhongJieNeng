CREATE TABLE energy_trade_edition(
 id TEXT PRIMARY KEY NOT NULL,plan_id TEXT NOT NULL REFERENCES energy_plan,
 set_id TEXT NOT NULL REFERENCES energy_trade_evidence_set,
 rev INTEGER NOT NULL,content_hash TEXT NOT NULL,author TEXT NOT NULL,reason TEXT NOT NULL,
 event_id INTEGER NOT NULL REFERENCES energy_action, UNIQUE(plan_id,rev));
CREATE TABLE energy_trade_decision_group(
 id TEXT PRIMARY KEY NOT NULL, edition_id TEXT NOT NULL REFERENCES energy_trade_edition,
 group_key TEXT NOT NULL, basis_hash TEXT NOT NULL, UNIQUE(edition_id,group_key));
CREATE TABLE energy_trade_group_link(
 edition_id TEXT NOT NULL REFERENCES energy_trade_edition,group_id TEXT NOT NULL REFERENCES energy_trade_decision_group,
 PRIMARY KEY(edition_id,group_id));
CREATE TRIGGER energy_trade_group_link_update BEFORE UPDATE ON energy_trade_group_link BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
CREATE TRIGGER energy_trade_group_link_delete BEFORE DELETE ON energy_trade_group_link BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
CREATE TABLE energy_trade_item_line(
 id TEXT PRIMARY KEY NOT NULL,group_id TEXT NOT NULL REFERENCES energy_trade_decision_group,
 slot_id TEXT NOT NULL REFERENCES energy_trade_slot,pool_id TEXT NOT NULL REFERENCES energy_trade_pool,
 limit_rev_id TEXT NOT NULL REFERENCES energy_trade_limit_rev, quantity_wh INTEGER NOT NULL CHECK(quantity_wh>=0),
 prev_id TEXT REFERENCES energy_trade_effect, UNIQUE(group_id,slot_id,pool_id));
CREATE TABLE energy_trade_submission(
 id TEXT PRIMARY KEY NOT NULL,edition_id TEXT NOT NULL REFERENCES energy_trade_edition,
 submitted_by TEXT NOT NULL,event_id INTEGER NOT NULL REFERENCES energy_action);
CREATE TABLE energy_trade_sub_group(
 id TEXT PRIMARY KEY NOT NULL, submission_id TEXT NOT NULL REFERENCES energy_trade_submission,
 group_id TEXT NOT NULL REFERENCES energy_trade_decision_group, UNIQUE(submission_id,group_id));
CREATE TABLE energy_trade_review_event(
 sub_group_id TEXT NOT NULL REFERENCES energy_trade_sub_group, rev INTEGER NOT NULL,
 state TEXT NOT NULL CHECK(state IN ('submitted','approved','returned','rejected','withdrawn','expired','adopted')),
 reason TEXT NOT NULL,actor TEXT NOT NULL,event_id INTEGER NOT NULL REFERENCES energy_action,
 PRIMARY KEY(sub_group_id,rev));
CREATE VIEW energy_trade_open AS SELECT s.*,r.state,r.rev FROM energy_trade_sub_group s
 JOIN energy_trade_review_event r ON r.sub_group_id=s.id
 WHERE r.rev=(SELECT max(rev) FROM energy_trade_review_event WHERE sub_group_id=s.id)
 AND r.state IN ('submitted','approved');
CREATE TABLE energy_trade_hold(
 id TEXT PRIMARY KEY NOT NULL,sub_group_id TEXT NOT NULL REFERENCES energy_trade_sub_group,
 pool_id TEXT NOT NULL REFERENCES energy_trade_pool, limit_rev_id TEXT NOT NULL REFERENCES energy_trade_limit_rev,
 old_wh INTEGER NOT NULL,proposed_wh INTEGER NOT NULL,reserved_wh INTEGER NOT NULL,
 expires_us INTEGER NOT NULL, UNIQUE(sub_group_id,pool_id),
 CHECK(old_wh>=0 AND proposed_wh>=0 AND reserved_wh=max(0,proposed_wh-old_wh)));
CREATE TABLE energy_trade_adoption(
 id TEXT PRIMARY KEY NOT NULL, submission_id TEXT NOT NULL REFERENCES energy_trade_submission,
 accepted_by TEXT NOT NULL, snapshot_hash TEXT NOT NULL, manifest_json TEXT NOT NULL CHECK(json_valid(manifest_json)),
 event_id INTEGER NOT NULL REFERENCES energy_action);
CREATE TABLE energy_trade_adopt_group(
 sub_group_id TEXT PRIMARY KEY NOT NULL REFERENCES energy_trade_sub_group,adoption_id TEXT NOT NULL REFERENCES energy_trade_adoption);
CREATE TABLE energy_trade_effect(
 id TEXT PRIMARY KEY NOT NULL, slot_id TEXT NOT NULL REFERENCES energy_trade_slot,
 pool_id TEXT NOT NULL REFERENCES energy_trade_pool,seq INTEGER NOT NULL CHECK(seq>0),
 prev_id TEXT UNIQUE REFERENCES energy_trade_effect,quantity_wh INTEGER NOT NULL CHECK(quantity_wh>=0),
 line_id TEXT UNIQUE REFERENCES energy_trade_item_line,adoption_id TEXT REFERENCES energy_trade_adoption,
 event_id INTEGER NOT NULL REFERENCES energy_action,UNIQUE(slot_id,pool_id,seq),
 CHECK((adoption_id IS NULL)=(line_id IS NULL)));
CREATE TRIGGER energy_trade_effect_guard BEFORE INSERT ON energy_trade_effect
 WHEN NOT EXISTS (SELECT 1 FROM energy_trade_pool p JOIN energy_trade_slot t ON p.scope_id=t.scope_id
 WHERE p.id=NEW.pool_id AND t.id=NEW.slot_id)
 OR (NEW.seq=1 AND NEW.prev_id IS NOT NULL)
 OR (NEW.seq>1 AND NOT EXISTS (SELECT 1 FROM energy_trade_effect e WHERE e.id=NEW.prev_id
 AND e.pool_id=NEW.pool_id AND e.slot_id=NEW.slot_id AND e.seq=NEW.seq-1))
 OR (NEW.line_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM energy_trade_item_line l
 JOIN energy_trade_sub_group s ON s.group_id=l.group_id JOIN energy_trade_adopt_group g ON g.sub_group_id=s.id
 WHERE l.id=NEW.line_id AND g.adoption_id=NEW.adoption_id AND l.pool_id=NEW.pool_id
 AND l.slot_id=NEW.slot_id AND l.quantity_wh=NEW.quantity_wh AND l.prev_id IS NEW.prev_id))
 BEGIN SELECT RAISE(ABORT,'invalid effective allocation'); END;
CREATE TABLE energy_trade_movement(
 id TEXT PRIMARY KEY NOT NULL,pool_id TEXT NOT NULL REFERENCES energy_trade_pool,
 account TEXT NOT NULL CHECK(account IN ('reserved','committed','fulfilled','disputed')),
 delta_wh INTEGER NOT NULL CHECK(typeof(delta_wh)='integer' AND delta_wh<>0),
 hold_id TEXT REFERENCES energy_trade_hold,effect_id TEXT REFERENCES energy_trade_effect,
 proof_line_id TEXT REFERENCES energy_trade_doc_line,event_id INTEGER NOT NULL REFERENCES energy_action);
CREATE INDEX energy_trade_balance ON energy_trade_movement(pool_id,account,event_id);
CREATE INDEX energy_trade_locks ON energy_trade_item_line(slot_id,pool_id,group_id);
CREATE INDEX energy_trade_expiration ON energy_trade_hold(expires_us);
CREATE TRIGGER energy_trade_edition_update BEFORE UPDATE ON energy_trade_edition BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
CREATE TRIGGER energy_trade_edition_delete BEFORE DELETE ON energy_trade_edition BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
CREATE TRIGGER energy_trade_decision_group_update BEFORE UPDATE ON energy_trade_decision_group BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
CREATE TRIGGER energy_trade_decision_group_delete BEFORE DELETE ON energy_trade_decision_group BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
CREATE TRIGGER energy_trade_item_line_update BEFORE UPDATE ON energy_trade_item_line BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
CREATE TRIGGER energy_trade_item_line_delete BEFORE DELETE ON energy_trade_item_line BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
CREATE TRIGGER energy_trade_submission_update BEFORE UPDATE ON energy_trade_submission BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
CREATE TRIGGER energy_trade_submission_delete BEFORE DELETE ON energy_trade_submission BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
CREATE TRIGGER energy_trade_sub_group_update BEFORE UPDATE ON energy_trade_sub_group BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
CREATE TRIGGER energy_trade_sub_group_delete BEFORE DELETE ON energy_trade_sub_group BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
CREATE TRIGGER energy_trade_review_event_update BEFORE UPDATE ON energy_trade_review_event BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
CREATE TRIGGER energy_trade_review_event_delete BEFORE DELETE ON energy_trade_review_event BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
CREATE TRIGGER energy_trade_hold_update BEFORE UPDATE ON energy_trade_hold BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
CREATE TRIGGER energy_trade_hold_delete BEFORE DELETE ON energy_trade_hold BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
CREATE TRIGGER energy_trade_adoption_update BEFORE UPDATE ON energy_trade_adoption BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
CREATE TRIGGER energy_trade_adoption_delete BEFORE DELETE ON energy_trade_adoption BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
CREATE TRIGGER energy_trade_adopt_group_update BEFORE UPDATE ON energy_trade_adopt_group BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
CREATE TRIGGER energy_trade_adopt_group_delete BEFORE DELETE ON energy_trade_adopt_group BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
CREATE TRIGGER energy_trade_effect_update BEFORE UPDATE ON energy_trade_effect BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
CREATE TRIGGER energy_trade_effect_delete BEFORE DELETE ON energy_trade_effect BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
CREATE TRIGGER energy_trade_movement_update BEFORE UPDATE ON energy_trade_movement BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
CREATE TRIGGER energy_trade_movement_delete BEFORE DELETE ON energy_trade_movement BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
