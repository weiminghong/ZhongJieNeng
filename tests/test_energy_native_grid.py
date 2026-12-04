"""Explicit synthetic fixtures verify timing and binding, not real model readiness."""
import json
import unittest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from cecep_console import energy_native_grid as g
from cecep_console.energy_native_grid_api import attach
from cecep_console.knowledge_core import Access
from tests import test_energy_workflow as fixtures
from cecep_console.energy_store import opened


class NativeGrid(unittest.TestCase):
    def test_shanghai96_and_utc24_cross_year(self):
        grid=g.local_day_grid('2025-01-01','Asia/Shanghai',15)
        self.assertEqual(grid['count'],96);self.assertTrue(grid['is_96_point_day'])
        self.assertEqual(grid['start_at'],'2024-12-31T16:00:00+00:00')
        self.assertEqual(grid['points'][-1]['local_end'],'2025-01-02T00:00:00+08:00')
        self.assertEqual(g.local_day_grid('2024-12-31','UTC',60)['count'],24)

    def test_dst_spring_and_fall_unique_utc_and_local_offsets(self):
        spring=g.local_day_grid('2025-03-09','America/Los_Angeles',15)
        fall=g.local_day_grid('2025-11-02','America/Los_Angeles',15)
        self.assertEqual((spring['count'],fall['count']),(92,100))
        self.assertFalse(spring['is_96_point_day']);self.assertFalse(fall['is_96_point_day'])
        self.assertEqual(len({p['utc_key'] for p in fall['points']}),100)
        ones=[p for p in fall['points'] if p['local_start'][11:16]=='01:00']
        self.assertEqual(len(ones),2);self.assertNotEqual(ones[0]['local_start'],ones[1]['local_start'])
        self.assertEqual([p['fold'] for p in ones],[0,1])

    def test_minute_grid_and_invalid_inputs(self):
        self.assertEqual(g.local_day_grid('2025-01-01','UTC',1)['count'],1440)
        for args in [('2025-01-01','bad/zone',15),('bad','UTC',15),('2025-01-01','UTC',True),('2025-01-01','UTC',7)]:
            with self.assertRaises(ValueError):g.local_day_grid(*args)

    def test_diagnostics_do_not_resample_or_hide_duplicates(self):
        grid=g.local_day_grid('2025-01-01','UTC',60)
        rows=[dict(p,source_id='synthetic',values={'power':0}) for p in grid['points']]
        def check(rs):return g.diagnose_intervals(rs,grid,source_id='synthetic',field='power',expected_unit='MW',field_unit='MW')
        self.assertTrue(check(rows)['complete'])
        broken=[rows[1],rows[0],*rows[2:-1],rows[0]]
        result=check(broken)
        self.assertFalse(result['complete']);self.assertEqual(result['matched_count'],22)
        self.assertTrue({'duplicate','out_of_order'}<={i['code'] for i in result['issues']})
        cross=check([{**rows[0],'source_id':'other'},*rows[1:]])
        self.assertIn('cross_source',[i['code'] for i in cross['issues']])
        irregular=check([{**rows[0],'end_at':rows[1]['end_at']},*rows[1:]])
        self.assertIn('native_width_mismatch',[i['code'] for i in irregular['issues']])
        minute=g.local_day_grid('2025-01-01','UTC',15)
        coarse=g.diagnose_intervals(rows,minute,source_id='synthetic')
        self.assertEqual(coarse['matched_count'],0);self.assertFalse(coarse['interpolation_performed'])
        missing=check([{**rows[0],'values':{'power':None}},*rows[1:]])
        self.assertEqual(missing['matched_count'],23)

    def test_hour_model_cannot_expand_four_hours_or_quarters(self):
        grid=g.local_day_grid('2025-01-01','UTC',60)
        model=dict(id='synthetic-model',status='callable_verified',manifest={'inference_contract':dict(interval_minutes=60,max_horizon_hours=1,future_inputs_verified=True)})
        self.assertTrue(g.model_qualification(model,grid,grid['start_at'],grid['points'][0]['end_at'],grid['start_at'])['eligible'])
        self.assertIn('window_exceeds_native_horizon',g.model_qualification(model,grid,grid['start_at'],grid['points'][3]['end_at'])['problems'])
        quarter=g.local_day_grid('2025-01-01','UTC',15)
        self.assertIn('model_native_interval_mismatch',g.model_qualification(model,quarter,quarter['start_at'],quarter['points'][3]['end_at'])['problems'])
        self.assertIn('target_exceeds_native_horizon',g.model_qualification(model,grid,grid['points'][3]['start_at'],grid['points'][3]['end_at'],grid['start_at'])['problems'])
        self.assertIn('decision_cutoff_required',g.model_qualification(model,grid,grid['start_at'],grid['points'][0]['end_at'])['problems'])


class NativeGridStored(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.EnergyFlow();self.f.setUp()
        self.body=dict(source_id=self.f.sid,day='2025-01-01',timezone='UTC',interval_minutes=15,field='dam_lmp',expected_unit='USD/MWh')
    def tearDown(self):self.f.tearDown()

    def test_real_registered_hour_fixture_rejects_96(self):
        with opened(self.f.db) as c:
            rid=c.execute("SELECT id FROM energy_run WHERE module='price_day' LIMIT 1").fetchone()[0]
        result=g.inspect(self.f.db,{**self.body,'run_id':rid},Access())
        self.assertFalse(result['native_96_data_ready']);self.assertFalse(result['native_96_model_ready'])
        self.assertEqual(result['predictions']['matched_count'],0)
        self.assertIn('native_interval_unregistered',result['model']['problems'])
        hourly=g.inspect(self.f.db,{**self.body,'interval_minutes':60},Access())
        self.assertTrue(hourly['data']['complete']);self.assertEqual(hourly['data']['matched_count'],24)
        wrong=g.inspect(self.f.db,{**self.body,'interval_minutes':60,'expected_unit':'MW'},Access())
        self.assertFalse(wrong['data']['complete'])
        with self.assertRaises(ValueError):g.inspect(self.f.db,{**self.body,'spatial_scope':'other_station'},Access())

    def test_api_rejects_capability_claims_and_is_read_only(self):
        app=FastAPI();attach(app,self.f.db,lambda r:Access(),lambda r:self.fail('read-only must not ask actor'))
        client=TestClient(app)
        with opened(self.f.db) as c:before=c.execute('SELECT count(*) FROM energy_action').fetchone()[0]
        self.assertEqual(client.post('/api/v1/energy/native-grid/preflight',json=self.body).status_code,200)
        self.assertEqual(client.post('/api/v1/energy/native-grid/preflight',json={**self.body,'verified':True,'horizon':96}).status_code,422)
        with opened(self.f.db) as c:self.assertEqual(c.execute('SELECT count(*) FROM energy_action').fetchone()[0],before)
        app2=FastAPI();attach(app2,self.f.db,lambda r:Access(visibilities=('public',)),None)
        self.assertEqual(TestClient(app2).post('/api/v1/energy/native-grid/preflight',json=self.body).status_code,403)

    def test_fixed_references_and_offset_window_do_not_select_latest(self):
        with opened(self.f.db) as c:
            runs=[dict(r) for r in c.execute("SELECT * FROM energy_run WHERE module='price_day' ORDER BY rowid")]
            first=runs[0]
        b={**self.body,'interval_minutes':60,'run_id':first['id'],
           'window_start':'2025-01-01T08:00:00+08:00','window_end':'2025-01-01T09:00:00+08:00'}
        result=g.inspect(self.f.db,b,Access())
        self.assertEqual(result['model']['model_id'],first['model_id'])
        with self.assertRaises(ValueError):g.inspect(self.f.db,{**b,'cutoff':'2024-12-31T00:00:00Z'},Access())
        with self.assertRaises(ValueError):g.inspect(self.f.db,{**b,'bundle_id':'missing'},Access())
        with self.assertRaises(ValueError):g.inspect(self.f.db,{**b,'model_id':'missing'},Access())
        with self.assertRaises(ValueError):g.inspect(self.f.db,{**b,'window_start':'2025-01-01T00:15:00Z'},Access())


if __name__=='__main__':unittest.main()
