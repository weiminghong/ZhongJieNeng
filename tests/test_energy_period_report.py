import json,sqlite3,unittest
from unittest.mock import patch
from tests import test_energy_workflow as fixtures
from tests.report_instance_helpers import approve_all
from cecep_console import energy_period_report as reports
from cecep_console.energy_store import opened,digest
from cecep_console.energy_workflow import mutate
from cecep_console.knowledge_core import Access

class PeriodReportTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.EnergyFlow(methodName='runTest');self.f.setUp();reports.initialize(self.f.db);self.access=Access(principal=self.f.actor)
        pid=self.f.plan();mutate(self.f.db,'archive',pid,{**self.f.body,'confirmed':True,'reason':'显式测试归档'},self.f.actor,'period-fixture-archive')
        self.pid=pid;self.rid=mutate(self.f.db,'review',pid,{**self.f.body,'observed_until':'2025-01-02T00:00:00Z'},self.f.actor,'period-fixture-review')['review_id']
        self.body={'source_id':self.f.sid,'period':'day','date':'2025-01-01','observed_until':'2025-01-02T00:00:00Z','mode':'reconstruction'}
    def tearDown(self):self.f.tearDown()
    def generate(self,key='period-generate'):
        job=reports.enqueue(self.f.db,self.body,self.f.actor,key,self.access)
        analysis={'status':'not_configured','mode':'deterministic_tools_only','summary':'显式测试工具汇总','recommendations':[],'risks':[],'counterview':[]}
        with patch('cecep_console.energy_runtime.task_access',return_value=self.access),patch('cecep_console.energy_guidance.analyze',return_value=analysis):self.assertTrue(reports.run_one(self.f.db))
        with opened(self.f.db) as c:
            row=c.execute('SELECT * FROM energy_period_report_job WHERE id=?',(job['job_id'],)).fetchone();self.assertEqual(row['state'],'succeeded',row['error']);return reports.detail(c,row['result_id'])
    def test_periods_use_calendar_week_and_month(self):
        self.assertEqual(reports.bounds('week','2025-01-01'),('2024-12-30T00:00:00+00:00','2025-01-06T00:00:00+00:00'))
        self.assertEqual(reports.bounds('month','2024-02-04')[1],'2024-03-01T00:00:00+00:00')
        with self.assertRaises(ValueError):reports.bounds('month','bad')
    def test_real_snapshot_reference_six_sections_and_deduplicated_hours(self):
        p=self.generate();self.assertEqual(len(p['body']['sections']),6);self.assertEqual(p['body']['covered_hours'],24)
        self.assertIsNone(p['body']['formal_net']);self.assertEqual(p['body']['analysis']['mode'],'deterministic_tools_only')
        with opened(self.f.db) as c:
            refs=list(c.execute('SELECT * FROM energy_period_report_input WHERE report_id=?',(p['id'],)));self.assertEqual(len(refs),24);self.assertEqual({x['review_id'] for x in refs},{self.rid})
    def test_archive_requires_confirmation_and_is_immutable(self):
        p=self.generate();body={'confirmed':True,'opinion':'核对测试样本与缺项','content_hash':p['content_hash'],'workspace_hash':approve_all(self.f.db,p,self.f.actor,self.access)}
        with self.assertRaises(ValueError):reports.confirm(self.f.db,p['id'],{**body,'confirmed':False},self.f.actor,'bad-confirm',self.access)
        reports.confirm(self.f.db,p['id'],body,self.f.actor,'period-confirm',self.access)
        self.assertTrue(reports.confirm(self.f.db,p['id'],body,self.f.actor,'period-confirm',self.access)['archived'])
        with opened(self.f.db,write=True) as c:
            with self.assertRaises(sqlite3.IntegrityError):c.execute('UPDATE energy_period_report SET body_json=? WHERE id=?',('{}',p['id']))
        old=digest(p['body']);next_report=self.generate('period-append')
        self.assertEqual(next_report['revision'],2)
        with opened(self.f.db) as c:self.assertEqual(digest(reports.detail(c,p['id'])['body']),old)
    def test_cross_scope_key_and_unauthorized_reader_rejected(self):
        reports.enqueue(self.f.db,self.body,self.f.actor,'bound-request',self.access)
        with self.assertRaises(ValueError):reports.enqueue(self.f.db,{**self.body,'period':'week'},self.f.actor,'bound-request',self.access)
        with self.assertRaises(PermissionError):reports.enqueue(self.f.db,self.body,'reader','reader-command',Access(principal='reader',roles=('reader',)))
    def test_future_or_empty_period_cannot_create_success_report(self):
        with self.assertRaises(ValueError):reports.enqueue(self.f.db,{**self.body,'observed_until':'2025-01-03T00:00:00Z'},self.f.actor,'future-command',self.access)
        scope={**self.body,'date':'2025-01-03','observed_until':'2025-01-04T00:00:00Z'}
        with self.assertRaises(ValueError):reports.enqueue(self.f.db,scope,self.f.actor,'empty-period',self.access)

    def test_week_aggregates_actual_common_samples_not_daily_text_or_duplicate_snapshots(self):
        self.body.update(period='week',observed_until='2025-01-02T00:00:00Z')
        mutate(self.f.db,'review',self.pid,{**self.f.body,'observed_until':'2025-01-01T12:00:00Z'},self.f.actor,'period-half-day')
        p=self.generate();self.assertEqual(p['body']['covered_hours'],24);self.assertEqual(p['body']['expected_hours'],168)
        self.assertEqual(p['body']['metrics']['power_adoption']['count'],23)  # Fixture retains one missing PV actual; price is still paired.

    def test_evidence_resolves_exact_report_hours_and_remains_fixed_after_new_review(self):
        p=self.generate()
        with opened(self.f.db) as c:first=reports.report_evidence(c,p)
        self.assertEqual(first['status'],'verified');self.assertEqual(len(first['points']),24)
        self.assertEqual(first['plans'][0]['status'],'verified')
        self.assertEqual(first['plans'][0]['reason'],'显式测试业务理由')
        self.assertEqual(first['plans'][0]['archive_reason'],'显式测试归档')
        self.assertEqual(first['points'][0]['plan_ref'],first['plans'][0]['plan_ref'])
        self.assertIsNone(first['points'][0]['pv_actual'])
        self.assertEqual(first['points'][1]['day_price_actual'],11)
        self.assertEqual(first['points'][1]['rt_price_actual'],13)
        mutate(self.f.db,'review',self.pid,{**self.f.body,'observed_until':'2025-01-01T12:00:00Z'},self.f.actor,'later-partial-review')
        with opened(self.f.db) as c:self.assertEqual(reports.report_evidence(c,reports.detail(c,p['id'])),first)

    def test_report_risk_handling_snapshot_does_not_change_after_later_action(self):
        from cecep_console import energy_plan_risk
        p=self.generate();self.assertTrue(p['body']['risk_records'])
        original=digest(p['body']['risk_records'])
        risk=self.f.details(self.pid)['analysis']['adopted_risk'];warning=risk['warnings'][0]
        energy_plan_risk.handle(self.f.db,self.pid,{**{k:self.f.body[k] for k in ('source_id','day','cutoff','mode')},'risk_key':warning['key'],'risk_digest':risk['reference_digest'],'state':'acknowledged','reason':'软件测试明确知悉，仍需核实原条件','confirmed':True},self.f.actor,'fixture-risk-after-report',self.access)
        with opened(self.f.db) as c:self.assertEqual(digest(reports.detail(c,p['id'])['body']['risk_records']),original)
        updated=self.generate('after-risk-handled')
        self.assertTrue(any(x['handling'] and x['handling']['state_name']=='已知悉' for x in updated['body']['risk_records']))

    def test_evidence_excludes_future_and_other_hours_in_the_same_review(self):
        self.body['observed_until']='2025-01-01T12:00:00Z'
        p=self.generate()
        with opened(self.f.db) as c:evidence=reports.report_evidence(c,p)
        self.assertEqual(evidence['status'],'verified');self.assertEqual(len(evidence['points']),12)
        self.assertTrue(all(x['end']<=p['observed_until'] for x in evidence['points']))
        self.assertEqual(evidence['points'][-1]['start'],'2025-01-01T11:00:00+00:00')

    def test_unverifiable_evidence_does_not_substitute_other_saved_samples(self):
        from unittest.mock import Mock
        p=self.generate()
        with opened(self.f.db) as c:inputs=[dict(r) for r in c.execute('SELECT * FROM energy_period_report_input WHERE report_id=? ORDER BY start_at',(p['id'],))]
        inputs[0]['sample_hash']='explicit-invalid-software-fixture'
        with opened(self.f.db) as c:
            proxy=Mock(wraps=c)
            proxy.execute.side_effect=lambda sql,args=(): Mock(fetchall=lambda:inputs) if sql.startswith('SELECT * FROM energy_period_report_input') else c.execute(sql,args)
            evidence=reports.report_evidence(proxy,p)
        self.assertEqual(evidence['status'],'unavailable');self.assertEqual(evidence['points'],[])
        self.assertTrue(any('样本无法核验' in x['reason'] for x in evidence['issues']))

    def test_unverifiable_plan_rationale_is_not_attributed_to_a_decision(self):
        from unittest.mock import Mock
        p=self.generate()
        with opened(self.f.db) as c:
            proxy=Mock(wraps=c)
            def execute(sql,args=()):
                result=c.execute(sql,args)
                if sql.startswith('SELECT p.*,a.created_at AS archived_at'):
                    row=dict(result.fetchone());row['snapshot_hash']='invalid-plan-software-fixture'
                    return Mock(fetchone=lambda:row)
                return result
            proxy.execute.side_effect=execute
            evidence=reports.report_evidence(proxy,p)
        self.assertEqual(evidence['status'],'verified')
        self.assertEqual(len(evidence['points']),24)
        self.assertEqual(evidence['plans'][0]['status'],'unavailable')
        self.assertNotIn('reason',evidence['plans'][0])

    def test_conflicting_archives_do_not_silently_choose_last_plan(self):
        second=self.f.plan(key='second-period-plan')
        mutate(self.f.db,'archive',second,{**self.f.body,'confirmed':True,'reason':'第二个研究对象'},self.f.actor,'second-period-archive')
        mutate(self.f.db,'review',second,{**self.f.body,'observed_until':'2025-01-02T00:00:00Z'},self.f.actor,'second-period-review')
        with opened(self.f.db) as c:
            scope=reports.normalize(c,self.body)
            with self.assertRaisesRegex(ValueError,'唯一配对'):reports.collect(c,scope)

    def test_simulated_effective_versions_are_joined_per_hour(self):
        from cecep_console.energy_store import action
        second=self.f.plan(key='second-effective-plan')
        mutate(self.f.db,'archive',second,{**self.f.body,'confirmed':True,'reason':'第二个时段采用'},self.f.actor,'effective-archive')
        mutate(self.f.db,'review',second,{**self.f.body,'observed_until':'2025-01-02T00:00:00Z'},self.f.actor,'effective-review')
        with opened(self.f.db,write=True) as c:
            for pid in [self.pid,second]:
                bid=c.execute('SELECT bundle_id FROM energy_plan WHERE id=?',(pid,)).fetchone()[0]
                action(c,self.f.actor,'simulation_bundle_bound',bid,{'session_id':'explicit-fixture-session'})
        effective={f'2025-01-01T{h:02d}:00:00+00:00':{'plan_id':self.pid if h<12 else second} for h in range(24)}
        with patch('cecep_console.energy_simulation_effects.adoption_map',return_value=effective),opened(self.f.db) as c:
            scope={**reports.normalize(c,self.body),'simulation_id':'explicit-fixture-session'}
            rows,excluded,_=reports.collect(c,scope)
        self.assertEqual(len(rows),24);self.assertEqual(len(excluded),0)
        self.assertTrue(all(r['plan_id']==self.pid for r in rows[:12]))
        self.assertTrue(all(r['plan_id']==second for r in rows[12:]))

    def test_lesson_requires_archived_report_and_retains_conditions(self):
        p=self.generate();body={'section_key':'prediction','conclusion':'uncertain','conditions':'仅本期已配对样本','reason':'继续观察后续实际','confirmed':True}
        with self.assertRaises(ValueError):reports.keep_lesson(self.f.db,p['id'],body,self.f.actor,'unarchived-lesson',self.access)
        reports.confirm(self.f.db,p['id'],{'confirmed':True,'opinion':'核对本报告','content_hash':p['content_hash'],'workspace_hash':approve_all(self.f.db,p,self.f.actor,self.access)},self.f.actor,'archive-for-lesson',self.access)
        reports.keep_lesson(self.f.db,p['id'],body,self.f.actor,'saved-lesson',self.access)
        self.assertTrue(reports.keep_lesson(self.f.db,p['id'],body,self.f.actor,'saved-lesson',self.access)['saved'])
        with opened(self.f.db) as c:self.assertEqual(reports.detail(c,p['id'])['lessons'][0]['conclusion'],'uncertain')

    def test_authenticated_http_generate_read_archive(self):
        import os
        from fastapi.testclient import TestClient
        from cecep_console.energy_api import create_app
        env={'CECEP_DB_PATH':str(self.f.root/'report-auth.sqlite3'),'CECEP_AUTH_REQUIRED':'1','CECEP_KNOWLEDGE_ACCESS_JSON':''}
        with patch.dict(os.environ,env):
            app=create_app(self.f.db,start_worker=False)
            with TestClient(app) as client:
                self.assertEqual(client.get('/api/v1/energy/period-reports',params={'source_id':self.f.sid}).status_code,401)
                self.assertEqual(client.post('/api/v1/auth/register',json={'username':'period_report_fixture','display_name':'报告测试人员','password':'isolated-report-pass','confirm_password':'isolated-report-pass'}).status_code,200)
                response=client.post('/api/v1/energy/period-reports',json={'key':'http-report-generate','payload':self.body});self.assertEqual(response.status_code,200,response.text)
                analysis={'status':'not_configured','mode':'deterministic_tools_only','summary':'测试汇总','recommendations':[],'risks':[],'counterview':[]}
                with patch('cecep_console.energy_guidance.analyze',return_value=analysis):self.assertTrue(reports.run_one(self.f.db))
                task=client.get('/api/v1/energy/period-reports/jobs/'+response.json()['job_id']).json();self.assertEqual(task['state'],'succeeded')
                rid=task['report_id'];p=client.get('/api/v1/energy/period-reports/'+rid).json();self.assertEqual(p['operator_name'],'报告测试人员');self.assertNotIn('actor',p)
                self.assertEqual(p['evidence']['status'],'verified');self.assertEqual(len(p['evidence']['points']),24)
                response=client.post('/api/v1/energy/period-reports/'+rid+'/archive',json={'key':'http-report-confirm','payload':{'confirmed':True,'opinion':'已核对范围和依据','content_hash':p['content_hash'],'workspace_hash':approve_all(self.f.db,p,self.f.actor,self.access)}});self.assertEqual(response.status_code,200,response.text)
                saved=client.get('/api/v1/energy/period-reports/'+rid).json();self.assertIsNotNone(saved['archive']);self.assertEqual(saved['archive']['operator_name'],'报告测试人员')

if __name__=='__main__':unittest.main()
