"""Advice entry semantics; fixtures are not new predictions or business approvals."""
import json,os,unittest
from unittest.mock import patch
from fastapi.testclient import TestClient
from tests import test_energy_workflow as fixtures
from cecep_console.energy_analysis_workspace import open_workspace
from cecep_console.energy_api import create_app
from cecep_console.energy_context import bundle_context
from cecep_console.energy_store import opened,ident,now
from cecep_console.energy_views import context
from cecep_console.energy_workflow import mutate
from cecep_console.energy_runtime import run_one
from cecep_console.model_settings import ModelSettings
from cecep_console.knowledge_core import Access


class AnalysisWorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.EnergyFlow(methodName='runTest');self.f.setUp()
    def tearDown(self):self.f.tearDown()
    def body(self,module='pv_update',mode='reconstruction'):
        with opened(self.f.db) as c:ctx=context(c,self.f.sid,'2025-01-01',self.f.body['cutoff'],mode)
        return {k:ctx[k] for k in ('source_id','day','cutoff','mode','context_key')}|{'module':module}
    def open(self,body=None,key=None):return open_workspace(self.f.db,body or self.body(),self.f.actor,key or ident('open'))
    def job(self,jid):
        with opened(self.f.db) as c:return json.loads(c.execute('SELECT payload_json FROM energy_job WHERE id=?',(jid,)).fetchone()[0])
    def new_run(self,module,value=200):
        with opened(self.f.db,write=True) as c:
            row=dict(c.execute('SELECT * FROM energy_run WHERE module=? AND day=? LIMIT 1',(module,'2025-01-01')).fetchone())
            old=row['id'];row.update(id=ident('run'),created_at=now(),request_key=ident('fixture'))
            c.execute('INSERT INTO energy_run VALUES('+','.join('?' for _ in row)+')',tuple(row.values()))
            c.execute('INSERT INTO energy_prediction SELECT ?,start_at,end_at,raw_prediction,baseline_value,correction,?,lower_value,upper_value FROM energy_prediction WHERE run_id=?',(row['id'],value,old))

    def test_stage_is_derived_from_core_task_without_text_prompt(self):
        for module,stage in [('pv_day','day_ahead'),('price_day','day_ahead'),('pv_update','intraday'),('price_update','intraday')]:
            result=self.open(self.body(module));payload=self.job(result['job_id'])
            self.assertEqual(result['scope']['purpose'],stage);self.assertEqual(payload['body']['purpose'],stage)
            self.assertTrue(payload['body']['reason']);self.assertFalse(result['prediction_executed'])
            with opened(self.f.db) as c:fixed=bundle_context(c,result['bundle_id'])
            if stage=='day_ahead':self.assertTrue(all(p['predictions']['price_update'] is None and p['predictions']['pv_update'] is None for p in fixed['points']))

    def test_opening_twice_reuses_one_background_job(self):
        first=self.open();second=self.open()
        self.assertEqual(first['job_id'],second['job_id'])
        with opened(self.f.db) as c:
            self.assertEqual(c.execute('SELECT count(*) FROM energy_job').fetchone()[0],1)
            self.assertEqual(c.execute('SELECT count(*) FROM energy_archive').fetchone()[0],0)
            self.assertEqual(c.execute("SELECT count(*) FROM energy_run WHERE origin='inference'").fetchone()[0],0)

    def test_new_intraday_result_does_not_restart_unchanged_da_analysis(self):
        first=self.open(self.body('price_day'));self.new_run('price_update')
        second=self.open(self.body('price_day'))
        self.assertEqual(first['job_id'],second['job_id'])

    def test_queued_analysis_keeps_original_selection_after_new_baseline(self):
        result=self.open(self.body('pv_day'));self.new_run('pv_day')
        with patch('cecep_console.energy_runtime.task_access',return_value=Access(principal=self.f.actor)),patch('cecep_console.energy_agent.load_settings',return_value=ModelSettings()):
            self.assertTrue(run_one(self.f.db))
        with opened(self.f.db) as c:
            task=c.execute('SELECT state,result_json FROM energy_job WHERE id=?',(result['job_id'],)).fetchone()
        self.assertEqual(task['state'],'succeeded');plan=self.f.details(json.loads(task['result_json'])['plan_id'])
        self.assertEqual(plan['points'][2]['pv'],20)
        self.assertEqual(plan['analysis']['mode'],'deterministic_tools_only')

    def test_existing_latest_human_version_and_archive_are_reopened(self):
        pid=self.f.plan();p=self.f.details(pid)
        child=mutate(self.f.db,'revise',pid,{**self.f.body,'reason':'显式软件参考修改','changes':[{'start':p['points'][2]['start'],'pv':25}]},self.f.actor,'workspace-manual')['plan_id']
        self.assertEqual(self.open()['plan_id'],child)
        mutate(self.f.db,'archive',child,{**self.f.body,'reason':'显式隔离归档核验','confirmed':True},self.f.actor,'workspace-archive')
        result=self.open();self.assertEqual(result['plan_id'],child);self.assertTrue(result['archived'])
        with opened(self.f.db) as c:self.assertEqual(c.execute('SELECT count(*) FROM energy_job').fetchone()[0],0)

    def test_failed_job_requires_explicit_retry_and_empty_results_do_not_fake_plan(self):
        first=self.open()
        with opened(self.f.db,write=True) as c:c.execute("UPDATE energy_job SET state='failed',error='显式软件失败' WHERE id=?",(first['job_id'],))
        self.assertEqual(self.open()['state'],'failed')
        retried=self.open({**self.body(),'retry':True});self.assertNotEqual(retried['job_id'],first['job_id'])
        strict=self.open(self.body(mode='strict'));self.assertEqual(strict['state'],'missing_predictions')
        self.assertNotIn('plan_id',strict);self.assertNotIn('job_id',strict)

    def test_cross_context_and_caller_defined_purpose_are_rejected(self):
        for body in ({**self.body(),'day':'2025-01-02'},{**self.body(),'purpose':'day_ahead'},{**self.body(),'reason':'自填不能改触发语义'},{**self.body(),'actor':'forged'},{**self.body(),'module':[]},{**self.body(),'bundle_id':[]}):
            with self.assertRaises(ValueError):self.open(body)

    def test_reader_can_reopen_existing_analysis_without_starting_a_job(self):
        pid=self.f.plan()
        ready=open_workspace(self.f.db,self.body(),'reader:only','reader-open-existing',allow_create=False)
        self.assertEqual(ready['plan_id'],pid)
        missing=open_workspace(self.f.db,self.body('pv_day'),'reader:only','reader-open-new-stage',allow_create=False)
        self.assertEqual(missing['state'],'permission_required')
        with opened(self.f.db) as c:self.assertEqual(c.execute('SELECT count(*) FROM energy_job').fetchone()[0],0)

    def test_api_requires_login_and_accepts_no_analysis_text(self):
        env={'CECEP_DB_PATH':str(self.f.root/'auth.sqlite3'),'CECEP_AUTH_REQUIRED':'1','CECEP_ENERGY_DB_PATH':str(self.f.db)}
        with patch.dict(os.environ,env),TestClient(create_app(self.f.db,start_worker=False)) as client:
            path='/api/v1/energy/analysis-workspace';command={'key':'workspace-http-entry','payload':self.body('pv_update')}
            self.assertEqual(client.post(path,json=command).status_code,401)
            secret='isolated-analysis-entry-password'
            self.assertEqual(client.post('/api/v1/auth/register',json={'username':'entry_qa','display_name':'隔离入口核验','password':secret,'confirm_password':secret}).status_code,200)
            response=client.post(path,json=command);self.assertEqual(response.status_code,200,response.text)
            self.assertEqual(response.json()['scope']['purpose'],'intraday')


if __name__=='__main__':unittest.main()
