"""Inventory reads real saved fixture records; no provider or model is invoked."""
import json
import os
from unittest import TestCase
from unittest.mock import patch

import test_energy_workflow as fixtures
from cecep_console.energy_data_management import inventory, integration_status
from cecep_console.energy_store import opened
from cecep_console.model_settings import ModelSettings


class DataManagementTests(TestCase):
    def setUp(self):
        self.f=fixtures.EnergyFlow();self.f.setUp()

    def tearDown(self):self.f.tearDown()

    def test_inventory_counts_categories_and_pagination_without_writing(self):
        with opened(self.f.db) as c:before=c.execute('SELECT count(*) FROM energy_action').fetchone()[0]
        first=inventory(self.f.db,self.f.sid,'2025-01-01')
        self.assertEqual(first['totals'],dict(raw=24,prediction=4,plan=0,review=0))
        self.assertEqual(first['source_rows'],48)
        self.assertEqual(len(first['items']),5)
        second=inventory(self.f.db,self.f.sid,'2025-01-01',page=1)
        self.assertNotEqual(first['items'][0]['start'],second['items'][0]['start'])
        self.assertEqual(inventory(self.f.db,self.f.sid,'2025-01-01',page=999)['page'],4)
        runs=inventory(self.f.db,self.f.sid,'2025-01-01','prediction')
        self.assertEqual(len(runs['items']),4)
        self.assertTrue(all(r['status']=='历史保存结果' for r in runs['items']))
        self.assertTrue(all('id' not in r for r in runs['items']))
        with opened(self.f.db) as c:self.assertEqual(c.execute('SELECT count(*) FROM energy_action').fetchone()[0],before)

    def test_empty_categories_and_invalid_scopes(self):
        self.assertEqual(inventory(self.f.db,self.f.sid,'2025-01-01','review')['items'],[])
        for kw in (dict(day='2026-01-01'),dict(day='2025-01-01',kind='energy_source'),dict(day='2025-01-01',page=-1)):
            with self.assertRaises(ValueError):inventory(self.f.db,self.f.sid,**kw)
        with self.assertRaises(ValueError):inventory(self.f.db,'missing','2025-01-01')

    def test_partner_boundary_and_status_exclude_secrets_and_calls(self):
        config=ModelSettings(enabled=False,model='test-model',api_key='SECRET-ONLY-IN-TEST',base_url='https://private.invalid')
        with patch('cecep_console.model_settings.load_settings',return_value=config),patch('cecep_console.model_settings.provider_open',side_effect=AssertionError('must not connect')):
            report=integration_status()
        self.assertEqual(report['model']['mode'],'deterministic_tools_only')
        self.assertFalse(report['model']['ready'])
        self.assertNotIn('SECRET-ONLY-IN-TEST',json.dumps(report))
        self.assertNotIn('private.invalid',json.dumps(report))
        self.assertEqual({r['name']:r['model_input'] for r in report['streams']},{'场站运行与调度':True,'天空视频与图像':False,'日照与辐照预测产品':True,'正式规则与经营原件':False})
        self.assertTrue(all(r['missing'] for r in report['streams']))

    def test_inventory_api_requires_login_and_source_scope(self):
        from fastapi.testclient import TestClient
        from cecep_console.energy_api import create_app
        env={'CECEP_DB_PATH':str(self.f.root/'auth.sqlite3'),'CECEP_AUTH_REQUIRED':'1',
             'CECEP_ENERGY_DB_PATH':str(self.f.db),'CECEP_ENERGY_KNOWLEDGE_DB_PATH':str(self.f.root/'knowledge.sqlite3'),
             'CECEP_KNOWLEDGE_ACCESS_JSON':''}
        with patch.dict(os.environ,env):
            with TestClient(create_app(self.f.db,start_worker=False)) as client:
                params=dict(source_id=self.f.sid,day='2025-01-01')
                url='/api/v1/energy/data/inventory'
                self.assertEqual(client.get(url,params=params).status_code,401)
                response=client.post('/api/v1/auth/register',json=dict(username='inventory_reader',display_name='隔离验证',
                    password='isolated-reader-test-password',confirm_password='isolated-reader-test-password'))
                self.assertEqual(response.status_code,200)
                self.assertEqual(client.get(url,params=params).status_code,200)
                policy={'isolated-scope-token':dict(principal='isolated-reader',visibilities=['internal'],roles=['reader'],scopes=['other-source'])}
                with patch.dict(os.environ,{'CECEP_KNOWLEDGE_ACCESS_JSON':json.dumps(policy)}):
                    self.assertEqual(client.get(url,params=params,headers={'x-knowledge-token':'isolated-scope-token'}).status_code,403)
