"""Forecast warnings remain bound to original results and business stage."""
import json
import os
import unittest
from unittest.mock import patch
from fastapi.testclient import TestClient
from tests import test_energy_workflow as fixtures
from cecep_console.energy_forecast_risk import report
from cecep_console.energy_context import freeze
from cecep_console.energy_store import opened,ident,now
from cecep_console.energy_workflow import mutate


class ForecastRiskTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.EnergyFlow(methodName='runTest');self.f.setUp()
        self.cutoff='2025-01-01T12:00:00+00:00'
    def tearDown(self):self.f.tearDown()
    def report(self,purpose='intraday',**extra):
        with opened(self.f.db) as c:
            return report(c,self.f.sid,'2025-01-01',extra.pop('cutoff',self.cutoff),extra.pop('mode','reconstruction'),purpose,**extra)
    def negative_update(self):
        with opened(self.f.db,write=True) as c:
            run=dict(c.execute("SELECT * FROM energy_run WHERE module='price_update' AND day='2025-01-01'").fetchone())
            run.update(id=ident('run'),created_at=now(),request_key=ident('risk-fixture'))
            c.execute('INSERT INTO energy_run VALUES('+','.join('?' for _ in run)+')',tuple(run.values()))
            c.execute('INSERT INTO energy_prediction SELECT ?,start_at,end_at,CASE WHEN start_at LIKE ? THEN -100 ELSE raw_prediction END,baseline_value,CASE WHEN start_at LIKE ? THEN -100 ELSE correction END,CASE WHEN start_at LIKE ? THEN baseline_value-100 ELSE predicted END,lower_value,upper_value FROM energy_prediction WHERE run_id=?',
                (run['id'],'%T20:00:00%','%T20:00:00%','%T20:00:00%',next(r[0] for r in c.execute("SELECT id FROM energy_run WHERE module='price_update' AND day='2025-01-01' ORDER BY rowid LIMIT 1"))))
    def test_day_ahead_never_borrows_intraday_warnings(self):
        self.negative_update()
        self.assertFalse(any(w.get('rule')=='negative_price' for w in self.report('day_ahead')['warnings']))
        intraday=self.report()
        warning=next(w for w in intraday['warnings'] if w.get('rule')=='negative_price')
        self.assertIn('T20:00:00',warning['start']);self.assertEqual(warning['quantity'],'price')
        self.assertEqual(intraday['basis'],'original_forecast');self.assertFalse(intraday['new_inference'])
    def test_fixed_risk_does_not_change_when_new_result_arrives(self):
        from cecep_console.energy_views import context
        with opened(self.f.db) as c:ctx=context(c,self.f.sid,'2025-01-01',self.cutoff,'reconstruction')
        body={k:ctx[k] for k in ('source_id','day','cutoff','mode','context_key')}
        bid=freeze(self.f.db,{**body,'purpose':'intraday','reason':'固定图中风险对应的原结果'},self.f.actor,'freeze-risk-original')['bundle_id']
        before=self.report(bundle_id=bid);self.negative_update()
        self.assertEqual(self.report(bundle_id=bid),before)
        self.assertNotEqual(self.report()['context_key'],before['context_key'])
    def test_manual_plan_does_not_relabel_original_model_warning(self):
        before=self.report();pid=self.f.plan();p=self.f.details(pid)
        mutate(self.f.db,'revise',pid,{**self.f.body,'reason':'人工方案参考独立于原预测图',
            'changes':[{'start':p['points'][20]['start'],'pv':p['points'][20]['pv']+1}]},self.f.actor,'separate-forecast-warning')
        self.assertEqual(self.report(),before)
    def test_unknown_strict_inputs_are_gaps_not_zero_or_low_risk(self):
        result=self.report(mode='strict',cutoff='2024-12-31T12:00:00Z')
        self.assertTrue(result['warnings'])
        self.assertTrue(all(w['state']=='missing' for w in result['warnings']))
        self.assertEqual(result['automatic_actions'],[])
        self.assertTrue(all(w['start'].startswith('2025-01-01') for w in result['warnings']))
        completed=self.report(mode='strict',cutoff='2025-01-02T00:00:00Z')
        self.assertEqual(completed['warnings'],[])
    def test_route_is_authenticated_and_has_current_context_key(self):
        from cecep_console.energy_api import create_app
        env={'CECEP_DB_PATH':str(self.f.root/'auth.sqlite3'),'CECEP_AUTH_REQUIRED':'1','CECEP_ENERGY_DB_PATH':str(self.f.db)}
        with patch.dict(os.environ,env),TestClient(create_app(self.f.db,start_worker=False)) as client:
            query=dict(source_id=self.f.sid,day='2025-01-01',cutoff=self.cutoff,purpose='intraday')
            self.assertEqual(client.get('/api/v1/energy/forecast-warnings',params=query).status_code,401)
            secret='isolated-warning-test-password'
            self.assertEqual(client.post('/api/v1/auth/register',json={'username':'risk_chart_qa','display_name':'隔离图中风险验收','password':secret,'confirm_password':secret}).status_code,200)
            got=client.get('/api/v1/energy/forecast-warnings',params=query)
            self.assertEqual(got.status_code,200,got.text)
            self.assertEqual(got.json()['context_key'],self.report()['context_key'])
            self.assertEqual(got.json()['record_kind'],'history')
            self.assertFalse(got.json()['active']);self.assertEqual(got.json()['warnings'],[])
            self.assertEqual(client.get('/api/v1/energy/forecast-warnings',params={**query,'purpose':'unknown'}).status_code,409)


if __name__=='__main__':unittest.main()
