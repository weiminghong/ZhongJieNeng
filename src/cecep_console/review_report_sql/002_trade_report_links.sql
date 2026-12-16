CREATE TABLE energy_trade_report_link(
 report_id TEXT NOT NULL REFERENCES energy_period_report,
 effect_id TEXT NOT NULL REFERENCES energy_trade_effect, event_max INTEGER NOT NULL REFERENCES energy_action,
 evidence_json TEXT NOT NULL CHECK(json_valid(evidence_json)), PRIMARY KEY(report_id,effect_id));
CREATE INDEX energy_trade_report_effect ON energy_trade_report_link(effect_id,report_id);
CREATE TABLE energy_trade_lesson_use(
 session_id TEXT NOT NULL,lesson_event_id INTEGER NOT NULL REFERENCES energy_action,
 use_kind TEXT NOT NULL, target_key TEXT NOT NULL, event_id INTEGER NOT NULL REFERENCES energy_action,
 PRIMARY KEY(session_id,lesson_event_id,target_key));
CREATE TRIGGER energy_trade_report_link_update BEFORE UPDATE ON energy_trade_report_link BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
CREATE TRIGGER energy_trade_report_link_delete BEFORE DELETE ON energy_trade_report_link BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
CREATE TRIGGER energy_trade_lesson_use_update BEFORE UPDATE ON energy_trade_lesson_use BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
CREATE TRIGGER energy_trade_lesson_use_delete BEFORE DELETE ON energy_trade_lesson_use BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
