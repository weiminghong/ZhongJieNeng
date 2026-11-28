-- Original documents and governance are authoritative; search indexes are derived.
CREATE TABLE knowledge_document (
 document_id TEXT PRIMARY KEY,title TEXT NOT NULL,created_at TEXT NOT NULL,created_by TEXT NOT NULL
);
CREATE TABLE knowledge_version (
 version_id TEXT PRIMARY KEY,document_id TEXT NOT NULL REFERENCES knowledge_document(document_id),
 parent_version_id TEXT REFERENCES knowledge_version(version_id),version INTEGER NOT NULL CHECK(version>0),
 title TEXT NOT NULL,filename TEXT NOT NULL,media_type TEXT NOT NULL,original_path TEXT NOT NULL,
 content_hash TEXT NOT NULL CHECK(length(content_hash)=64),bytes INTEGER NOT NULL CHECK(bytes BETWEEN 1 AND 8388608),
 issuer TEXT NOT NULL,document_number TEXT NOT NULL,source_url TEXT NOT NULL,published_at TEXT,
 effective_from TEXT NOT NULL,effective_to TEXT,region TEXT NOT NULL,market TEXT NOT NULL,scope TEXT NOT NULL,
 authority TEXT NOT NULL CHECK(authority IN ('official','enterprise','confirmed_case','unverified')),
 environment TEXT NOT NULL CHECK(environment IN ('production','research','synthetic')),
 visibility TEXT NOT NULL CHECK(visibility IN ('public','internal','restricted')),
 parse_status TEXT NOT NULL CHECK(parse_status IN ('ready','needs_ocr','failed')),parser TEXT NOT NULL,
 parse_notice TEXT NOT NULL,ingested_at TEXT NOT NULL,created_by TEXT NOT NULL,
 UNIQUE(document_id,version),CHECK(effective_to IS NULL OR effective_to>=effective_from)
);
CREATE TABLE knowledge_clause (
 clause_id TEXT PRIMARY KEY,version_id TEXT NOT NULL REFERENCES knowledge_version(version_id),ordinal INTEGER NOT NULL,
 heading TEXT NOT NULL,text TEXT NOT NULL,anchor_json TEXT NOT NULL CHECK(json_valid(anchor_json)),
 kind TEXT NOT NULL CHECK(kind IN ('paragraph','table')),text_hash TEXT NOT NULL,UNIQUE(version_id,ordinal)
);
CREATE TABLE knowledge_chunk (
 chunk_id TEXT PRIMARY KEY,clause_id TEXT NOT NULL REFERENCES knowledge_clause(clause_id),ordinal INTEGER NOT NULL,
 text TEXT NOT NULL,text_hash TEXT NOT NULL,UNIQUE(clause_id,ordinal)
);
CREATE VIRTUAL TABLE knowledge_fts USING fts5(chunk_id UNINDEXED,text,tokenize='trigram');
CREATE TRIGGER knowledge_chunk_index AFTER INSERT ON knowledge_chunk BEGIN
 INSERT INTO knowledge_fts(chunk_id,text) VALUES(NEW.chunk_id,NEW.text);
END;
CREATE TABLE knowledge_event (
 event_id TEXT PRIMARY KEY,version_id TEXT NOT NULL REFERENCES knowledge_version(version_id),
 kind TEXT NOT NULL CHECK(kind IN ('publication','index')),state TEXT NOT NULL,actor TEXT NOT NULL,reason TEXT NOT NULL,
 principal TEXT NOT NULL,verified INTEGER NOT NULL CHECK(verified IN (0,1)),created_at TEXT NOT NULL,
 request_key TEXT NOT NULL UNIQUE,request_hash TEXT NOT NULL
);
CREATE TABLE knowledge_embedding (
 embedding_id TEXT PRIMARY KEY,chunk_id TEXT NOT NULL REFERENCES knowledge_chunk(chunk_id),space_id TEXT NOT NULL,
 provider TEXT NOT NULL,model TEXT NOT NULL,dimensions INTEGER NOT NULL CHECK(dimensions BETWEEN 1 AND 4096),
 vector BLOB NOT NULL,text_hash TEXT NOT NULL,created_at TEXT NOT NULL,
 UNIQUE(chunk_id,space_id,text_hash),CHECK(length(vector)=dimensions*4)
);
CREATE TABLE knowledge_relation (
 relation_id TEXT PRIMARY KEY,source_version_id TEXT NOT NULL REFERENCES knowledge_version(version_id),
 target_version_id TEXT NOT NULL REFERENCES knowledge_version(version_id),
 evidence_clause_id TEXT NOT NULL REFERENCES knowledge_clause(clause_id),
 relation TEXT NOT NULL CHECK(relation IN ('supersedes','revokes','conflicts_with','references')),
 actor TEXT NOT NULL,reason TEXT NOT NULL,created_at TEXT NOT NULL,known_at TEXT NOT NULL,
 review_status TEXT NOT NULL CHECK(review_status='confirmed'),CHECK(source_version_id<>target_version_id)
);
CREATE TABLE knowledge_request (
 request_key TEXT PRIMARY KEY,request_hash TEXT NOT NULL,version_id TEXT NOT NULL REFERENCES knowledge_version(version_id),created_at TEXT NOT NULL
);
CREATE INDEX knowledge_clause_version ON knowledge_clause(version_id,ordinal);
CREATE INDEX knowledge_event_version ON knowledge_event(version_id,kind,created_at);
CREATE INDEX knowledge_version_scope ON knowledge_version(scope,region,market,effective_from,effective_to);
CREATE INDEX knowledge_relation_source ON knowledge_relation(source_version_id,target_version_id);

CREATE TRIGGER knowledge_document_no_update BEFORE UPDATE ON knowledge_document BEGIN SELECT RAISE(ABORT,'append-only knowledge document'); END;
CREATE TRIGGER knowledge_document_no_delete BEFORE DELETE ON knowledge_document BEGIN SELECT RAISE(ABORT,'append-only knowledge document'); END;
CREATE TRIGGER knowledge_version_no_update BEFORE UPDATE ON knowledge_version BEGIN SELECT RAISE(ABORT,'append-only knowledge version'); END;
CREATE TRIGGER knowledge_version_no_delete BEFORE DELETE ON knowledge_version BEGIN SELECT RAISE(ABORT,'append-only knowledge version'); END;
CREATE TRIGGER knowledge_clause_no_update BEFORE UPDATE ON knowledge_clause BEGIN SELECT RAISE(ABORT,'append-only knowledge clause'); END;
CREATE TRIGGER knowledge_clause_no_delete BEFORE DELETE ON knowledge_clause BEGIN SELECT RAISE(ABORT,'append-only knowledge clause'); END;
CREATE TRIGGER knowledge_chunk_no_update BEFORE UPDATE ON knowledge_chunk BEGIN SELECT RAISE(ABORT,'append-only knowledge chunk'); END;
CREATE TRIGGER knowledge_chunk_no_delete BEFORE DELETE ON knowledge_chunk BEGIN SELECT RAISE(ABORT,'append-only knowledge chunk'); END;
CREATE TRIGGER knowledge_event_no_update BEFORE UPDATE ON knowledge_event BEGIN SELECT RAISE(ABORT,'append-only knowledge event'); END;
CREATE TRIGGER knowledge_event_no_delete BEFORE DELETE ON knowledge_event BEGIN SELECT RAISE(ABORT,'append-only knowledge event'); END;
CREATE TRIGGER knowledge_embedding_no_update BEFORE UPDATE ON knowledge_embedding BEGIN SELECT RAISE(ABORT,'append-only knowledge embedding'); END;
CREATE TRIGGER knowledge_embedding_no_delete BEFORE DELETE ON knowledge_embedding BEGIN SELECT RAISE(ABORT,'append-only knowledge embedding'); END;
CREATE TRIGGER knowledge_relation_no_update BEFORE UPDATE ON knowledge_relation BEGIN SELECT RAISE(ABORT,'append-only knowledge relation'); END;
CREATE TRIGGER knowledge_relation_no_delete BEFORE DELETE ON knowledge_relation BEGIN SELECT RAISE(ABORT,'append-only knowledge relation'); END;
CREATE TRIGGER knowledge_request_no_update BEFORE UPDATE ON knowledge_request BEGIN SELECT RAISE(ABORT,'append-only knowledge request'); END;
CREATE TRIGGER knowledge_request_no_delete BEFORE DELETE ON knowledge_request BEGIN SELECT RAISE(ABORT,'append-only knowledge request'); END;
CREATE TRIGGER knowledge_parent_document BEFORE INSERT ON knowledge_version WHEN NEW.parent_version_id IS NOT NULL AND (SELECT document_id FROM knowledge_version WHERE version_id=NEW.parent_version_id) IS NOT NEW.document_id BEGIN SELECT RAISE(ABORT,'knowledge parent document mismatch'); END;
CREATE TRIGGER knowledge_relation_evidence BEFORE INSERT ON knowledge_relation WHEN (SELECT version_id FROM knowledge_clause WHERE clause_id=NEW.evidence_clause_id) IS NOT NEW.source_version_id BEGIN SELECT RAISE(ABORT,'knowledge relation evidence mismatch'); END;
CREATE TRIGGER knowledge_publication_transition BEFORE INSERT ON knowledge_event WHEN NEW.kind='publication' AND NOT COALESCE((
 (NEW.state='submitted' AND COALESCE((SELECT state FROM knowledge_event WHERE version_id=NEW.version_id AND kind='publication' ORDER BY rowid DESC LIMIT 1),'draft') IN ('draft','rejected')) OR
 (NEW.state='approved' AND (SELECT state FROM knowledge_event WHERE version_id=NEW.version_id AND kind='publication' ORDER BY rowid DESC LIMIT 1)='submitted') OR
 (NEW.state='published' AND (SELECT state FROM knowledge_event WHERE version_id=NEW.version_id AND kind='publication' ORDER BY rowid DESC LIMIT 1)='approved') OR
 (NEW.state='rejected' AND (SELECT state FROM knowledge_event WHERE version_id=NEW.version_id AND kind='publication' ORDER BY rowid DESC LIMIT 1) IN ('submitted','approved')) OR
 (NEW.state='withdrawn' AND (SELECT state FROM knowledge_event WHERE version_id=NEW.version_id AND kind='publication' ORDER BY rowid DESC LIMIT 1)='published')
),0) BEGIN SELECT RAISE(ABORT,'invalid knowledge publication transition'); END;
CREATE TRIGGER knowledge_publication_parse BEFORE INSERT ON knowledge_event WHEN NEW.kind='publication' AND NEW.state IN ('submitted','approved','published') AND (SELECT parse_status FROM knowledge_version WHERE version_id=NEW.version_id) IS NOT 'ready' BEGIN SELECT RAISE(ABORT,'knowledge original still requires parsing'); END;
