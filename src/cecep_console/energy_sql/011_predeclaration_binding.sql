-- Extend the existing binding guard for a separately registered pre-clear forecast.
DROP TRIGGER energy_site_state_guard;
CREATE TRIGGER energy_site_state_guard BEFORE INSERT ON energy_site_cycle_state BEGIN
 SELECT CASE WHEN NOT EXISTS(SELECT 1 FROM energy_action a WHERE a.id=NEW.state_action_id
 AND a.kind='last_day_session_state_v1' AND a.object_id=NEW.session_id
 AND json_extract(a.detail,'$.session_id')=NEW.session_id AND json_extract(a.detail,'$.revision')=NEW.revision
 AND json_extract(a.detail,'$.business_time')=NEW.business_time)
 THEN RAISE(ABORT,'invalid pilot state binding') END;
 SELECT CASE WHEN NEW.pv_day_run_id IS NOT (SELECT coalesce(json_extract(s.detail,'$.runs.pv_day'),json_extract(a.detail,'$.fixed_day_ahead_runs.pv_day')) FROM energy_site_cycle c JOIN energy_action a ON a.id=c.session_action_id JOIN energy_action s ON s.id=NEW.state_action_id WHERE c.session_id=NEW.session_id)
 OR NEW.price_day_run_id IS NOT (SELECT coalesce(json_extract(s.detail,'$.runs.price_day'),json_extract(a.detail,'$.fixed_day_ahead_runs.price_day')) FROM energy_site_cycle c JOIN energy_action a ON a.id=c.session_action_id JOIN energy_action s ON s.id=NEW.state_action_id WHERE c.session_id=NEW.session_id)
 OR NEW.pv_update_run_id IS NOT (SELECT json_extract(detail,'$.runs.pv_update') FROM energy_action WHERE id=NEW.state_action_id)
 OR NEW.price_update_run_id IS NOT (SELECT json_extract(detail,'$.runs.price_update') FROM energy_action WHERE id=NEW.state_action_id)
 THEN RAISE(ABORT,'pilot run set differs from saved state') END;
 SELECT CASE WHEN NEW.pv_day_run_id IS NOT NULL AND NOT EXISTS(
 SELECT 1 FROM energy_run r JOIN energy_site_cycle c ON c.session_id=NEW.session_id JOIN energy_site_source_binding b ON b.id=c.source_binding_id JOIN energy_action a ON a.id=c.session_action_id
 WHERE r.id=NEW.pv_day_run_id AND r.source_id=b.source_id AND r.day=c.day AND r.module='pv_day'
 AND julianday(r.cutoff_at)<=julianday(json_extract(a.detail,'$.policy.day_ahead_cutoff')) AND r.model_id=json_extract(a.detail,'$.model_ids.pv_day')
 AND ((r.origin='inference' AND json_extract(r.input_json,'$.session_id')=NEW.session_id) OR (r.origin='recorded' AND r.id=json_extract(a.detail,'$.fixed_day_ahead_runs.pv_day'))))
 THEN RAISE(ABORT,'invalid pilot power baseline') END;
 SELECT CASE WHEN NEW.price_day_run_id IS NOT NULL AND NOT EXISTS(
 SELECT 1 FROM energy_run r JOIN energy_site_cycle c ON c.session_id=NEW.session_id JOIN energy_site_source_binding b ON b.id=c.source_binding_id JOIN energy_action a ON a.id=c.session_action_id
 WHERE r.id=NEW.price_day_run_id AND r.source_id=b.source_id AND r.day=c.day AND r.module='price_day'
 AND julianday(r.cutoff_at)<=julianday(json_extract(a.detail,'$.policy.day_ahead_cutoff')) AND r.model_id=json_extract(a.detail,'$.model_ids.price_day')
 AND ((r.origin='inference' AND json_extract(r.input_json,'$.session_id')=NEW.session_id) OR (r.origin='recorded' AND r.id=json_extract(a.detail,'$.fixed_day_ahead_runs.price_day'))))
 THEN RAISE(ABORT,'invalid pilot price baseline') END;
 SELECT CASE WHEN NEW.pv_update_run_id IS NOT NULL AND NOT EXISTS(
 SELECT 1 FROM energy_run r JOIN energy_site_cycle c ON c.session_id=NEW.session_id JOIN energy_site_source_binding b ON b.id=c.source_binding_id JOIN energy_action a ON a.id=c.session_action_id
 WHERE r.id=NEW.pv_update_run_id AND r.source_id=b.source_id AND r.day=c.day AND r.module='pv_update'
 AND julianday(r.cutoff_at)<=julianday(NEW.business_time) AND r.model_id=json_extract(a.detail,'$.model_ids.pv_update') AND r.origin='inference'
 AND json_extract(r.input_json,'$.session_id')=NEW.session_id AND r.baseline_id=NEW.pv_day_run_id)
 THEN RAISE(ABORT,'invalid pilot power revision') END;
 SELECT CASE WHEN NEW.price_update_run_id IS NOT NULL AND NOT EXISTS(
 SELECT 1 FROM energy_run r JOIN energy_site_cycle c ON c.session_id=NEW.session_id JOIN energy_site_source_binding b ON b.id=c.source_binding_id JOIN energy_action a ON a.id=c.session_action_id
 WHERE r.id=NEW.price_update_run_id AND r.source_id=b.source_id AND r.day=c.day AND r.module='price_update'
 AND julianday(r.cutoff_at)<=julianday(NEW.business_time) AND r.origin='inference'
 AND (r.model_id=json_extract(a.detail,'$.model_ids.price_update') OR (
 json_extract(r.input_json,'$.stage')='pre_declaration'
 AND julianday(r.cutoff_at)=julianday(json_extract(a.detail,'$.policy.day_ahead_cutoff'))
 AND julianday(r.cutoff_at)<julianday(json_extract(a.detail,'$.policy.da_clearing_batch'))
 AND EXISTS(SELECT 1 FROM energy_model m WHERE m.id=r.model_id AND m.source_id=b.source_id AND m.module='price_update'
 AND json_extract(m.manifest,'$.joint_role')='price_predeclaration'
 AND json_extract(m.manifest,'$.joint_graph_key')=json_extract(a.detail,'$.joint_graph_key')
 AND json_extract(r.input_json,'$.joint_graph_key')=json_extract(a.detail,'$.joint_graph_key'))))
 AND json_extract(r.input_json,'$.session_id')=NEW.session_id AND r.baseline_id=NEW.price_day_run_id)
 THEN RAISE(ABORT,'invalid pilot price revision') END;
END;
