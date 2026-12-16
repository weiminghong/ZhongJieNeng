CREATE TABLE energy_trade_document(
 id TEXT PRIMARY KEY NOT NULL, book_id TEXT NOT NULL REFERENCES energy_trade_book,
 kind TEXT NOT NULL, issuer TEXT NOT NULL, external_key TEXT NOT NULL, UNIQUE(book_id,kind,issuer,external_key));
CREATE TABLE energy_trade_doc_rev(
 id TEXT PRIMARY KEY NOT NULL, doc_id TEXT NOT NULL REFERENCES energy_trade_document,
 rev INTEGER NOT NULL CHECK(rev>0), prev_id TEXT REFERENCES energy_trade_doc_rev,
 content_hash TEXT NOT NULL, original_json TEXT NOT NULL CHECK(json_valid(original_json)),
 event_id INTEGER NOT NULL REFERENCES energy_action, UNIQUE(doc_id,rev));
CREATE TABLE energy_trade_doc_status(
 doc_rev_id TEXT NOT NULL REFERENCES energy_trade_doc_rev, reviewer TEXT NOT NULL,
 state TEXT NOT NULL CHECK(state IN ('approved','rejected')), reason TEXT NOT NULL,
 event_id INTEGER NOT NULL REFERENCES energy_action, PRIMARY KEY(doc_rev_id));
CREATE TABLE energy_trade_doc_line(
 id TEXT PRIMARY KEY NOT NULL, doc_rev_id TEXT NOT NULL REFERENCES energy_trade_doc_rev,
 line_no INTEGER NOT NULL, slot_id TEXT NOT NULL REFERENCES energy_trade_slot,
 quantity_wh INTEGER CHECK(quantity_wh>=0), price_micro INTEGER, amount_minor INTEGER, currency TEXT,
 UNIQUE(doc_rev_id,line_no));
CREATE TABLE energy_trade_pool(
 id TEXT PRIMARY KEY NOT NULL,scope_id TEXT NOT NULL REFERENCES energy_trade_scope,
 doc_id TEXT NOT NULL REFERENCES energy_trade_document,
 resource_kind TEXT NOT NULL CHECK(resource_kind IN ('physical','green','financial')),
 bucket_key TEXT NOT NULL,UNIQUE(doc_id,resource_kind,bucket_key));
CREATE TABLE energy_trade_limit_rev(
 id TEXT PRIMARY KEY NOT NULL,pool_id TEXT NOT NULL REFERENCES energy_trade_pool,
 rev INTEGER NOT NULL,doc_rev_id TEXT NOT NULL REFERENCES energy_trade_doc_status(doc_rev_id),
 start_us INTEGER NOT NULL,end_us INTEGER NOT NULL CHECK(end_us>start_us),
 cap_wh INTEGER NOT NULL CHECK(typeof(cap_wh)='integer' AND cap_wh>=0),
 event_id INTEGER NOT NULL REFERENCES energy_action,UNIQUE(pool_id,rev));
CREATE TRIGGER energy_trade_limit_guard BEFORE INSERT ON energy_trade_limit_rev
 WHEN NOT EXISTS(SELECT 1 FROM energy_trade_pool p JOIN energy_trade_doc_rev r ON r.doc_id=p.doc_id
 JOIN energy_trade_doc_status s ON s.doc_rev_id=r.id WHERE p.id=NEW.pool_id AND r.id=NEW.doc_rev_id AND s.state='approved')
 BEGIN SELECT RAISE(ABORT,'invalid limit basis'); END;
CREATE TRIGGER energy_trade_document_update BEFORE UPDATE ON energy_trade_document BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
CREATE TRIGGER energy_trade_document_delete BEFORE DELETE ON energy_trade_document BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
CREATE TRIGGER energy_trade_doc_rev_update BEFORE UPDATE ON energy_trade_doc_rev BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
CREATE TRIGGER energy_trade_doc_rev_delete BEFORE DELETE ON energy_trade_doc_rev BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
CREATE TRIGGER energy_trade_doc_status_update BEFORE UPDATE ON energy_trade_doc_status BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
CREATE TRIGGER energy_trade_doc_status_delete BEFORE DELETE ON energy_trade_doc_status BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
CREATE TRIGGER energy_trade_doc_line_update BEFORE UPDATE ON energy_trade_doc_line BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
CREATE TRIGGER energy_trade_doc_line_delete BEFORE DELETE ON energy_trade_doc_line BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
CREATE TRIGGER energy_trade_pool_update BEFORE UPDATE ON energy_trade_pool BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
CREATE TRIGGER energy_trade_pool_delete BEFORE DELETE ON energy_trade_pool BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
CREATE TRIGGER energy_trade_limit_rev_update BEFORE UPDATE ON energy_trade_limit_rev BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
CREATE TRIGGER energy_trade_limit_rev_delete BEFORE DELETE ON energy_trade_limit_rev BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
