CREATE TABLE energy_case_event(
 id TEXT PRIMARY KEY,
 case_id TEXT NOT NULL REFERENCES energy_experience(id),
 created_at TEXT NOT NULL,
 actor TEXT NOT NULL CHECK(length(trim(actor))>0),
 action TEXT NOT NULL CHECK(action IN ('withdraw','reinstate','require_review','verify')),
 reason TEXT NOT NULL CHECK(length(trim(reason))>=3),
 conditions_json TEXT NOT NULL CHECK(json_valid(conditions_json))
);
CREATE INDEX energy_case_event_case ON energy_case_event(case_id,created_at);
CREATE TABLE energy_improvement(
 id TEXT PRIMARY KEY,
 created_at TEXT NOT NULL,
 actor TEXT NOT NULL CHECK(length(trim(actor))>0),
 source_id TEXT NOT NULL REFERENCES energy_source(id),
 plan_id TEXT REFERENCES energy_plan(id),
 review_id TEXT REFERENCES energy_review(id),
 origin_case_event TEXT REFERENCES energy_case_event(id),
 category TEXT NOT NULL CHECK(category IN ('data','feature','rule','model_interface','workflow')),
 title TEXT NOT NULL CHECK(length(trim(title))>=3),
 description TEXT NOT NULL CHECK(length(trim(description))>=3),
 links_json TEXT NOT NULL CHECK(json_valid(links_json)),
 UNIQUE(origin_case_event,plan_id)
);
CREATE INDEX energy_improvement_source ON energy_improvement(source_id,created_at);
CREATE TABLE energy_improvement_event(
 id TEXT PRIMARY KEY,
 improvement_id TEXT NOT NULL REFERENCES energy_improvement(id),
 created_at TEXT NOT NULL,
 actor TEXT NOT NULL CHECK(length(trim(actor))>0),
 state TEXT NOT NULL CHECK(state IN ('proposed','active','closed','cancelled')),
 reason TEXT NOT NULL CHECK(length(trim(reason))>=3),
 evidence_json TEXT NOT NULL CHECK(json_valid(evidence_json))
);
CREATE INDEX energy_improvement_event_item ON energy_improvement_event(improvement_id,created_at);
CREATE TRIGGER energy_improvement_transition BEFORE INSERT ON energy_improvement_event
WHEN NOT COALESCE(
 (NEW.state='proposed' AND NOT EXISTS(SELECT 1 FROM energy_improvement_event WHERE improvement_id=NEW.improvement_id))
 OR (NEW.state IN ('active','closed','cancelled') AND (SELECT state FROM energy_improvement_event WHERE improvement_id=NEW.improvement_id ORDER BY rowid DESC LIMIT 1) IN ('proposed','active'))
 OR (NEW.state='active' AND (SELECT state FROM energy_improvement_event WHERE improvement_id=NEW.improvement_id ORDER BY rowid DESC LIMIT 1) IN ('closed','cancelled')),0)
BEGIN SELECT RAISE(ABORT,'invalid improvement transition'); END;
CREATE TRIGGER energy_case_event_no_update BEFORE UPDATE ON energy_case_event BEGIN SELECT RAISE(ABORT,'append-only energy record'); END;
CREATE TRIGGER energy_case_event_no_delete BEFORE DELETE ON energy_case_event BEGIN SELECT RAISE(ABORT,'append-only energy record'); END;
CREATE TRIGGER energy_improvement_no_update BEFORE UPDATE ON energy_improvement BEGIN SELECT RAISE(ABORT,'append-only energy record'); END;
CREATE TRIGGER energy_improvement_no_delete BEFORE DELETE ON energy_improvement BEGIN SELECT RAISE(ABORT,'append-only energy record'); END;
CREATE TRIGGER energy_improvement_event_no_update BEFORE UPDATE ON energy_improvement_event BEGIN SELECT RAISE(ABORT,'append-only energy record'); END;
CREATE TRIGGER energy_improvement_event_no_delete BEFORE DELETE ON energy_improvement_event BEGIN SELECT RAISE(ABORT,'append-only energy record'); END;
