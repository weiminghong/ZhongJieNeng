-- Published policy references, typed rules and immutable test/execution receipts.
CREATE TABLE agent_rule (
 rule_id TEXT PRIMARY KEY, name TEXT NOT NULL, version INTEGER NOT NULL CHECK(version>0),
 clause_id TEXT NOT NULL REFERENCES knowledge_clause(clause_id),
 policy_version_id TEXT NOT NULL REFERENCES knowledge_version(version_id),
 region TEXT NOT NULL, market TEXT NOT NULL, effective_from TEXT NOT NULL, effective_to TEXT,
 usage TEXT NOT NULL CHECK(usage IN ('research_only','synthetic_only','production')),
 tool_name TEXT NOT NULL CHECK(tool_name='hourly_pv_settlement_v1'),
 parameters_json TEXT NOT NULL CHECK(json_valid(parameters_json)), examples_json TEXT NOT NULL CHECK(json_valid(examples_json)),
 definition_hash TEXT NOT NULL, policy_snapshot_json TEXT NOT NULL CHECK(json_valid(policy_snapshot_json)),
 actor TEXT NOT NULL, reason TEXT NOT NULL, created_at TEXT NOT NULL,
 UNIQUE(name,region,market,version), CHECK(effective_to IS NULL OR effective_to>=effective_from)
);
CREATE TABLE agent_rule_test (
 test_id TEXT PRIMARY KEY, rule_id TEXT NOT NULL REFERENCES agent_rule(rule_id), definition_hash TEXT NOT NULL,
 passed INTEGER NOT NULL CHECK(passed IN (0,1)), report_json TEXT NOT NULL CHECK(json_valid(report_json)),
 actor TEXT NOT NULL, reason TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE agent_rule_event (
 event_id TEXT PRIMARY KEY, rule_id TEXT NOT NULL REFERENCES agent_rule(rule_id),
 state TEXT NOT NULL CHECK(state IN ('draft','tested','approved','rejected','retired')),
 actor TEXT NOT NULL, reason TEXT NOT NULL, detail_json TEXT NOT NULL CHECK(json_valid(detail_json)), created_at TEXT NOT NULL
);
CREATE TABLE agent_rule_run (
 run_id TEXT PRIMARY KEY, rule_id TEXT NOT NULL REFERENCES agent_rule(rule_id), definition_hash TEXT NOT NULL,
 business_object_id TEXT REFERENCES ml_object(object_id), region TEXT NOT NULL, market TEXT NOT NULL, business_date TEXT NOT NULL,
 source_mode TEXT NOT NULL CHECK(source_mode IN ('synthetic','public_reference','production')),
 input_json TEXT NOT NULL CHECK(json_valid(input_json)), output_json TEXT NOT NULL CHECK(json_valid(output_json)),
 state TEXT NOT NULL CHECK(state IN ('succeeded','failed')), actor TEXT NOT NULL, reason TEXT NOT NULL,
 created_at TEXT NOT NULL
);
CREATE TABLE agent_rule_request (
 request_key TEXT PRIMARY KEY,request_hash TEXT NOT NULL,principal TEXT NOT NULL,action TEXT NOT NULL,created_at TEXT NOT NULL
);
CREATE TABLE agent_rule_request_result (
 request_key TEXT PRIMARY KEY REFERENCES agent_rule_request(request_key),succeeded INTEGER NOT NULL CHECK(succeeded IN (0,1)),
 response_json TEXT NOT NULL CHECK(json_valid(response_json)),created_at TEXT NOT NULL
);
CREATE INDEX agent_rule_scope ON agent_rule(region,market,effective_from,effective_to);
CREATE INDEX agent_rule_event_owner ON agent_rule_event(rule_id,created_at);
CREATE TRIGGER agent_rule_policy_owner BEFORE INSERT ON agent_rule WHEN NOT EXISTS(
 SELECT 1 FROM knowledge_clause c WHERE c.clause_id=NEW.clause_id AND c.version_id=NEW.policy_version_id
) BEGIN SELECT RAISE(ABORT,'rule clause version mismatch'); END;
CREATE TRIGGER agent_rule_test_owner BEFORE INSERT ON agent_rule_test WHEN NOT EXISTS(
 SELECT 1 FROM agent_rule r WHERE r.rule_id=NEW.rule_id AND r.definition_hash=NEW.definition_hash
) BEGIN SELECT RAISE(ABORT,'rule test definition mismatch'); END;
CREATE TRIGGER agent_rule_run_owner BEFORE INSERT ON agent_rule_run WHEN NOT EXISTS(
 SELECT 1 FROM agent_rule r WHERE r.rule_id=NEW.rule_id AND r.definition_hash=NEW.definition_hash
) BEGIN SELECT RAISE(ABORT,'rule execution definition mismatch'); END;
CREATE TRIGGER agent_rule_event_transition BEFORE INSERT ON agent_rule_event WHEN NOT COALESCE((
 (NEW.state='draft' AND COALESCE((SELECT state FROM agent_rule_event WHERE rule_id=NEW.rule_id ORDER BY rowid DESC LIMIT 1),'draft') IN ('draft','tested')) OR
 (NEW.state='tested' AND (SELECT state FROM agent_rule_event WHERE rule_id=NEW.rule_id ORDER BY rowid DESC LIMIT 1) IN ('draft','tested') AND
  (SELECT passed FROM agent_rule_test WHERE rule_id=NEW.rule_id ORDER BY rowid DESC LIMIT 1)=1) OR
 (NEW.state='approved' AND (SELECT state FROM agent_rule_event WHERE rule_id=NEW.rule_id ORDER BY rowid DESC LIMIT 1)='tested' AND
  (SELECT passed FROM agent_rule_test WHERE rule_id=NEW.rule_id ORDER BY rowid DESC LIMIT 1)=1) OR
 (NEW.state='rejected' AND (SELECT state FROM agent_rule_event WHERE rule_id=NEW.rule_id ORDER BY rowid DESC LIMIT 1) IN ('draft','tested')) OR
 (NEW.state='retired' AND (SELECT state FROM agent_rule_event WHERE rule_id=NEW.rule_id ORDER BY rowid DESC LIMIT 1)='approved')
),0) BEGIN SELECT RAISE(ABORT,'invalid rule transition'); END;
CREATE TRIGGER agent_rule_conflict BEFORE INSERT ON agent_rule_event WHEN NEW.state='approved' AND EXISTS(
 SELECT 1 FROM agent_rule r JOIN agent_rule n ON n.rule_id=NEW.rule_id WHERE r.rule_id<>n.rule_id AND
 r.region=n.region AND r.market=n.market AND r.usage=n.usage AND r.tool_name=n.tool_name AND
 r.effective_from<=COALESCE(n.effective_to,'9999-12-31') AND COALESCE(r.effective_to,'9999-12-31')>=n.effective_from AND
 (SELECT state FROM agent_rule_event e WHERE e.rule_id=r.rule_id ORDER BY e.rowid DESC LIMIT 1)='approved'
) BEGIN SELECT RAISE(ABORT,'overlapping approved rules'); END;
CREATE TRIGGER agent_rule_no_update BEFORE UPDATE ON agent_rule BEGIN SELECT RAISE(ABORT,'append-only rule'); END;
CREATE TRIGGER agent_rule_no_delete BEFORE DELETE ON agent_rule BEGIN SELECT RAISE(ABORT,'append-only rule'); END;
CREATE TRIGGER agent_rule_test_no_update BEFORE UPDATE ON agent_rule_test BEGIN SELECT RAISE(ABORT,'append-only rule test'); END;
CREATE TRIGGER agent_rule_test_no_delete BEFORE DELETE ON agent_rule_test BEGIN SELECT RAISE(ABORT,'append-only rule test'); END;
CREATE TRIGGER agent_rule_event_no_update BEFORE UPDATE ON agent_rule_event BEGIN SELECT RAISE(ABORT,'append-only rule event'); END;
CREATE TRIGGER agent_rule_event_no_delete BEFORE DELETE ON agent_rule_event BEGIN SELECT RAISE(ABORT,'append-only rule event'); END;
CREATE TRIGGER agent_rule_run_no_update BEFORE UPDATE ON agent_rule_run BEGIN SELECT RAISE(ABORT,'append-only rule execution'); END;
CREATE TRIGGER agent_rule_run_no_delete BEFORE DELETE ON agent_rule_run BEGIN SELECT RAISE(ABORT,'append-only rule execution'); END;
CREATE TRIGGER agent_rule_request_no_update BEFORE UPDATE ON agent_rule_request BEGIN SELECT RAISE(ABORT,'append-only rule request'); END;
CREATE TRIGGER agent_rule_request_no_delete BEFORE DELETE ON agent_rule_request BEGIN SELECT RAISE(ABORT,'append-only rule request'); END;
CREATE TRIGGER agent_rule_request_result_no_update BEFORE UPDATE ON agent_rule_request_result BEGIN SELECT RAISE(ABORT,'append-only rule response'); END;
CREATE TRIGGER agent_rule_request_result_no_delete BEFORE DELETE ON agent_rule_request_result BEGIN SELECT RAISE(ABORT,'append-only rule response'); END;
