-- Persist bounded agent work in the existing immutable object/event ledger.
CREATE INDEX agent_task_queue ON ml_object(created_at) WHERE kind='agent_business_task';
CREATE TRIGGER agent_business_task_scope BEFORE INSERT ON ml_object WHEN NEW.kind='agent_business_task' AND (
 json_extract(NEW.payload_json,'$.environment') IS NOT 'research' OR
 json_extract(NEW.payload_json,'$.request.task_type') NOT IN ('knowledge_query','research_workflow') OR
 (NEW.parent_id IS NOT NULL AND NOT EXISTS(SELECT 1 FROM ml_object p WHERE p.object_id=NEW.parent_id AND p.kind='agent_business_task' AND json_extract(p.payload_json,'$.source_key')=json_extract(NEW.payload_json,'$.source_key')))
) BEGIN SELECT RAISE(ABORT,'agent task scope mismatch'); END;
