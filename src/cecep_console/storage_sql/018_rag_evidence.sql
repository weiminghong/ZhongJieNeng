-- Evidence is appended with its saved analysis; existing facts and citations stay unchanged.
CREATE TABLE rag_retrieval_run (
 analysis_id TEXT PRIMARY KEY REFERENCES ml_object(object_id),
 protocol TEXT NOT NULL, context_json TEXT NOT NULL CHECK(json_valid(context_json)),
 retrieval_json TEXT NOT NULL CHECK(json_valid(retrieval_json)),
 gaps_json TEXT NOT NULL CHECK(json_valid(gaps_json)), created_at TEXT NOT NULL
);
CREATE TABLE rag_evidence (
 analysis_id TEXT NOT NULL REFERENCES rag_retrieval_run(analysis_id), evidence_id TEXT NOT NULL,
 kind TEXT NOT NULL CHECK(kind IN ('data','calculation','clause','case')),
 payload_json TEXT NOT NULL CHECK(json_valid(payload_json)), PRIMARY KEY(analysis_id,evidence_id)
);
CREATE TABLE rag_claim (
 analysis_id TEXT NOT NULL REFERENCES rag_retrieval_run(analysis_id), claim_id TEXT NOT NULL,
 kind TEXT NOT NULL CHECK(kind IN ('fact','calculation','reference','hypothesis','missing')),
 status TEXT NOT NULL CHECK(status IN ('supported','partial','missing','conflict')),
 title TEXT NOT NULL, text TEXT NOT NULL, ordinal INTEGER NOT NULL,
 PRIMARY KEY(analysis_id,claim_id), UNIQUE(analysis_id,ordinal)
);
CREATE TABLE rag_claim_evidence (
 analysis_id TEXT NOT NULL, claim_id TEXT NOT NULL, evidence_id TEXT NOT NULL,
 PRIMARY KEY(analysis_id,claim_id,evidence_id),
 FOREIGN KEY(analysis_id,claim_id) REFERENCES rag_claim(analysis_id,claim_id),
 FOREIGN KEY(analysis_id,evidence_id) REFERENCES rag_evidence(analysis_id,evidence_id)
);
CREATE TABLE rag_evaluation_case (
 case_id TEXT PRIMARY KEY, suite TEXT NOT NULL, version TEXT NOT NULL,
 question TEXT NOT NULL, expected_json TEXT NOT NULL CHECK(json_valid(expected_json)),
 provenance TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE rag_evaluation_run (
 run_id TEXT PRIMARY KEY, suite TEXT NOT NULL, version TEXT NOT NULL,
 results_json TEXT NOT NULL CHECK(json_valid(results_json)), created_at TEXT NOT NULL
);
CREATE TRIGGER rag_retrieval_no_update BEFORE UPDATE ON rag_retrieval_run BEGIN SELECT RAISE(ABORT,'append-only retrieval'); END;
CREATE TRIGGER rag_retrieval_no_delete BEFORE DELETE ON rag_retrieval_run BEGIN SELECT RAISE(ABORT,'append-only retrieval'); END;
CREATE TRIGGER rag_evidence_no_update BEFORE UPDATE ON rag_evidence BEGIN SELECT RAISE(ABORT,'append-only evidence'); END;
CREATE TRIGGER rag_evidence_no_delete BEFORE DELETE ON rag_evidence BEGIN SELECT RAISE(ABORT,'append-only evidence'); END;
CREATE TRIGGER rag_claim_no_update BEFORE UPDATE ON rag_claim BEGIN SELECT RAISE(ABORT,'append-only claim'); END;
CREATE TRIGGER rag_claim_no_delete BEFORE DELETE ON rag_claim BEGIN SELECT RAISE(ABORT,'append-only claim'); END;
CREATE TRIGGER rag_link_no_update BEFORE UPDATE ON rag_claim_evidence BEGIN SELECT RAISE(ABORT,'append-only claim link'); END;
CREATE TRIGGER rag_link_no_delete BEFORE DELETE ON rag_claim_evidence BEGIN SELECT RAISE(ABORT,'append-only claim link'); END;
CREATE TRIGGER rag_case_no_update BEFORE UPDATE ON rag_evaluation_case BEGIN SELECT RAISE(ABORT,'append-only evaluation case'); END;
CREATE TRIGGER rag_case_no_delete BEFORE DELETE ON rag_evaluation_case BEGIN SELECT RAISE(ABORT,'append-only evaluation case'); END;
CREATE TRIGGER rag_evaluation_no_update BEFORE UPDATE ON rag_evaluation_run BEGIN SELECT RAISE(ABORT,'append-only evaluation run'); END;
CREATE TRIGGER rag_evaluation_no_delete BEFORE DELETE ON rag_evaluation_run BEGIN SELECT RAISE(ABORT,'append-only evaluation run'); END;
