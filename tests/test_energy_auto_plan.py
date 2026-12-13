"""Automatic-draft controls use isolated software data and no real model calls."""
import json
import os
import unittest
from unittest.mock import patch

from cecep_console import energy_auto_plan as automatic
from cecep_console import energy_simulation as simulation
from cecep_console.energy_store import opened, action, encoded, ident, now
from cecep_console.energy_workflow import create_plan
from tests import test_energy_workflow as fixtures


class AutoPlanTests(unittest.TestCase):
    def setUp(self):
        self.f = fixtures.EnergyFlow(methodName='runTest')
        self.f.setUp()

    def tearDown(self):
        self.f.tearDown()

    def setting(self):
        with opened(self.f.db) as c:
            return automatic.read(c, self.f.sid)

    def change(self, enabled, key):
        return automatic.update(self.f.db, self.f.sid,
                                {'enabled': enabled, 'expected_revision': self.setting()['revision']}, self.f.actor, key)

    def test_default_on_persists_across_connections_and_daily_rounds(self):
        self.assertEqual(self.setting(), {'enabled': True, 'revision': 0})
        saved = self.change(False, 'auto-plan-off')
        simulation.start(self.f.db, {'source_id': self.f.sid, 'step_seconds': 1}, self.f.actor, 'next-daily-round')
        self.assertEqual(self.setting(), saved)
        with opened(self.f.db) as c:
            sid = simulation.latest_session(c, self.f.sid)['id']
            self.assertFalse(simulation.current_context(c, sid)['simulation']['auto_plan']['enabled'])

    def test_idempotence_stale_write_and_strict_types(self):
        body = {'enabled': False, 'expected_revision': 0}
        first = automatic.update(self.f.db, self.f.sid, body, self.f.actor, 'same-switch-command')
        self.assertEqual(automatic.update(self.f.db, self.f.sid, body, self.f.actor, 'same-switch-command'), first)
        with self.assertRaisesRegex(ValueError, '已变化'):
            automatic.update(self.f.db, self.f.sid, {'enabled': True, 'expected_revision': 0}, self.f.actor, 'stale-switch-command')
        with self.assertRaises(ValueError):
            automatic.update(self.f.db, self.f.sid, {'enabled': 0, 'expected_revision': first['revision']}, self.f.actor, 'invalid-switch-command')
        with self.assertRaises(ValueError):
            automatic.update(self.f.db, self.f.sid, {'enabled': True, 'expected_revision': True}, self.f.actor, 'invalid-boolean-revision')
        with opened(self.f.db) as c:
            self.assertEqual(c.execute('SELECT count(*) FROM energy_action WHERE kind=?', (automatic.SETTING,)).fetchone()[0], 1)

    def test_sources_are_independent(self):
        with opened(self.f.db, write=True) as c:
            row = dict(c.execute('SELECT * FROM energy_source WHERE id=?', (self.f.sid,)).fetchone())
            row['id'] = ident('source')
            row['content_hash'] = 'b' * 64
            c.execute('INSERT INTO energy_source VALUES(' + ','.join('?' for _ in row) + ')', list(row.values()))
            second = row['id']
        self.change(False, 'one-source-off')
        with opened(self.f.db) as c:
            self.assertTrue(automatic.read(c, second)['enabled'])

    def test_queue_gate_keeps_forecast_bundles_and_resumes_with_new_setting(self):
        from cecep_console.energy_simulation_effects import finish_event
        started = simulation.start(self.f.db, {'source_id': self.f.sid, 'step_seconds': 1}, self.f.actor, 'control-fixture-round')
        with opened(self.f.db, write=True) as c:
            session = simulation.get_session(c, started['session_id'])
            state = simulation.get_state(c, session['id'])
            runs = {r['module']: r['id'] for r in c.execute('SELECT id,module FROM energy_run WHERE source_id=? AND day=?', (self.f.sid, session['day']))}
            state.update(runs=runs, output_counts={'pv_day': 24, 'price_day': 24}, state='completed', processed_at=now(), prediction_complete=True)
            action(c, self.f.actor, simulation.STATE, session['id'], state)
        def context(c, bid):
            return dict(source_id=self.f.sid, day=session['day'], cutoff=state['business_time'], mode='reconstruction', context_key='software-control-context', bundle_id=bid, points=[{'start':session['policy']['start']}], execution_contract={'qualified': True})
        with patch('cecep_console.energy_context.bundle_context', side_effect=context), patch('cecep_console.energy_simulation_risk.report', return_value={'warnings': [], 'purpose': 'day_ahead'}):
            first = finish_event(self.f.db, session, state['revision'])
            with opened(self.f.db) as c:
                count = c.execute("SELECT count(*) FROM energy_job WHERE request_key LIKE 'simulation-advice:%'").fetchone()[0]
            self.assertEqual(count, 1)
            self.change(False, 'queue-control-off')
            self.assertEqual(finish_event(self.f.db, session, state['revision']), first)
            with opened(self.f.db) as c:
                self.assertEqual(c.execute("SELECT count(*) FROM energy_job WHERE request_key LIKE 'simulation-advice:%'").fetchone()[0], count)
                self.assertEqual(simulation.get_state(c, session['id'])['runs'], runs)
            enabled = self.change(True, 'queue-control-on')
            finish_event(self.f.db, session, state['revision'])
            finish_event(self.f.db, session, state['revision'])
            with opened(self.f.db) as c:
                jobs = c.execute("SELECT payload_json FROM energy_job WHERE request_key LIKE 'simulation-advice:%' ORDER BY rowid").fetchall()
            self.assertEqual(len(jobs), 2)
            self.assertEqual(json.loads(jobs[-1][0])['body']['automatic_plan'], {'revision': enabled['revision']})

    def test_old_saved_plan_and_manual_creation_remain_available(self):
        original = self.f.plan()
        before = self.f.details(original)
        self.change(False, 'manual-remains-off')
        other = self.f.plan(key='explicit-manual-plan')
        self.assertNotEqual(original, other)
        self.assertEqual(self.f.details(original)['points'], before['points'])

    def test_enabled_generation_creates_a_real_isolated_draft(self):
        result = create_plan(self.f.db, {**self.f.body, 'automatic_plan': {'revision': 0}}, self.f.actor, 'enabled-automatic-draft', llm=False)
        self.assertEqual(self.f.details(result['plan_id'])['source_id'], self.f.sid)

    def test_pending_automatic_job_is_stopped_before_analysis(self):
        from cecep_console.energy_runtime import run_one
        self.change(False, 'pending-control-off')
        body = {**self.f.body, 'automatic_plan': {'revision': 0}}
        with opened(self.f.db, write=True) as c:
            jid = ident('job')
            c.execute("INSERT INTO energy_job VALUES(?,?,?,?,?,?,'pending',NULL,NULL,0,NULL)",
                      (jid, now(), now(), self.f.actor, 'simulation-advice:software-only', encoded({'kind': 'report', 'body': body})))
        with patch('cecep_console.energy_runtime.task_access'), patch('cecep_console.energy_workflow.analyze') as analyze:
            self.assertTrue(run_one(self.f.db, lane='analysis'))
            analyze.assert_not_called()
        with opened(self.f.db) as c:
            result = c.execute('SELECT state,result_json FROM energy_job WHERE id=?', (jid,)).fetchone()
            self.assertEqual(result['state'], 'failed')
            self.assertEqual(json.loads(result['result_json'])['state'], 'cancelled')
            self.assertEqual(c.execute('SELECT count(*) FROM energy_plan').fetchone()[0], 0)

    def test_disable_during_analysis_blocks_final_save_and_old_generation(self):
        from cecep_console.energy_workflow import analyze as original
        body = {**self.f.body, 'automatic_plan': {'revision': 0}}
        def close(*args, **kwargs):
            self.change(False, 'close-during-analysis')
            return original(*args, **kwargs)
        with patch('cecep_console.energy_workflow.analyze', side_effect=close):
            with self.assertRaises(automatic.AutoPlanStopped):
                create_plan(self.f.db, body, self.f.actor, 'cancelled-during-analysis', llm=False)
        self.change(True, 'reopen-after-analysis')
        with opened(self.f.db) as c:
            with self.assertRaises(automatic.AutoPlanStopped):
                automatic.guard(c, body)
            self.assertEqual(c.execute('SELECT count(*) FROM energy_plan').fetchone()[0], 0)

    def test_http_login_permission_and_persistent_response(self):
        from fastapi.testclient import TestClient
        from cecep_console.energy_api import create_app
        env = {'CECEP_DB_PATH': str(self.f.root / 'auth.sqlite3'), 'CECEP_AUTH_REQUIRED': '1', 'CECEP_ENERGY_DB_PATH': str(self.f.db), 'CECEP_KNOWLEDGE_ACCESS_JSON': ''}
        with patch.dict(os.environ, env):
            with TestClient(create_app(self.f.db, start_worker=False)) as client:
                url = '/api/v1/energy/sources/' + self.f.sid + '/auto-plan'
                self.assertEqual(client.get(url).status_code, 401)
                self.assertEqual(client.post(url, json={'key': 'anonymous-control', 'payload': {'enabled': False, 'expected_revision': 0}}).status_code, 401)
                login = client.post('/api/v1/auth/register', json={'username': 'auto_plan_test', 'display_name': '开关核对', 'password': 'isolated-test-password', 'confirm_password': 'isolated-test-password'})
                self.assertEqual(login.status_code, 200)
                current = client.get(url).json()
                self.assertTrue(current['enabled'])
                self.assertTrue(current['can_control'])
                result = client.post(url, json={'key': 'authenticated-control-off', 'payload': {'enabled': False, 'expected_revision': current['revision']}})
                self.assertEqual(result.status_code, 200, result.text)
                self.assertFalse(client.get(url).json()['enabled'])
                from cecep_console.knowledge_core import Access
                reader = Access(principal='read-only-test', roles=('reader',), scopes=(self.f.sid,), visibilities=('internal',))
                with patch('cecep_console.energy_api.access_from_request', return_value=reader):
                    self.assertFalse(client.get(url).json()['can_control'])
                    self.assertEqual(client.post(url, json={'key': 'reader-control-forbidden', 'payload': {'enabled': True, 'expected_revision': result.json()['revision']}}).status_code, 403)
                denied = Access(principal='foreign-source-test', roles=('editor',), scopes=('other-source',), visibilities=('internal',))
                with patch('cecep_console.energy_api.access_from_request', return_value=denied):
                    self.assertEqual(client.get(url).status_code, 403)


if __name__ == '__main__':
    unittest.main()
