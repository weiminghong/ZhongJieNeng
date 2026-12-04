"""Durable last-day flow uses explicit mocked native callers, not real weights."""
import json
import unittest
from unittest.mock import patch

from tests import test_energy_workflow as fixtures
from cecep_console import energy_simulation as simulation
from cecep_console.energy_store import opened, encoded, ident, now
from cecep_console.knowledge_core import Access


class LastDaySimulationTests(unittest.TestCase):
    def setUp(self):
        self.f = fixtures.EnergyFlow(methodName='runTest'); self.f.setUp()
    def tearDown(self): self.f.tearDown()
    def begin(self, key='begin-simulation', **extra):
        return simulation.start(self.f.db, {'source_id': self.f.sid, 'step_seconds': 1, **extra}, self.f.actor, key)
    def execute(self, job_id, caller=None):
        lease = '2099-01-01T00:00:00+00:00'
        with opened(self.f.db, write=True) as c:
            c.execute("UPDATE energy_job SET state='running',lease_until=? WHERE id=?", (lease, job_id))
            job = dict(c.execute('SELECT * FROM energy_job WHERE id=?', (job_id,)).fetchone())
        with patch('cecep_console.energy_runtime.task_access', return_value=Access(principal=self.f.actor)), patch('cecep_console.energy_runtime.native_predict', side_effect=caller or AssertionError('no real weights in fixture')) as native:
            if caller:
                with patch('cecep_console.energy_model_services._artifact', return_value={'ready': True, 'reason': 'explicit software fixture asset gate'}):
                    simulation.run_step(self.f.db, job, lease)
            else:
                simulation.run_step(self.f.db, job, lease)
        return native.call_count
    def ready_software_models(self):
        with opened(self.f.db, write=True) as c:
            for r in list(c.execute('SELECT * FROM energy_model')):
                model = dict(r); manifest = json.loads(model['manifest'])
                manifest.update(feature_names=['hour'], feature_sources={'hour': {'operation': 'calendar', 'component': 'hour'}}, feature_dtype='float32', native_artifact={'path': 'software-fixture-only.json', 'framework': 'xgboost', 'sha256': 'a'*64})
                model.update(id=ident('model'), status='callable_verified', name=model['name']+' explicit software fixture', manifest=encoded(manifest))
                c.execute('INSERT INTO energy_model VALUES('+','.join('?' for _ in model)+')', list(model.values()))
    def advance(self):
        with patch('cecep_console.energy_simulation.now', return_value='2099-01-01T00:00:00+00:00'):
            return simulation.tick(self.f.db)

    def test_default_cadence_is_one_hour_not_accelerated_whole_day(self):
        result=simulation.start(self.f.db,{'source_id':self.f.sid},self.f.actor,'normal-hourly-cadence')
        with opened(self.f.db) as c:self.assertEqual(simulation.get_session(c,result['session_id'])['step_seconds'],3600)

    def test_new_round_does_not_reuse_historical_day_predictions(self):
        result = self.begin()
        with opened(self.f.db) as c:
            ctx = simulation.current_context(c, result['session_id'])
            session = simulation.get_session(c, result['session_id'])
            self.assertEqual(ctx['day'], '2025-01-02')
            self.assertEqual(session['policy']['day_ahead_cutoff'], '2025-01-01T12:00:00+00:00')
            self.assertTrue(all(x['count'] == 0 for x in ctx['coverage']))
            self.assertTrue(all(p['predictions'][m] is None for p in ctx['points'] for m in simulation.ORDER))
            self.assertTrue(all(p['values'].get('solar_actual_mw') is None for p in ctx['points']))
        self.assertEqual(self.execute(result['job_id']), 0)
        with opened(self.f.db) as c:
            state = simulation.get_state(c, result['session_id'])
            self.assertEqual(state['state'], 'blocked'); self.assertFalse(state['prediction_complete'])
            self.assertEqual(state['successful_model_calls'], 0)

    def test_same_round_reopens_but_explicit_restart_has_independent_identity(self):
        first = self.begin()
        self.assertEqual(self.begin(), first)
        self.assertEqual(self.begin('open-existing-round')['session_id'], first['session_id'])
        second = self.begin('new-independent-round', restart=True)
        self.assertNotEqual(first['session_id'], second['session_id'])
        self.assertNotEqual(first['job_id'], second['job_id'])

    def test_models_are_frozen_and_do_not_follow_later_registration(self):
        first = self.begin()
        with opened(self.f.db) as c: original = simulation.get_session(c, first['session_id'])['model_ids']
        self.ready_software_models()
        with opened(self.f.db) as c: self.assertEqual(simulation.get_session(c, first['session_id'])['model_ids'], original)
        second = self.begin('models-on-new-round', restart=True)
        with opened(self.f.db) as c: self.assertNotEqual(simulation.get_session(c, second['session_id'])['model_ids'], original)

    def test_tick_waits_for_job_and_advances_only_one_disclosure_event(self):
        first = self.begin(); self.assertEqual(self.advance()['submitted'], 0)
        self.execute(first['job_id']); self.assertEqual(self.advance()['submitted'], 1)
        with opened(self.f.db) as c:
            state = simulation.get_state(c, first['session_id'])
            self.assertEqual(state['business_time'], '2025-01-02T00:00:00+00:00')
            self.assertEqual(state['state'], 'queued')
            self.assertEqual(c.execute("SELECT count(*) FROM energy_run WHERE origin='inference'").fetchone()[0], 0)

    def test_pause_and_retry_preserve_original_event_and_failed_receipt(self):
        first = self.begin()
        with opened(self.f.db) as c: state = simulation.get_state(c, first['session_id'])
        simulation.control(self.f.db, first['session_id'], {'paused':True,'expected_revision':state['revision']}, self.f.actor, 'pause-fixed-round')
        with opened(self.f.db, write=True) as c:
            payload = c.execute('SELECT payload_json FROM energy_job WHERE id=?', (first['job_id'],)).fetchone()[0]
            c.execute("UPDATE energy_job SET state='failed',error='explicit software failure' WHERE id=?", (first['job_id'],))
            c.execute('INSERT INTO energy_job_event(job_id,at,state,message) VALUES(?,?,?,?)', (first['job_id'],now(),'failed','explicit software failure'))
        result = simulation.retry(self.f.db, first['session_id'], {'expected_revision':state['revision']}, self.f.actor, 'retry-original-round')
        self.assertEqual(result['job_id'], first['job_id'])
        with opened(self.f.db) as c:
            self.assertEqual(c.execute('SELECT payload_json FROM energy_job WHERE id=?', (first['job_id'],)).fetchone()[0], payload)
            self.assertEqual(c.execute("SELECT count(*) FROM energy_job_event WHERE job_id=? AND state='failed'", (first['job_id'],)).fetchone()[0], 1)
        self.execute(first['job_id'])
        self.assertEqual(self.advance()['submitted'], 0)

    def test_existing_worker_accepts_one_event_without_claiming_predictions(self):
        from cecep_console.energy_runtime import run_one
        result = self.begin()
        with patch('cecep_console.energy_runtime.task_access', return_value=Access(principal=self.f.actor)):
            self.assertTrue(run_one(self.f.db))
        with opened(self.f.db) as c:
            job = c.execute('SELECT * FROM energy_job WHERE id=?', (result['job_id'],)).fetchone()
            state = simulation.get_state(c, result['session_id'])
            self.assertEqual(job['state'], 'succeeded')
            self.assertFalse(json.loads(job['result_json'])['model_results_complete'])
            self.assertEqual(state['state'], 'blocked')
            self.assertEqual(state['successful_model_calls'], 0)

    def test_forecast_lane_is_not_blocked_by_an_older_text_report(self):
        from cecep_console.energy_runtime import run_one
        with opened(self.f.db,write=True) as c:
            report=ident('job');stamp=now()
            c.execute("INSERT INTO energy_job VALUES(?,?,?,?,?,?,'pending',NULL,NULL,0,NULL)",(report,stamp,stamp,self.f.actor,'older-language-report',encoded({'kind':'report','body':{}})))
        first=self.begin()
        with patch('cecep_console.energy_runtime.task_access',return_value=Access(principal=self.f.actor)):
            self.assertTrue(run_one(self.f.db,lane='forecasts'))
        with opened(self.f.db) as c:
            self.assertEqual(c.execute('SELECT state FROM energy_job WHERE id=?',(report,)).fetchone()[0],'pending')
            self.assertEqual(c.execute('SELECT state FROM energy_job WHERE id=?',(first['job_id'],)).fetchone()[0],'succeeded')

    def test_analysis_lane_does_not_claim_a_pending_forecast_event(self):
        from cecep_console.energy_runtime import run_one
        first=self.begin()
        self.assertFalse(run_one(self.f.db,lane='analysis'))
        with opened(self.f.db) as c:self.assertEqual(c.execute('SELECT state FROM energy_job WHERE id=?',(first['job_id'],)).fetchone()[0],'pending')

    def test_native_fixture_uses_current_baseline_and_retains_previous_points(self):
        self.ready_software_models(); first = self.begin()
        def native(model, root, matrix):
            return [100+x[0] if model['module']=='pv_day' else 10 if model['module']=='price_day' else -5 if model['module']=='pv_update' else 2 for x in matrix]
        self.assertEqual(self.execute(first['job_id'], native), 2)
        with opened(self.f.db) as c:
            traces=[json.loads(r['detail']) for r in c.execute("SELECT detail FROM energy_action WHERE kind='scheduled_prediction_skill_executed' AND object_id=?",(first['job_id'],))]
        self.assertEqual(len(traces),2)
        for trace in traces:
            self.assertEqual(trace['skill'],'prediction_execution')
            self.assertEqual(trace['physical_model_calls'],1);self.assertEqual(trace['provider_calls'],0)
            self.assertEqual([x['state'] for x in trace['tools'] if x['tool'] in ('execute_prediction','read_prediction_receipt')],['succeeded','succeeded'])
        self.advance()
        with opened(self.f.db) as c: queued = simulation.get_state(c, first['session_id'])
        self.assertEqual(self.execute(queued['job_id'], native), 2)
        with opened(self.f.db) as c:
            state = simulation.get_state(c, first['session_id'])
            old = [dict(r) for r in c.execute('SELECT * FROM energy_prediction WHERE run_id=?', (state['runs']['pv_update'],))]
            self.assertFalse(state['prediction_complete'])
            self.assertEqual(state['output_counts']['pv_update'], 1)
        self.advance()
        with opened(self.f.db) as c: queued = simulation.get_state(c, first['session_id'])
        self.execute(queued['job_id'], native)
        with opened(self.f.db) as c:
            state = simulation.get_state(c, first['session_id'])
            updated = [dict(r) for r in c.execute('SELECT * FROM energy_prediction WHERE run_id=? ORDER BY start_at', (state['runs']['pv_update'],))]
            self.assertEqual(updated[0]['predicted'], old[0]['predicted'])
            self.assertEqual(updated[1]['baseline_value'], 101)
            self.assertEqual(updated[1]['correction'], -5)
            self.assertEqual(updated[1]['predicted'], 96)
            self.assertEqual(state['successful_model_calls'], 6)
            self.assertEqual(state['output_counts']['pv_update'], 2)
            self.assertFalse(simulation.current_context(c, first['session_id'])['simulation']['historical_outputs_used'])


if __name__ == '__main__': unittest.main()
