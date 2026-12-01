CREATE TABLE business_usage_assessment (
 assessment_id TEXT PRIMARY KEY,
 object_id TEXT NOT NULL REFERENCES ml_object(object_id),
 classification TEXT NOT NULL,
 notice TEXT NOT NULL,
 original_payload_json TEXT NOT NULL CHECK(json_valid(original_payload_json)),
 created_at TEXT NOT NULL
);
INSERT INTO business_usage_assessment
 SELECT 'historical-usage:' || object_id,object_id,'legacy_unverified_research',
 '历史研究假设，未具备正式经营适用资格；原始金额与参数保持不变。缺少逐次假设确认、场站资格、合同回执、计量、适用费用及官方账单。',
 payload_json,strftime('%Y-%m-%dT%H:%M:%fZ','now')
 FROM ml_object WHERE kind IN ('business_plan','business_settlement','scenario');
CREATE INDEX business_usage_object ON business_usage_assessment(object_id);
CREATE TRIGGER business_usage_no_update BEFORE UPDATE ON business_usage_assessment BEGIN SELECT RAISE(ABORT,'immutable business usage assessment'); END;
CREATE TRIGGER business_usage_no_delete BEFORE DELETE ON business_usage_assessment BEGIN SELECT RAISE(ABORT,'immutable business usage assessment'); END;
