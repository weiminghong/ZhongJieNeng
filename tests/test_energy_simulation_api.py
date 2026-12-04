"""Authenticated simulation reads use an isolated software database only."""
import os
import unittest
from unittest.mock import patch

from tests import test_energy_workflow as fixtures
from cecep_console import energy_simulation as simulation
from cecep_console.energy_simulation_views import raw_detail, input_detail
from cecep_console.energy_store import opened


class SimulationViewTests(unittest.TestCase):
    def setUp(self):
        self.f = fixtures.EnergyFlow(methodName='runTest'); self.f.setUp()
        self.result = simulation.start(self.f.db, {'source_id': self.f.sid,'step_seconds':1}, self.f.actor, 'simulation-view-fixture')
    def tearDown(self): self.f.tearDown()

    def test_raw_source_strings_and_quality_cannot_disclose_target_actuals(self):
        with opened(self.f.db) as c:
            detail = raw_detail(c, self.result['session_id'], '2025-01-02T06:00:00Z')
        actual = next(f for f in detail['fields'] if f['key'] == 'solar_actual_mw')
        self.assertIsNone(actual['value']); self.assertEqual(actual['original'], '')
        self.assertEqual(actual['publication'], '尚未揭示')
        quality = next(q for q in detail['quality'] if q['name'] == actual['name'])
        self.assertEqual(quality['hidden'], 24); self.assertIsNone(quality['max'])
        self.assertEqual(detail['quality_scope']['observed_intervals'], 0)

    def test_input_endpoint_rejects_recorded_or_foreign_run(self):
        with opened(self.f.db) as c:
            recorded = c.execute("SELECT id FROM energy_run WHERE module='pv_day' LIMIT 1").fetchone()[0]
            with self.assertRaisesRegex(ValueError, '真实输出'):
                input_detail(c, self.result['session_id'], 'pv_day', '2025-01-02T06:00:00Z', recorded)
            prepared = input_detail(c, self.result['session_id'], 'pv_day', '2025-01-02T06:00:00Z')
        self.assertEqual(prepared['items'], [])
        self.assertIn('未改读原D日事后矩阵', prepared['status'])

    def test_http_requires_login_and_preserves_server_selected_day(self):
        from fastapi.testclient import TestClient
        from cecep_console.energy_api import create_app, report_access, actor
        from cecep_console.energy_simulation_api import attach
        env = {'CECEP_DB_PATH': str(self.f.root/'sim-auth.sqlite3'), 'CECEP_AUTH_REQUIRED': '1', 'CECEP_ENERGY_DB_PATH': str(self.f.db), 'CECEP_KNOWLEDGE_ACCESS_JSON': ''}
        with patch.dict(os.environ, env):
            app = create_app(self.f.db, start_worker=False)
            attach(app, self.f.db, report_access, actor)
            with TestClient(app) as client:
                route = '/api/v1/energy/simulations/start'
                self.assertEqual(client.post(route, json={'key':'anonymous-simulation','payload':{'source_id':self.f.sid}}).status_code, 401)
                registered = client.post('/api/v1/auth/register', json={'username':'isolated_simulation_reader','display_name':'隔离仿真核验','password':'unit-only-simulation-password','confirm_password':'unit-only-simulation-password'})
                self.assertEqual(registered.status_code, 200)
                automatic=client.post(route,json={'key':'beijing-auto-start','payload':{'source_id':self.f.sid}})
                self.assertEqual(automatic.status_code,200,automatic.text)
                auto_id=automatic.json()['session_id']
                current_auto=client.get('/api/v1/energy/simulations/'+auto_id+'/context').json()
                self.assertEqual(current_auto['simulation']['wall_clock']['timezone'],'Asia/Shanghai')
                speed=client.post(route,json={'key':'reject-public-acceleration','payload':{'source_id':self.f.sid,'step_seconds':1}})
                self.assertEqual(speed.status_code,409)
                sid = self.result['session_id']
                with opened(self.f.db) as c:before=c.execute('SELECT count(*) FROM energy_job').fetchone()[0]
                browse=client.post(route,json={'key':'browse-does-not-start','payload':{'source_id':self.f.sid}})
                self.assertEqual(browse.status_code,200)
                self.assertEqual(browse.json()['session_id'],auto_id)
                with opened(self.f.db) as c:self.assertEqual(c.execute('SELECT count(*) FROM energy_job').fetchone()[0],before)
                current = client.get('/api/v1/energy/simulations/'+sid+'/context')
                self.assertEqual(current.status_code, 200)
                self.assertEqual(current.json()['day'], '2025-01-02')
                self.assertEqual(current.headers['Cache-Control'], 'no-store')
                forged = client.post(route, json={'key':'forged-simulation-day','payload':{'source_id':self.f.sid,'day':'2025-01-01','runs':{}}})
                self.assertEqual(forged.status_code, 409)
                detail = client.get('/api/v1/energy/simulations/'+sid+'/raw', params={'start':'2025-01-02T06:00:00Z'})
                self.assertEqual(detail.status_code, 200)
                self.assertIsNone(next(f['value'] for f in detail.json()['fields'] if f['key']=='solar_actual_mw'))


if __name__ == '__main__': unittest.main()
