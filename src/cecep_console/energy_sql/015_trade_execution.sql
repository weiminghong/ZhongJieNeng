CREATE TABLE energy_trade_allocation(
 id TEXT PRIMARY KEY NOT NULL, line_id TEXT NOT NULL REFERENCES energy_trade_doc_line,
 effect_id TEXT NOT NULL REFERENCES energy_trade_effect,
 quantity_wh INTEGER NOT NULL CHECK(quantity_wh<>0), reversal_of TEXT REFERENCES energy_trade_allocation,
 event_id INTEGER NOT NULL REFERENCES energy_action,
 CHECK((quantity_wh<0)=(reversal_of IS NOT NULL)));
CREATE INDEX energy_trade_match ON energy_trade_allocation(line_id,effect_id,event_id);
CREATE TABLE energy_trade_calc(
 id TEXT PRIMARY KEY NOT NULL, scope_id TEXT NOT NULL REFERENCES energy_trade_scope,
 slot_id TEXT NOT NULL REFERENCES energy_trade_slot, bill_line TEXT NOT NULL REFERENCES energy_trade_doc_line,
 amount_minor INTEGER NOT NULL, difference_minor INTEGER NOT NULL,
 inputs_json TEXT NOT NULL CHECK(json_valid(inputs_json)), event_id INTEGER NOT NULL REFERENCES energy_action,
 UNIQUE(scope_id,bill_line));
CREATE TABLE energy_trade_issue_event(
 calc_id TEXT NOT NULL REFERENCES energy_trade_calc, rev INTEGER NOT NULL, state TEXT NOT NULL,
 proof_id TEXT NOT NULL REFERENCES energy_trade_calc,actor TEXT NOT NULL,reason TEXT NOT NULL,
 event_id INTEGER NOT NULL REFERENCES energy_action, PRIMARY KEY(calc_id,rev));
CREATE TABLE energy_trade_line_link(
 id TEXT PRIMARY KEY NOT NULL, payment_id TEXT NOT NULL REFERENCES energy_trade_doc_line,
 bill_id TEXT NOT NULL REFERENCES energy_trade_doc_line, amount_minor INTEGER NOT NULL CHECK(amount_minor<>0),
 reversal_of TEXT REFERENCES energy_trade_line_link,event_id INTEGER NOT NULL REFERENCES energy_action);
CREATE TABLE energy_trade_dispatch(
 event_id INTEGER NOT NULL REFERENCES energy_action,scope_id TEXT NOT NULL REFERENCES energy_trade_scope,
 purpose TEXT NOT NULL,target_key TEXT NOT NULL,input_hash TEXT NOT NULL,
 PRIMARY KEY(event_id,purpose,target_key));
CREATE TABLE energy_trade_task_event(
 event_id INTEGER NOT NULL REFERENCES energy_action,purpose TEXT NOT NULL,target_key TEXT NOT NULL,
 attempt INTEGER NOT NULL CHECK(attempt>0),state TEXT NOT NULL,
 receipt_event_id INTEGER NOT NULL REFERENCES energy_action,
 PRIMARY KEY(event_id,purpose,target_key,receipt_event_id),
 FOREIGN KEY(event_id,purpose,target_key) REFERENCES energy_trade_dispatch);
CREATE TRIGGER energy_trade_allocation_update BEFORE UPDATE ON energy_trade_allocation BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
CREATE TRIGGER energy_trade_allocation_delete BEFORE DELETE ON energy_trade_allocation BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
CREATE TRIGGER energy_trade_calc_update BEFORE UPDATE ON energy_trade_calc BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
CREATE TRIGGER energy_trade_calc_delete BEFORE DELETE ON energy_trade_calc BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
CREATE TRIGGER energy_trade_issue_event_update BEFORE UPDATE ON energy_trade_issue_event BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
CREATE TRIGGER energy_trade_issue_event_delete BEFORE DELETE ON energy_trade_issue_event BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
CREATE TRIGGER energy_trade_line_link_update BEFORE UPDATE ON energy_trade_line_link BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
CREATE TRIGGER energy_trade_line_link_delete BEFORE DELETE ON energy_trade_line_link BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
CREATE TRIGGER energy_trade_dispatch_update BEFORE UPDATE ON energy_trade_dispatch BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
CREATE TRIGGER energy_trade_dispatch_delete BEFORE DELETE ON energy_trade_dispatch BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
CREATE TRIGGER energy_trade_task_event_update BEFORE UPDATE ON energy_trade_task_event BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
CREATE TRIGGER energy_trade_task_event_delete BEFORE DELETE ON energy_trade_task_event BEGIN SELECT RAISE(ABORT,'immutable trade record'); END;
