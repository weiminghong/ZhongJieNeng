CREATE TABLE energy_agent_run(id TEXT PRIMARY KEY,created_at TEXT NOT NULL,actor TEXT NOT NULL,skill TEXT NOT NULL,skill_version TEXT NOT NULL,context_json TEXT NOT NULL CHECK(json_valid(context_json)),question TEXT NOT NULL,protocol_json TEXT NOT NULL CHECK(json_valid(protocol_json)),request_key TEXT NOT NULL UNIQUE);
CREATE TABLE energy_agent_step(id INTEGER PRIMARY KEY,run_id TEXT NOT NULL REFERENCES energy_agent_run(id),attempt INTEGER NOT NULL,ordinal INTEGER NOT NULL,created_at TEXT NOT NULL,kind TEXT NOT NULL,label TEXT NOT NULL,payload_json TEXT NOT NULL CHECK(json_valid(payload_json)),UNIQUE(run_id,attempt,ordinal));
CREATE TABLE energy_agent_outcome(run_id TEXT PRIMARY KEY REFERENCES energy_agent_run(id),created_at TEXT NOT NULL,status TEXT NOT NULL,result_json TEXT NOT NULL CHECK(json_valid(result_json)));
CREATE TRIGGER energy_agent_run_no_update BEFORE UPDATE ON energy_agent_run BEGIN SELECT RAISE(ABORT,'append-only agent run'); END;
CREATE TRIGGER energy_agent_run_no_delete BEFORE DELETE ON energy_agent_run BEGIN SELECT RAISE(ABORT,'append-only agent run'); END;
CREATE TRIGGER energy_agent_step_no_update BEFORE UPDATE ON energy_agent_step BEGIN SELECT RAISE(ABORT,'append-only agent step'); END;
CREATE TRIGGER energy_agent_step_no_delete BEFORE DELETE ON energy_agent_step BEGIN SELECT RAISE(ABORT,'append-only agent step'); END;
CREATE TRIGGER energy_agent_outcome_no_update BEFORE UPDATE ON energy_agent_outcome BEGIN SELECT RAISE(ABORT,'append-only agent outcome'); END;
CREATE TRIGGER energy_agent_outcome_no_delete BEFORE DELETE ON energy_agent_outcome BEGIN SELECT RAISE(ABORT,'append-only agent outcome'); END;
