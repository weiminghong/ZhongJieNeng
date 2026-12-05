"""Source history is read-only, scoped and independent of prediction jobs."""
import copy
import csv
import json
import os
import unittest
from unittest.mock import patch
from fastapi.testclient import TestClient
from tests import test_energy_workflow as fixtures
from cecep_console.energy_api import create_app
from cecep_console.energy_imports import import_original
from cecep_console.energy_source_history import history
from cecep_console.energy_store import opened,encoded
from cecep_console.knowledge_core import Access


class SourceHistoryTests(unittest.TestCase):
    def setUp(self):self.f=fixtures.EnergyFlow(methodName='runTest');self.f.setUp()
    def tearDown(self):self.f.tearDown()

    def test_default_history_does_not_need_any_models_or_runs(self):
        with opened(self.f.db) as c:
            before=[tuple(r) for r in c.execute('SELECT * FROM energy_run')]
            with patch('cecep_console.energy_runtime.native_predict',side_effect=AssertionError('must not execute')):
                result=history(c,self.f.sid,at='2026-12-05T03:30:00Z')
            self.assertEqual(len(result['rows']),24)
            self.assertEqual(result['start'],'2025-01-01')
            self.assertEqual(before,[tuple(r) for r in c.execute('SELECT * FROM energy_run')])

    def test_historical_weather_and_missing_values_are_preserved(self):
        with opened(self.f.db) as c:result=history(c,self.f.sid,'2025-01-01','2025-01-01')
        self.assertEqual(result['rows'][0]['values']['temperature_2m'],15.)
        self.assertIsNone(result['rows'][0]['values']['solar_actual_mw'])
        self.assertEqual(result['rows'][0]['hidden'],[])

    def test_last_day_reveals_fields_independently(self):
        with opened(self.f.db) as c:result=history(c,self.f.sid,'2025-01-02','2025-01-02',at='2026-12-05T03:30:00Z')
        known,future=result['rows'][10],result['rows'][12]
        self.assertIsNotNone(known['values']['temperature_2m'])
        self.assertIsNone(future['values']['temperature_2m'])
        self.assertIn('temperature_2m',future['hidden'])
        self.assertIsNotNone(future['values']['dam_lmp'])
        self.assertIsNone(future['values']['solar_actual_mw'])

    def test_zero_and_negative_values_survive_the_read(self):
        with (self.f.root/'source.csv').open(newline='') as file:rows=list(csv.reader(file))
        rows[1][1]='0';rows[1][2]='-4'
        self.f.write_csv('source-zero.csv',rows[0],rows[1:]);handoff=copy.deepcopy(self.f.handoff)
        handoff['datasets'][0].update(relative_path='source-zero.csv',sha256=self.f.sha('source-zero.csv'))
        path=self.f.root/'zero-handoff.json';path.write_text(encoded(handoff))
        sid=import_original(path,self.f.db)['source_id']
        with opened(self.f.db) as c:result=history(c,sid,'2025-01-01','2025-01-01')
        self.assertEqual(result['rows'][0]['values']['solar_actual_mw'],0.)
        self.assertEqual(result['rows'][0]['values']['dam_lmp'],-4.)

    def test_invalid_unbounded_ranges_fail_without_filling(self):
        with opened(self.f.db) as c:
            for start,end in [('bad','2025-01-01'),('2025-01-02','2025-01-01'),('2024-01-01','2025-01-01')]:
                with self.assertRaises(ValueError):history(c,self.f.sid,start,end)
            self.assertEqual(history(c,self.f.sid,'2024-12-01','2024-12-02')['rows'],[])

    def test_real_authentication_scope_and_get_only_route(self):
        env={'CECEP_DB_PATH':str(self.f.root/'auth.sqlite3'),'CECEP_ENERGY_DB_PATH':str(self.f.db),
             'CECEP_AUTH_REQUIRED':'1','CECEP_KNOWLEDGE_EMBED_BACKEND':'','CECEP_KNOWLEDGE_ACCESS_JSON':''}
        with patch.dict(os.environ,env),TestClient(create_app(self.f.db,start_worker=False)) as client:
            params={'source_id':self.f.sid,'start':'2025-01-01','end':'2025-01-01'}
            self.assertEqual(client.get('/api/v1/energy/source-history',params=params).status_code,401)
            registered=client.post('/api/v1/auth/register',json={'username':'history_fixture','display_name':'只读接口测试','password':'source-history-unit-test','confirm_password':'source-history-unit-test'})
            self.assertEqual(registered.status_code,200)
            response=client.get('/api/v1/energy/source-history',params=params)
            self.assertEqual(response.status_code,200);self.assertEqual(len(response.json()['rows']),24)
            self.assertEqual(client.get('/api/v1/energy/source-history',params={**params,'cutoff':'2099-01-01T00:00:00Z'}).status_code,409)
            with patch('cecep_console.energy_api.report_access',return_value=Access(principal='test:other',scopes=frozenset({'other'}))):
                self.assertEqual(client.get('/api/v1/energy/source-history',params=params).status_code,403)
            self.assertIn(client.post('/api/v1/energy/source-history',json=params).status_code,(405,410))


if __name__=='__main__':unittest.main()
