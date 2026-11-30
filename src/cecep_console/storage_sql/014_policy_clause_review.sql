-- Technical clause verification is distinct from enterprise business authorization.
CREATE TABLE policy_clause_review (
 review_id TEXT PRIMARY KEY,
 version_id TEXT NOT NULL REFERENCES knowledge_version(version_id),
 clause_id TEXT NOT NULL REFERENCES knowledge_clause(clause_id),
 rule_id TEXT REFERENCES op_record(record_id),
 decision TEXT NOT NULL,
 explanation TEXT NOT NULL,
 phases_json TEXT NOT NULL CHECK(json_valid(phases_json)),
 clause_hash TEXT NOT NULL,
 actor TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE INDEX policy_clause_review_source ON policy_clause_review(version_id,clause_id,created_at);
CREATE TRIGGER policy_review_update BEFORE UPDATE ON policy_clause_review BEGIN SELECT RAISE(ABORT,'immutable policy verification'); END;
CREATE TRIGGER policy_review_delete BEFORE DELETE ON policy_clause_review BEGIN SELECT RAISE(ABORT,'immutable policy verification'); END;
