"""Authenticated synthetic business loop; no formal contract or market writes."""
import json,os,sqlite3,unittest
from unittest.mock import patch
from tests import test_energy_review_workbench as base
from cecep_console import energy_period_report as reports
from cecep_console.energy_store import opened
from cecep_console.knowledge_core import Access
from cecep_console.model_settings import ModelSettings

class PlanBusinessTests(unittest.TestCase):
    setUp=base.ReviewWorkbenchTests.setUp
    tearDown=base.ReviewWorkbenchTests.tearDown
    get=base.ReviewWorkbenchTests.get
    post=base.ReviewWorkbenchTests.post
    context=base.ReviewWorkbenchTests.context

    def test_unfinished_metering_and_bill_are_not_report_facts(self):
        from cecep_console.energy_business_records import capture
        for kind,values in [('metering',{'quantity':5}),('settlement',{'amount':0,'currency':'USD','amount_basis':'gross'}),('submission',{'quantity':5})]:
            self.post('/api/v1/energy/business-records',{'source_id':self.f.sid,'object_name':'合成观察对象','kind':kind,'start':'2025-01-01T12:00:00Z','end':'2025-01-01T13:00:00Z','origin':'research','basis':'隔离软件时点检查','values':values})
        scope={'source_id':self.f.sid,'mode':'reconstruction','period_start':'2025-01-01T00:00:00+00:00','observed_until':'2025-01-01T12:20:00+00:00'}
        with opened(self.f.db) as c:items=capture(c,scope)
        self.assertEqual([x['kind'] for x in items],['submission'])

    def test_adopted_plan_without_contract_draft_links_execution_and_freezes_variance(self):
        pid=self.f.plan();p=self.get('/api/v1/energy/plans/'+pid)
        self.post('/api/v1/energy/plans/'+pid+'/archive',{**self.scope(p),'confirmed':True,'reason':'显式隔离量价研究采用，无合同草案'})
        state=self.get('/api/v1/energy/plans/'+pid+'/business');self.assertTrue(state['adopted']);self.assertIsNone(state['draft'])
        def record(kind,values,**extra):
            return self.post('/api/v1/energy/business-records',{'source_id':self.f.sid,'object_name':'合成执行对象','kind':kind,'start':p['points'][12]['start'],'end':p['points'][12]['end'],'origin':'research','basis':'隔离软件执行记录，非真实交易原件','values':values,**extra})['id']
        refs=[record('submission',{'quantity':10,'price':30,'currency':'USD'}),record('clearing',{'quantity':9,'price':-1,'currency':'USD','stage':'day_ahead'}),record('clearing',{'quantity':8,'price':0,'currency':'USD','stage':'real_time'})]
        meter=record('metering',{'quantity':8.5});refs.append(meter)
        for rid in refs:self.post('/api/v1/energy/plans/'+pid+'/business/executions',{'record_id':rid,'object_name':'合成执行对象'})
        body={'source_id':self.f.sid,'period':'day','date':p['day'],'observed_until':'2025-01-02T00:00:00Z','mode':'reconstruction'}
        first=self.post('/api/v1/energy/period-reports',body,key='execution-without-contract')
        newer=record('metering',{'quantity':8},replaces=meter,reason='补充合成计量版本')
        self.post('/api/v1/energy/plans/'+pid+'/business/executions',{'record_id':newer,'object_name':'合成执行对象'})
        with sqlite3.connect(self.f.root/'auth.sqlite3') as db:who='local:'+db.execute('SELECT user_id FROM auth_account').fetchone()[0]
        analysis={'mode':'deterministic_tools_only','status':'not_configured','summary':'隔离固定执行对照','recommendations':[],'risks':[],'counterview':[]}
        with patch('cecep_console.energy_runtime.task_access',return_value=Access(principal=who)),patch('cecep_console.energy_guidance.analyze',return_value=analysis):self.assertTrue(reports.run_one(self.f.db))
        saved=self.get('/api/v1/energy/period-reports/'+self.get('/api/v1/energy/period-reports/jobs/'+first['job_id'])['report_id'])
        self.assertEqual(saved['evidence']['status'],'verified');item=saved['body']['business_plans'][0]
        self.assertEqual(item['archive_kind'],'adoption_only');self.assertNotIn('draft',item['archive'])
        row=item['comparisons'][0];self.assertIsNone(row['planned_quantity']);self.assertEqual(row['submitted_quantity'],10);self.assertEqual(row['day_ahead_cleared_quantity'],9)
        self.assertEqual(row['real_time_cleared_quantity'],8);self.assertEqual(row['metered_quantity'],8.5);self.assertEqual(row['clearing_difference'],-1);self.assertEqual(row['metering_difference'],-.5)
        self.assertIsNone(row['formal_net']);self.assertEqual(len(self.get('/api/v1/energy/plans/'+pid+'/business')['executions']),4)
        self.assertEqual(self.get('/api/v1/energy/plans/'+pid)['points'],p['points'])

    def seed(self):
        pid=self.f.plan();p=self.get('/api/v1/energy/plans/'+pid)
        contract=self.post('/api/v1/energy/business-records',{'source_id':self.f.sid,'object_name':'合成研究对象','kind':'contract','start':'2025-01-01T00:00:00Z','end':'2025-01-02T00:00:00Z','origin':'research','basis':'合成合同原件声明，非正式资料','values':{'quantity':100,'price':-2,'currency':'USD'},'contract_details':{'name':'合成研究合同','number':'SYN-001','counterparty':'合成对手方','price_mode':'fixed','rights_holder':'合成主体','allocation_basis':'合成原件分配条款'}})['id']
        body={'expected_revision':0,'object_name':'合成研究对象','contract_id':contract,'quote_currency':'USD','average_power_assumption':True,'rows':[{'start':p['points'][12]['start'],'quantity':0,'price':0,'contract_quantity':0,'reason':'合成原件分解核对'}],'reason':'显式软件业务草案'}
        self.post('/api/v1/energy/plans/'+pid+'/business',body)
        return pid,p,contract,body

    def scope(self,p):return {'source_id':p['source_id'],'day':p['day'],'cutoff':p['cutoff_at'],'mode':p['mode']}

    def archive(self,pid,p):
        d=self.get('/api/v1/energy/plans/'+pid+'/business')['draft']
        payload={**self.scope(p),'confirmed':True,'reason':'合成完整业务方案核对'}
        self.post('/api/v1/energy/plans/'+pid+'/archive',payload,expected=409)
        self.post('/api/v1/energy/plans/'+pid+'/archive',{**payload,'business_draft_id':d['id'],'business_confirmed':True})
        return d

    def test_zero_values_contract_metadata_and_stale_version(self):
        pid,p,c,b=self.seed();state=self.get('/api/v1/energy/plans/'+pid+'/business')
        self.assertEqual(state['draft']['body']['rows'][0]['price'],0)
        self.assertEqual(state['draft']['contract']['contract_details']['counterparty'],'合成对手方')
        self.assertFalse(state['analysis_current']);self.assertFalse(state['formal_settlement'])
        self.post('/api/v1/energy/plans/'+pid+'/business',b,expected=409)
        changed={**b,'expected_revision':1,'rows':[{**b['rows'][0],'price':-3}]}
        a=self.post('/api/v1/energy/plans/'+pid+'/business',changed,key='business-retry-key')
        self.assertEqual(a,self.post('/api/v1/energy/plans/'+pid+'/business',changed,key='business-retry-key'))
        self.assertEqual(self.get('/api/v1/energy/plans/'+pid)['points'],p['points'])
        with opened(self.f.db) as db:self.assertEqual([tuple(r) for r in db.execute('SELECT * FROM energy_prediction ORDER BY run_id,start_at')],self.original_predictions)

    def test_archive_execution_and_report_keep_fixed_versions(self):
        pid,p,c,b=self.seed();d=self.archive(pid,p)
        self.post('/api/v1/energy/plans/'+pid+'/business',{**b,'expected_revision':1},expected=409)
        def record(kind,values):return self.post('/api/v1/energy/business-records',{'source_id':self.f.sid,'object_name':'合成研究对象','kind':kind,'start':p['points'][12]['start'],'end':p['points'][12]['end'],'origin':'research','basis':'合成执行原件，不是正式受理','values':values})['id']
        records=[record('submission',{'quantity':0,'price':0,'currency':'USD'}),record('clearing',{'quantity':0,'price':-3,'currency':'USD','stage':'day_ahead'}),record('clearing',{'quantity':0,'price':0,'currency':'USD','stage':'real_time'})]
        for rid in records:self.post('/api/v1/energy/plans/'+pid+'/business/executions',{'business_draft_id':d['id'],'record_id':rid})
        report_body={'source_id':self.f.sid,'period':'day','date':'2025-01-01','observed_until':'2025-01-02T00:00:00Z','mode':'reconstruction'}
        job=self.post('/api/v1/energy/period-reports',report_body,key='fixed-business-loop-report')
        late=record('metering',{'quantity':-2})
        self.post('/api/v1/energy/plans/'+pid+'/business/executions',{'business_draft_id':d['id'],'record_id':late})
        self.assertEqual(job,self.post('/api/v1/energy/period-reports',report_body,key='fixed-business-loop-report'))
        with sqlite3.connect(self.f.root/'auth.sqlite3') as db:who='local:'+db.execute('SELECT user_id FROM auth_account').fetchone()[0]
        analysis={'mode':'deterministic_tools_only','status':'not_configured','summary':'合成固定业务对照','recommendations':[],'risks':[],'counterview':[]}
        with patch('cecep_console.energy_runtime.task_access',return_value=Access(principal=who)),patch('cecep_console.energy_guidance.analyze',return_value=analysis):self.assertTrue(reports.run_one(self.f.db))
        state=self.get('/api/v1/energy/period-reports/jobs/'+job['job_id']);self.assertEqual(state['state'],'succeeded')
        fixed=self.get('/api/v1/energy/period-reports/'+state['report_id']);self.assertEqual(fixed['evidence']['status'],'verified')
        capture=fixed['body']['business_plans'][0]
        self.assertEqual(capture['archive']['draft']['id'],d['id']);self.assertEqual(len(capture['executions']),3)
        self.assertEqual(len(self.get('/api/v1/energy/plans/'+pid+'/business')['executions']),4)
        self.assertIsNone(fixed['body']['formal_net'])

    def test_reassessment_reads_business_and_inherits_immutable_draft(self):
        from cecep_console.energy_runtime import run_one
        pid,p,c,b=self.seed();d=self.get('/api/v1/energy/plans/'+pid+'/business')['draft']
        job=self.post('/api/v1/energy/plans/'+pid+'/reassess',{**self.scope(p),'selected_start':b['rows'][0]['start'],'reason':'合成合同与草案重新核查'},key='business-reassessment')
        with patch('cecep_console.energy_agent.load_settings',return_value=ModelSettings()):
            for _ in range(20):
                state=self.get('/api/v1/energy/tasks/'+job['job_id'])
                if state['state'] in ('succeeded','failed'):break
                self.assertTrue(run_one(self.f.db))
        state=self.get('/api/v1/energy/tasks/'+job['job_id']);self.assertEqual(state['state'],'succeeded',state)
        new=self.get('/api/v1/energy/plans/'+state['plan_id']);business=self.get('/api/v1/energy/plans/'+new['id']+'/business')
        self.assertEqual(new['analysis']['business_hash'],d['content_hash']);self.assertTrue(business['analysis_current'])
        self.assertEqual(business['draft']['contract']['id'],c);self.assertEqual(new['points'],p['points'])
        self.assertEqual(self.get('/api/v1/energy/plans/'+pid+'/business')['draft']['id'],d['id'])

    def test_queued_reassessment_cannot_rebind_new_business(self):
        from cecep_console.energy_runtime import run_one
        pid,p,c,b=self.seed();payload={**self.scope(p),'reason':'合成排队后资料变更核对'}
        job=self.post('/api/v1/energy/plans/'+pid+'/reassess',payload,key='queued-business-change')
        self.post('/api/v1/energy/plans/'+pid+'/business',{**b,'expected_revision':1,'rows':[{**b['rows'][0],'price':-1}]})
        self.assertEqual(job,self.post('/api/v1/energy/plans/'+pid+'/reassess',payload,key='queued-business-change'))
        with patch('cecep_console.energy_agent.load_settings',return_value=ModelSettings()):run_one(self.f.db)
        self.assertEqual(self.get('/api/v1/energy/tasks/'+job['job_id'])['state'],'failed')
        self.assertEqual(self.get('/api/v1/energy/plans/'+pid)['version'],1)

    def test_reader_and_other_source_cannot_bypass_business_routes(self):
        pid,p,c,b=self.seed()
        with sqlite3.connect(self.f.root/'auth.sqlite3') as db:who='local:'+db.execute('SELECT user_id FROM auth_account').fetchone()[0]
        self.client.headers['x-knowledge-token']='business-scope-test'
        def policy(scopes,roles):return patch.dict(os.environ,{'CECEP_KNOWLEDGE_ACCESS_JSON':json.dumps({'business-scope-test':{'principal':who,'roles':roles,'scopes':scopes,'visibilities':['public','internal'],'environments':['research','synthetic']}})})
        with policy([self.f.sid],['reader']):
            self.assertFalse(self.get('/api/v1/energy/plans/'+pid+'/business')['can_write'])
            self.post('/api/v1/energy/plans/'+pid+'/business',b,expected=403)
        with policy(['other-source'],['reader','editor']):
            self.assertEqual(self.client.get('/api/v1/energy/plans/'+pid+'/business').status_code,403)
            self.post('/api/v1/energy/plans/'+pid+'/business',b,expected=403)

    def test_report_uses_visible_wall_clock_not_older_model_input_batch(self):
        body={'source_id':self.f.sid,'period':'day','date':'2025-01-01','observed_until':'2025-01-01T12:20:00Z','mode':'reconstruction','simulation_id':'explicit-clock-fixture'}
        session={'source_id':self.f.sid,'day':'2025-01-01','policy':{'end':'2025-01-02T00:00:00Z'}}
        with opened(self.f.db) as c,patch('cecep_console.energy_simulation.get_session',return_value=session),patch('cecep_console.energy_simulation.get_state',return_value={'business_time':'2025-01-01T12:00:00Z'}),patch('cecep_console.energy_wallclock.metadata',return_value={'source_now':'2025-01-01T12:30:00Z','is_current_cycle':True}):
            self.assertEqual(reports.normalize(c,body)['observed_until'],'2025-01-01T12:20:00+00:00')
            with self.assertRaises(ValueError):reports.normalize(c,{**body,'observed_until':'2025-01-01T12:31:00Z'})
