CREATE TABLE energy_project_document(id TEXT PRIMARY KEY,source_id TEXT NOT NULL REFERENCES energy_source(id),knowledge_version_id TEXT NOT NULL,title TEXT NOT NULL,metadata_json TEXT NOT NULL CHECK(json_valid(metadata_json)),UNIQUE(source_id,knowledge_version_id));
CREATE TRIGGER energy_project_document_no_update BEFORE UPDATE ON energy_project_document BEGIN SELECT RAISE(ABORT,'append-only energy record'); END;
CREATE TRIGGER energy_project_document_no_delete BEFORE DELETE ON energy_project_document BEGIN SELECT RAISE(ABORT,'append-only energy record'); END;
