-- Immutable operating records; existing research and raw migrations remain untouched.
CREATE TABLE op_original (
 original_id TEXT PRIMARY KEY, filename TEXT NOT NULL, relative_path TEXT NOT NULL,
 sha256 TEXT NOT NULL, bytes INTEGER NOT NULL CHECK(bytes>0 AND bytes<=8388608),
 principal TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE op_record (
 record_id TEXT PRIMARY KEY, kind TEXT NOT NULL,
 profile_id TEXT REFERENCES op_record(record_id), profile_version_id TEXT REFERENCES op_record(record_id), parent_id TEXT REFERENCES op_record(record_id),
 source_kind TEXT NOT NULL CHECK(source_kind IN ('actual_declared','public_reference','synthetic')),
 name TEXT NOT NULL, payload_json TEXT NOT NULL CHECK(json_valid(payload_json)),
 original_id TEXT REFERENCES op_original(original_id), principal TEXT NOT NULL,
 actor TEXT NOT NULL, reason TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE INDEX op_record_scope ON op_record(profile_id,kind,created_at);
CREATE TABLE op_link (
 source_id TEXT NOT NULL REFERENCES op_record(record_id), target_id TEXT NOT NULL REFERENCES op_record(record_id),
 relation TEXT NOT NULL, PRIMARY KEY(source_id,target_id,relation)
);
CREATE TABLE op_event (
 event_id TEXT PRIMARY KEY, record_id TEXT NOT NULL REFERENCES op_record(record_id),
 state TEXT NOT NULL, detail_json TEXT NOT NULL CHECK(json_valid(detail_json)),
 principal TEXT NOT NULL, actor TEXT NOT NULL, reason TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE INDEX op_event_record ON op_event(record_id,created_at);
CREATE TABLE op_request (
 request_key TEXT PRIMARY KEY, request_hash TEXT NOT NULL, principal TEXT NOT NULL,
 response_json TEXT NOT NULL CHECK(json_valid(response_json)), created_at TEXT NOT NULL
);
CREATE TRIGGER op_profile_scope BEFORE INSERT ON op_record WHEN NEW.profile_id IS NOT NULL AND NOT EXISTS(
 SELECT 1 FROM op_record p WHERE p.record_id=NEW.profile_id AND p.kind='profile' AND p.parent_id IS NULL AND p.source_kind=NEW.source_kind
) BEGIN SELECT RAISE(ABORT,'operating profile scope mismatch'); END;
CREATE TRIGGER op_parent_scope BEFORE INSERT ON op_record WHEN NEW.parent_id IS NOT NULL AND NOT EXISTS(
 SELECT 1 FROM op_record p WHERE p.record_id=NEW.parent_id AND p.kind=NEW.kind AND p.source_kind=NEW.source_kind AND p.profile_id IS NEW.profile_id
) BEGIN SELECT RAISE(ABORT,'operating revision scope mismatch'); END;
CREATE TRIGGER op_link_scope BEFORE INSERT ON op_link WHEN NOT EXISTS(
 SELECT 1 FROM op_record a JOIN op_record b ON b.record_id=NEW.target_id WHERE a.record_id=NEW.source_id
 AND a.source_kind=b.source_kind AND (a.profile_id IS b.profile_id OR b.record_id=a.profile_id OR b.record_id=a.profile_version_id OR (b.kind='rule' AND b.profile_id IS NULL))
) BEGIN SELECT RAISE(ABORT,'operating relation scope mismatch'); END;
CREATE TRIGGER op_original_update_immutable BEFORE UPDATE ON op_original BEGIN SELECT RAISE(ABORT,'immutable operating evidence'); END;
CREATE TRIGGER op_original_delete_immutable BEFORE DELETE ON op_original BEGIN SELECT RAISE(ABORT,'immutable operating evidence'); END;
CREATE TRIGGER op_record_update_immutable BEFORE UPDATE ON op_record BEGIN SELECT RAISE(ABORT,'immutable operating evidence'); END;
CREATE TRIGGER op_record_delete_immutable BEFORE DELETE ON op_record BEGIN SELECT RAISE(ABORT,'immutable operating evidence'); END;
CREATE TRIGGER op_link_update_immutable BEFORE UPDATE ON op_link BEGIN SELECT RAISE(ABORT,'immutable operating evidence'); END;
CREATE TRIGGER op_link_delete_immutable BEFORE DELETE ON op_link BEGIN SELECT RAISE(ABORT,'immutable operating evidence'); END;
CREATE TRIGGER op_event_update_immutable BEFORE UPDATE ON op_event BEGIN SELECT RAISE(ABORT,'immutable operating evidence'); END;
CREATE TRIGGER op_event_delete_immutable BEFORE DELETE ON op_event BEGIN SELECT RAISE(ABORT,'immutable operating evidence'); END;
CREATE TRIGGER op_request_update_immutable BEFORE UPDATE ON op_request BEGIN SELECT RAISE(ABORT,'immutable operating evidence'); END;
CREATE TRIGGER op_request_delete_immutable BEFORE DELETE ON op_request BEGIN SELECT RAISE(ABORT,'immutable operating evidence'); END;

CREATE TABLE op_command (
 command_key TEXT PRIMARY KEY, request_hash TEXT NOT NULL, record_id TEXT NOT NULL REFERENCES op_record(record_id),
 action TEXT NOT NULL, principal TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE op_command_result (
 command_key TEXT PRIMARY KEY REFERENCES op_command(command_key), succeeded INTEGER NOT NULL CHECK(succeeded IN (0,1)),
 response_json TEXT NOT NULL CHECK(json_valid(response_json)), created_at TEXT NOT NULL
);
CREATE TRIGGER op_command_update_immutable BEFORE UPDATE ON op_command BEGIN SELECT RAISE(ABORT,'immutable operating action evidence'); END;
CREATE TRIGGER op_command_delete_immutable BEFORE DELETE ON op_command BEGIN SELECT RAISE(ABORT,'immutable operating action evidence'); END;
CREATE TRIGGER op_command_result_update_immutable BEFORE UPDATE ON op_command_result BEGIN SELECT RAISE(ABORT,'immutable operating action evidence'); END;
CREATE TRIGGER op_command_result_delete_immutable BEFORE DELETE ON op_command_result BEGIN SELECT RAISE(ABORT,'immutable operating action evidence'); END;

CREATE TRIGGER op_profile_version_scope BEFORE INSERT ON op_record WHEN NEW.profile_version_id IS NOT NULL AND NOT EXISTS(
 WITH RECURSIVE ancestors(record_id,parent_id,kind,source_kind) AS (
  SELECT record_id,parent_id,kind,source_kind FROM op_record WHERE record_id=NEW.profile_version_id
  UNION ALL SELECT p.record_id,p.parent_id,p.kind,p.source_kind FROM op_record p JOIN ancestors a ON p.record_id=a.parent_id
 ) SELECT 1 FROM ancestors WHERE record_id=NEW.profile_id AND kind='profile' AND source_kind=NEW.source_kind
) BEGIN SELECT RAISE(ABORT,'operating profile version mismatch'); END;
