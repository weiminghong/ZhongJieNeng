-- Facts remain source-isolated. A verified global policy definition is reusable.
DROP TRIGGER op_link_scope;
CREATE TRIGGER op_link_scope BEFORE INSERT ON op_link WHEN NOT EXISTS(
 SELECT 1 FROM op_record a JOIN op_record b ON b.record_id=NEW.target_id WHERE a.record_id=NEW.source_id
 AND (
  (a.source_kind=b.source_kind AND (a.profile_id IS b.profile_id OR b.record_id=a.profile_id OR b.record_id=a.profile_version_id OR (b.kind='rule' AND b.profile_id IS NULL)))
  OR (
   a.source_kind='actual_declared' AND b.source_kind='public_reference' AND b.kind='rule' AND b.profile_id IS NULL
   AND (SELECT e.state FROM op_event e WHERE e.record_id=b.record_id ORDER BY e.rowid DESC LIMIT 1)='approved'
   AND json_array_length(json_extract(b.payload_json,'$.clause_ids'))>0
   AND NOT EXISTS (
    SELECT 1 FROM json_each(b.payload_json,'$.clause_ids') cid WHERE NOT EXISTS (
     SELECT 1 FROM policy_clause_review r JOIN knowledge_clause c ON c.clause_id=r.clause_id JOIN knowledge_version v ON v.version_id=c.version_id
     WHERE r.rule_id=b.record_id AND r.clause_id=cid.value AND r.decision='executable'
     AND r.clause_hash=c.text_hash
     AND r.rowid=(SELECT MAX(x.rowid) FROM policy_clause_review x WHERE x.clause_id=r.clause_id)
     AND v.authority='official' AND v.environment='research'
     AND (SELECT e.state FROM knowledge_event e WHERE e.version_id=v.version_id AND e.kind='publication' ORDER BY e.rowid DESC LIMIT 1)='published'
    )
   )
  )
 )
) BEGIN SELECT RAISE(ABORT,'operating relation scope mismatch'); END;
