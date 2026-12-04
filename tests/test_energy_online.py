"""Source orchestration tests use explicit fixtures, not real model success."""
import json
import os
import sqlite3
import unittest
from unittest.mock import patch

from tests import test_energy_workflow as fixtures
from cecep_console import energy_online as online
from cecep_console.energy_store import opened,encoded,ident,now


class OnlineSourceTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.EnergyFlow(methodName='runTest');self.f.setUp()
    def tearDown(self):self.f.tearDown()

    def ready_fixture_models(self, feature=None):
        with opened(self.f.db,write=True) as c:
            for r in list(c.execute('SELECT * FROM energy_model')):
                row=dict(r);m=json.loads(row['manifest']);name='hour' if feature is None else 'solar_actual_mw'
                m.update(feature_names=[name],feature_sources={name:feature or {'operation':'calendar','component':'hour'}},
                         native_artifact={'path':'explicit-unit-fixture.json','sha256':'a'*64,'framework':'xgboost'})
                row.update(id=ident('model'),name=row['name']+' · explicit software fixture',status='callable_verified',manifest=encoded(m))
                c.execute('INSERT INTO energy_model VALUES('+','.join('?' for _ in row)+')',list(row.values()))

    def test_saved_results_are_not_used_when_weights_missing(self):
        with opened(self.f.db) as c:before=c.execute('SELECT count(*) FROM energy_run').fetchone()[0]
        with patch.object(online,'native_predict',side_effect=AssertionError('no fake inference')):
            result=online.process_source(self.f.db,self.f.sid,self.f.actor,day='2025-01-02')
        self.assertEqual(result['state'],'blocked');self.assertEqual(result['model_execution_count'],0)
        self.assertFalse(result['historical_outputs_used']);self.assertIsNone(result['advice_job_id'])
        with opened(self.f.db) as c:
            self.assertEqual(c.execute('SELECT count(*) FROM energy_run').fetchone()[0],before)
            self.assertEqual(c.execute('SELECT count(*) FROM energy_action WHERE kind=?',(online.EVENT,)).fetchone()[0],24)
        online.process_source(self.f.db,self.f.sid,self.f.actor,day='2025-01-02')
        with opened(self.f.db) as c:self.assertEqual(c.execute('SELECT count(*) FROM energy_action WHERE kind=?',(online.EVENT,)).fetchone()[0],24)

    def test_native_dispatch_baseline_roll_forward_risk_and_real_report_queue(self):
        self.ready_fixture_models();calls=[]
        def native_fixture(model,root,matrix):
            # A native model is deliberately mocked here. Assert no write lock
            # is held across the expensive real caller in production.
            other=sqlite3.connect(self.f.db);other.execute('BEGIN IMMEDIATE');other.rollback();other.close()
            module=model['module'];calls.append((module,len(matrix)))
            return [(100+row[0]) if module=='pv_day' else 10 if module=='price_day' else -5 if module=='pv_update' else 2 for row in matrix]
        with patch.object(online,'native_predict',side_effect=native_fixture):
            result=online.process_source(self.f.db,self.f.sid,self.f.actor,day='2025-01-02')
        self.assertEqual(result['state'],'completed');self.assertEqual(len(calls),50)
        self.assertEqual(result['model_execution_count'],50);self.assertEqual(set(result['output_counts'].values()),{24})
        self.assertEqual(sum(n for _,n in calls),96);self.assertEqual(result['plan_state'],'submitted')
        with opened(self.f.db) as c:
            pv=c.execute('SELECT * FROM energy_prediction WHERE run_id=? ORDER BY start_at DESC LIMIT 1',(result['runs']['pv_update'],)).fetchone()
            self.assertEqual(pv['predicted'],118);self.assertEqual(pv['baseline_value'],123);self.assertEqual(pv['correction'],-5)
            for module in ('pv_update','price_update'):
                r=c.execute('SELECT * FROM energy_run WHERE id=?',(result['runs'][module],)).fetchone()
                self.assertEqual(r['origin'],'inference');self.assertEqual(json.loads(r['input_json'])['native_call_points'],1)
                self.assertEqual(json.loads(r['input_json'])['retained_points'],23)
                from cecep_console.energy_views import inputs
                for hour in (0,23):
                    start=f'2025-01-02T{hour:02d}:00:00+00:00'
                    detail=inputs(c,self.f.sid,module,start,run_id=r['id'])
                    self.assertEqual(detail['items'][0]['value'],hour)
            report=c.execute('SELECT payload_json FROM energy_job WHERE id=?',(result['advice_job_id'],)).fetchone()
            body=json.loads(report[0]);self.assertEqual(body['kind'],'report')
            refs={r['module']:r['run_id'] for r in c.execute('SELECT * FROM energy_bundle_module WHERE bundle_id=?',(body['body']['bundle_id'],))}
            self.assertEqual(refs,result['runs'])
        with patch.object(online,'native_predict',side_effect=AssertionError('same source must not rerun')):
            again=online.process_source(self.f.db,self.f.sid,self.f.actor,day='2025-01-02')
        self.assertEqual(again,result)

    def test_actual_future_field_cannot_be_declared_as_forecast_by_model(self):
        self.ready_fixture_models({'operation':'direct','field':'solar_actual_mw','role':'forecast'})
        with patch.object(online,'native_predict',side_effect=AssertionError('future source leaked')):
            result=online.process_source(self.f.db,self.f.sid,self.f.actor,day='2025-01-02')
        self.assertEqual(result['state'],'blocked');self.assertEqual(result['model_execution_count'],0)

    def test_partial_native_failure_does_not_claim_all_four_complete(self):
        self.ready_fixture_models()
        def partial(model,root,matrix):
            if model['module']=='price_update':raise ValueError('explicit fixture failure')
            return [float(r[0]) for r in matrix]
        with patch.object(online,'native_predict',side_effect=partial):
            result=online.process_source(self.f.db,self.f.sid,self.f.actor,day='2025-01-02')
        self.assertEqual(result['state'],'partial');self.assertNotIn('price_update',result['runs'])
        self.assertEqual(result['plan_state'],'submitted')

    def test_status_does_not_construct_a_success_record(self):
        self.assertEqual(online.status(self.f.db,self.f.sid)['state'],'not_started')
        with opened(self.f.db) as c:self.assertEqual(c.execute('SELECT count(*) FROM energy_action WHERE kind=?',(online.STATE,)).fetchone()[0],0)

    def test_existing_worker_handles_source_job_and_does_not_report_fake_success(self):
        from cecep_console.energy_runtime import run_one
        config=self.f.root/'online-source.json';config.write_text(encoded({'enabled':True,'source_id':self.f.sid,'actor':self.f.actor}),encoding='utf-8')
        from cecep_console.knowledge_core import Access
        with patch.dict(os.environ,{'CECEP_ONLINE_SOURCE_CONFIG':str(config)}),patch('cecep_console.energy_runtime.task_access',return_value=Access(principal=self.f.actor)):
            result=online.tick(self.f.db);self.assertTrue(result['submitted'])
            self.assertFalse(online.tick(self.f.db)['submitted'])
        with patch('cecep_console.energy_runtime.task_access',return_value=Access(principal=self.f.actor)):
            self.assertTrue(run_one(self.f.db))
        with opened(self.f.db) as c:
            row=c.execute('SELECT * FROM energy_job WHERE id=?',(result['job_id'],)).fetchone()
            self.assertEqual(row['state'],'failed');self.assertEqual(json.loads(row['result_json'])['model_execution_count'],0)
        self.assertEqual(online.status(self.f.db,self.f.sid)['state'],'blocked')

    def test_lost_lease_stops_other_model_calls_and_writes(self):
        self.ready_fixture_models();jid=ident('job');lease='2099-01-01T00:00:00+00:00'
        with opened(self.f.db,write=True) as c:
            c.execute("INSERT INTO energy_job VALUES(?,?,?,?,?,?,'running',NULL,NULL,1,?)",(jid,now(),now(),self.f.actor,'lease-test-key',encoded({'kind':online.PROTOCOL}),lease))
        def revoke(*args):
            with opened(self.f.db,write=True) as c:c.execute('UPDATE energy_job SET lease_until=? WHERE id=?',('2099-01-02T00:00:00+00:00',jid))
            return [1.0]*len(args[2])
        with patch.object(online,'native_predict',side_effect=revoke) as caller:
            with self.assertRaises(online.LostExecutionLease):online.process_source(self.f.db,self.f.sid,self.f.actor,day='2025-01-02',job_id=jid,lease=lease)
        self.assertEqual(caller.call_count,1)
        with opened(self.f.db) as c:self.assertEqual(c.execute("SELECT count(*) FROM energy_run WHERE origin='inference'").fetchone()[0],0)

    def test_missing_exact_lag_is_not_replaced_by_a_nearby_hour(self):
        with opened(self.f.db) as c:
            targets=online._rows(c,self.f.sid,'2025-01-02')
            model={'module':'pv_day','manifest':{'feature_names':['prior'],'feature_sources':{'prior':{'operation':'lag','hours':24,'field':'solar_actual_mw'}},'online_missing_allowed':True}}
            matrix,_=online._feature_matrix(c,self.f.sid,model,targets[:1],'2025-01-02T00:00:00+00:00')
        self.assertIsNone(matrix[0][0])
