CREATE TABLE product_command(request_key TEXT PRIMARY KEY,principal TEXT NOT NULL,request_hash TEXT NOT NULL,result_json TEXT NOT NULL CHECK(json_valid(result_json)),created_at TEXT NOT NULL);
CREATE TRIGGER product_command_no_update BEFORE UPDATE ON product_command BEGIN SELECT RAISE(ABORT,'append-only product command'); END;
CREATE TRIGGER product_command_no_delete BEFORE DELETE ON product_command BEGIN SELECT RAISE(ABORT,'append-only product command'); END;
