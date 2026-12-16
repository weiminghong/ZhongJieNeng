CREATE TABLE energy_trade_order_parent(
 line_id TEXT PRIMARY KEY REFERENCES energy_trade_doc_line,
 parent_id TEXT NOT NULL REFERENCES energy_trade_doc_line,CHECK(line_id<>parent_id));
CREATE INDEX energy_trade_order_children ON energy_trade_order_parent(parent_id);
CREATE TABLE energy_trade_offer(
 line_id TEXT PRIMARY KEY REFERENCES energy_trade_item_line,
 quantity_wh INTEGER NOT NULL CHECK(quantity_wh>=0),bands_json TEXT NOT NULL CHECK(json_valid(bands_json)));
CREATE TABLE energy_trade_transfer(
 id TEXT PRIMARY KEY NOT NULL,from_pool TEXT NOT NULL REFERENCES energy_trade_pool,
 to_pool TEXT NOT NULL REFERENCES energy_trade_pool,quantity_wh INTEGER NOT NULL CHECK(quantity_wh>0),
 reversal_of TEXT UNIQUE REFERENCES energy_trade_transfer,event_id INTEGER NOT NULL REFERENCES energy_action,
 CHECK(from_pool<>to_pool));
CREATE TABLE energy_trade_receipt(
 event_id INTEGER NOT NULL,purpose TEXT NOT NULL,target_key TEXT NOT NULL,
 receipt_json TEXT NOT NULL CHECK(json_valid(receipt_json)), receipt_event_id INTEGER NOT NULL REFERENCES energy_action,
 PRIMARY KEY(event_id,purpose,target_key),FOREIGN KEY(event_id,purpose,target_key) REFERENCES energy_trade_dispatch);
CREATE TRIGGER energy_trade_order_parent_update BEFORE UPDATE ON energy_trade_order_parent BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
CREATE TRIGGER energy_trade_order_parent_delete BEFORE DELETE ON energy_trade_order_parent BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
CREATE TRIGGER energy_trade_offer_update BEFORE UPDATE ON energy_trade_offer BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
CREATE TRIGGER energy_trade_offer_delete BEFORE DELETE ON energy_trade_offer BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
CREATE TRIGGER energy_trade_transfer_update BEFORE UPDATE ON energy_trade_transfer BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
CREATE TRIGGER energy_trade_transfer_delete BEFORE DELETE ON energy_trade_transfer BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
CREATE TRIGGER energy_trade_receipt_update BEFORE UPDATE ON energy_trade_receipt BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
CREATE TRIGGER energy_trade_receipt_delete BEFORE DELETE ON energy_trade_receipt BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
