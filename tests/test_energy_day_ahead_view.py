"""Fixed DA display remains independent of live model jobs and future actuals."""
from copy import deepcopy
import json
import unittest
from unittest.mock import patch

from tests.test_energy_workflow import EnergyFlow
from cecep_console.energy_day_ahead_view import read
from cecep_console.energy_store import opened, ident, now


class DayAheadViewTests(unittest.TestCase):
    def setUp(self):
        self.f = EnergyFlow(methodName='runTest'); self.f.setUp()
        self.clock = patch('cecep_console.energy_day_ahead_view.now', return_value='2026-12-05T01:37:00+00:00')
        self.clock.start()

    def tearDown(self):
        self.clock.stop(); self.f.tearDown()

    def view(self, **kwargs):
        with opened(self.f.db) as c:
            return read(c, self.f.sid, '2025-01-02', '2025-01-03T00:00:00Z', **kwargs)

    def test_read_does_not_start_jobs_or_create_runs(self):
        with opened(self.f.db) as c:
            before = {t:c.execute('SELECT count(*) FROM '+t).fetchone()[0] for t in ('energy_job','energy_run','energy_action','energy_plan')}
        result = self.view()
        self.assertNotIn('simulation', result)
        self.assertTrue(all(r['count']==24 for r in result['coverage'] if r['key'] in ('pv_day','price_day')))
        self.assertEqual(result['day_ahead_baseline']['kinds']['pv_day'], 'saved_research')
        self.assertFalse(result['day_ahead_baseline']['new_inference_performed'])
        self.assertFalse(result['day_ahead_baseline']['historical_publication_verified'])
        self.assertTrue(all(p['predictions']['pv_update'] is None and p['predictions']['price_update'] is None for p in result['points']))
        with opened(self.f.db) as c:
            self.assertEqual(before, {t:c.execute('SELECT count(*) FROM '+t).fetchone()[0] for t in before})

    def test_intraday_clock_changes_actual_coverage_without_changing_da(self):
        first = self.view()
        with patch('cecep_console.energy_day_ahead_view.now',return_value='2026-12-05T05:37:00+00:00'):
            later = self.view()
        self.assertEqual(first['day_ahead_baseline']['baseline_key'], later['day_ahead_baseline']['baseline_key'])
        self.assertEqual([p['predictions'] for p in first['points']], [p['predictions'] for p in later['points']])
        self.assertEqual(sum(p['pv_comparison'] is not None for p in first['points']),9)
        self.assertEqual(sum(p['pv_comparison'] is not None for p in later['points']),13)
        self.assertTrue(all(p['observation_values']['rt_lmp'] is None for p in first['points'][9:]))
        self.assertIsNotNone(first['points'][20]['observation_values']['dam_lmp'])

    def test_new_intraday_inference_never_replaces_saved_da(self):
        first = self.view()
        with opened(self.f.db,write=True) as c:
            original=dict(c.execute("SELECT * FROM energy_run WHERE module='pv_day' AND day='2025-01-02' LIMIT 1").fetchone())
            original.update(id=ident('run'),created_at=now(),origin='inference',request_key='explicit-later-software-run')
            c.execute('INSERT INTO energy_run VALUES('+','.join('?' for _ in original)+')',list(original.values()))
            c.execute('INSERT INTO energy_prediction VALUES(?,?,?,?,?,?,?,?,?)',(original['id'],'2025-01-02T00:00:00+00:00','2025-01-02T01:00:00+00:00',999,None,None,999,None,None))
        later = self.view()
        self.assertEqual(first['day_ahead_baseline']['baseline_key'],later['day_ahead_baseline']['baseline_key'])
        self.assertEqual(first['points'][0]['predictions'],later['points'][0]['predictions'])

    def test_missing_recorded_module_is_not_backfilled_from_intraday(self):
        from unittest.mock import Mock
        with opened(self.f.db) as c:
            proxy=Mock(wraps=c)
            def execute(sql,args=()):
                rows=c.execute(sql,args)
                return [] if "origin='recorded'" in sql and args[-1]=='pv_day' else rows
            proxy.execute.side_effect=execute
            result=read(proxy,self.f.sid,'2025-01-02','2025-01-03T00:00:00Z')
        self.assertEqual(result['day_ahead_baseline']['kinds']['pv_day'],'missing')
        self.assertTrue(all(p['predictions']['pv_day'] is None for p in result['points']))
        self.assertEqual(result['day_ahead_baseline']['kinds']['price_day'],'saved_research')

    def test_strict_mode_never_upgrades_saved_research(self):
        result=self.view(mode='strict')
        self.assertTrue(all(p['predictions'][m] is None for p in result['points'] for m in ('pv_day','price_day')))
        self.assertTrue(all(v is None for p in result['points'] for v in p['observation_values'].values()))

    def test_blocked_current_simulation_remains_blocked(self):
        from cecep_console import energy_simulation as sim
        result=sim.start(self.f.db,{'source_id':self.f.sid,'step_seconds':1},self.f.actor,'da-view-isolation')
        with opened(self.f.db) as c:
            before=deepcopy(sim.current_context(c,result['session_id']))
        fixed=self.view()
        self.assertTrue(all(p['predictions']['pv_day'] for p in fixed['points']))
        with opened(self.f.db) as c:
            after=sim.current_context(c,result['session_id'])
        self.assertEqual(before,after)
        self.assertEqual(sum(r['count'] for r in after['coverage']),0)

    def test_http_read_is_independent_of_prediction_worker(self):
        import os
        from fastapi.testclient import TestClient
        from cecep_console.energy_api import create_app
        with patch.dict(os.environ,{'CECEP_DB_PATH':str(self.f.root/'auth.sqlite3'),'CECEP_AUTH_REQUIRED':'1'}):
            with TestClient(create_app(self.f.db,start_worker=False)) as client:
                anonymous=client.get('/api/v1/energy/day-ahead-context',params={'source_id':self.f.sid,'day':'2025-01-02','cutoff':'2025-01-03T00:00:00Z'})
                self.assertEqual(anonymous.status_code,401)
                registered=client.post('/api/v1/auth/register',json={'username':'da_view_fixture','display_name':'日前核验人员','password':'isolated-da-fixture-pass','confirm_password':'isolated-da-fixture-pass'})
                self.assertEqual(registered.status_code,200,registered.text)
                response=client.get('/api/v1/energy/day-ahead-context',params={'source_id':self.f.sid,'day':'2025-01-02','cutoff':'2025-01-03T00:00:00Z'})
                self.assertEqual(response.status_code,200,response.text)
                self.assertFalse(response.json()['day_ahead_baseline']['new_inference_performed'])


if __name__=='__main__':unittest.main()
