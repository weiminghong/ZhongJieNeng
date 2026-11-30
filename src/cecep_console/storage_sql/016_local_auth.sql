CREATE TABLE auth_account (
 user_id TEXT PRIMARY KEY, username TEXT NOT NULL UNIQUE, display_name TEXT NOT NULL,
 password_hash TEXT NOT NULL, active INTEGER NOT NULL CHECK(active IN (0,1)), created_at TEXT NOT NULL
);
CREATE TABLE auth_session (
 token_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES auth_account(user_id),
 created_at TEXT NOT NULL, expires_at TEXT NOT NULL, revoked INTEGER NOT NULL CHECK(revoked IN (0,1))
);
CREATE INDEX auth_session_user ON auth_session(user_id,expires_at);
CREATE TABLE auth_event (
 event_id TEXT PRIMARY KEY, user_id TEXT REFERENCES auth_account(user_id),
 kind TEXT NOT NULL, subject_hash TEXT NOT NULL, client_hash TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE INDEX auth_event_rate ON auth_event(kind,subject_hash,created_at);
CREATE TRIGGER auth_event_update BEFORE UPDATE ON auth_event BEGIN SELECT RAISE(ABORT,'immutable account audit'); END;
CREATE TRIGGER auth_event_delete BEFORE DELETE ON auth_event BEGIN SELECT RAISE(ABORT,'immutable account audit'); END;
