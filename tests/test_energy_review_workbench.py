"""Authenticated software contracts; no production business records or real LLM calls."""
import json,os,sqlite3,unittest
from unittest.mock import patch
from tests import test_energy_end_to_end_contract as authenticated
from cecep_console import energy_period_report as reports
from cecep_console.energy_store import opened
from cecep_console.knowledge_core import Access
from cecep_console.model_settings import ModelSettings

class ReviewWorkbenchTests(unittest.TestCase):
    def setUp(self):
        from tests import test_energy_workflow as fixtures
        original=fixtures.import_original
        def synthetic(path,db):
            from pathlib import Path
            p=Path(path);data=json.loads(p.read_text());data['datasets'][0]['source_mode']='synthetic';p.write_text(json.dumps(data));return original(path,db)
        with patch.object(fixtures,'import_original',side_effect=synthetic):authenticated.AuthenticatedWorkflowTests.setUp(self)
    tearDown=authenticated.AuthenticatedWorkflowTests.tearDown
    get=authenticated.AuthenticatedWorkflowTests.get
    post=authenticated.AuthenticatedWorkflowTests.post
    context=authenticated.AuthenticatedWorkflowTests.context

    def review_all(self,p):
        route='/api/v1/energy/period-reports/'+p['id']
        for item in self.get(route)['instance_review']['items']:
            if item.get('judgement',{}).get('kind')=='zero_error' and not item['fields']['conclusion']:
                result=self.post(route+'/instances',{'item_id':item['id'],'expected_token':item['token'],'operation':'edit',
                    'fields':{**item['fields'],'conclusion':'隔离共同样本误差均为零，没有进一步改善空间'},'reason':'隔离人工明确核对零误差样本'})
                item=next(x for x in result['instance_review']['items'] if x['id']==item['id'])
            self.post(route+'/instances',{'item_id':item['id'],'expected_token':item['token'],'operation':'approve','reason':''})
        return self.get(route)['instance_review']['hash']
    def record(self,kind='clearing',**updates):
        return dict(source_id=self.f.sid,object_name='合成研究对象',kind=kind,start='2025-01-01T00:00:00Z',end='2025-01-01T01:00:00Z',origin='research',basis='显式软件资料，非真实业务单据',values={'quantity':0,'price':-3,'currency':'USD','stage':'day_ahead'},**updates)

    def test_zero_negative_prices_links_and_two_clearing_roles(self):
        first=self.post('/api/v1/energy/business-records',self.record())['id']
        second=self.post('/api/v1/energy/business-records',self.record(related_id=first)|{'values':{'quantity':0,'price':0,'currency':'USD','stage':'real_time'}})['id']
        data=self.get('/api/v1/energy/business-records/'+second,{'source_id':self.f.sid})
        self.assertEqual(data['values']['price'],0)
        self.assertEqual(data['values']['quantity'],0)
        self.assertEqual(data['related_total'],2)
        self.assertEqual(data['verification'],'unverified')
        self.assertFalse(data['market_submission_performed']);self.assertFalse(data['settlement_calculated'])
        old=self.get('/api/v1/energy/business-records/'+first,{'source_id':self.f.sid})
        self.assertEqual(old['values']['price'],-3)
        self.assertEqual(old['operator_name'],'隔离主流程验收')
        reverse=self.record('metering',related_id=first)|{'values':{'quantity':-2}}
        self.post('/api/v1/energy/business-records',reverse,expected=409)
        reverse['values']['direction']='import'
        reverse['external']=dict(institution='隔离单位',document_number='reverse',line_number='1',revision='1')
        net=self.post('/api/v1/energy/business-records',reverse)['id']
        self.assertEqual(self.get('/api/v1/energy/business-records/'+net,{'source_id':self.f.sid})['values']['quantity'],-2)

    def test_version_retry_and_no_change(self):
        body=self.record();first=self.post('/api/v1/energy/business-records',body,key='record-idempotent')
        self.assertEqual(first,self.post('/api/v1/energy/business-records',body,key='record-idempotent'))
        self.post('/api/v1/energy/business-records',{**body,'basis':'不同的业务依据'},key='record-idempotent',expected=409)
        self.post('/api/v1/energy/business-records',{**body,'replaces':first['id'],'reason':'只有理由没有改动'},expected=409)
        new=self.post('/api/v1/energy/business-records',{**body,'replaces':first['id'],'reason':'显式补充价格原值','values':{**body['values'],'price':1}})
        p=self.get('/api/v1/energy/business-records/'+first['id'],{'source_id':self.f.sid})
        self.assertEqual(p['values']['price'],-3);self.assertEqual(p['superseded_by'],new['id'])

    def test_report_freezes_business_versions_at_submission_and_retries_same_job(self):
        record=self.post('/api/v1/energy/business-records',self.record())['id']
        body={'source_id':self.f.sid,'period':'day','date':'2025-01-01','observed_until':'2025-01-02T00:00:00Z','mode':'reconstruction'}
        queued=self.post('/api/v1/energy/period-reports',body,key='fixed-business-report')
        self.post('/api/v1/energy/business-records',{**self.record(),'replaces':record,'reason':'提交后另存业务原值','values':{'quantity':1,'price':2,'currency':'USD','stage':'day_ahead'}})
        self.assertEqual(queued,self.post('/api/v1/energy/period-reports',body,key='fixed-business-report'))
        with sqlite3.connect(self.f.root/'auth.sqlite3') as c:who='local:'+c.execute('SELECT user_id FROM auth_account').fetchone()[0]
        analysis={'mode':'deterministic_tools_only','status':'not_configured','summary':'显式固定业务资料软件核对','recommendations':[],'risks':[],'counterview':[]}
        with patch('cecep_console.energy_runtime.task_access',return_value=Access(principal=who)),patch('cecep_console.energy_guidance.analyze',return_value=analysis):self.assertTrue(reports.run_one(self.f.db))
        job=self.get('/api/v1/energy/period-reports/jobs/'+queued['job_id']);self.assertEqual(job['state'],'succeeded')
        p=self.get('/api/v1/energy/period-reports/'+job['report_id'])
        self.assertEqual(p['body']['business_records'][0]['id'],record)
        self.assertEqual(p['body']['business_records'][0]['values']['price'],-3)
        self.assertIsNone(p['body']['formal_net'])
        self.assertEqual(p['evidence']['status'],'verified')
        self.post('/api/v1/energy/period-reports/'+p['id']+'/archive',{'confirmed':True,'opinion':'核对固定版本与登记声明','content_hash':p['content_hash'],'workspace_hash':self.review_all(p)})
        self.post('/api/v1/energy/period-reports/'+p['id']+'/lessons',{'section_key':'prediction','conclusion':'uncertain','conditions':'只供本来源研究参考','reason':'有固定样本，业务资料仍待核验','purpose':'intraday','confirmed':True})

    def test_missing_money_and_scope_cannot_be_defaulted(self):
        body=self.record()
        for change in ({'values':{'quantity':0,'price':0,'stage':'day_ahead'}},{'values':{'quantity':True,'price':1,'stage':'day_ahead','currency':'USD'}},{'origin':''},{'basis':'短'},{'actor':'伪造操作人'}):
            self.post('/api/v1/energy/business-records',{**body,**change},expected=409)
        self.post('/api/v1/energy/business-records',{**body,'kind':'settlement','values':{'amount':0,'currency':'USD'}},expected=409)
        saved=self.post('/api/v1/energy/business-records',{**body,'kind':'settlement','values':{'amount':0,'currency':'USD','amount_basis':'unspecified'}})
        self.assertTrue(saved['id'])

    def test_reader_and_foreign_source_cannot_write_or_read_record(self):
        first=self.post('/api/v1/energy/business-records',self.record())['id']
        with sqlite3.connect(self.f.root/'auth.sqlite3') as c:who='local:'+c.execute('SELECT user_id FROM auth_account').fetchone()[0]
        self.client.headers['x-knowledge-token']='explicit-review-policy'
        def policy(sid,roles):return patch.dict(os.environ,{'CECEP_KNOWLEDGE_ACCESS_JSON':json.dumps({'explicit-review-policy':{'principal':who,'roles':roles,'scopes':[sid],'visibilities':['public','internal'],'environments':['research','synthetic']}})})
        with policy(self.f.sid,['reader']):
            data=self.get('/api/v1/energy/business-records',{'source_id':self.f.sid,'day':'2025-01-01'})
            self.assertFalse(data['can_write']);self.post('/api/v1/energy/business-records',self.record(),expected=403)
        with policy('other-source',['reader','editor']):
            self.assertEqual(self.client.get('/api/v1/energy/business-records/'+first,params={'source_id':self.f.sid}).status_code,403)
            self.post('/api/v1/energy/business-records',self.record(),expected=403)

    def test_saved_report_lookup_respects_period_mode_and_observation_cutoff(self):
        with sqlite3.connect(self.f.root/'auth.sqlite3') as c:who='local:'+c.execute('SELECT user_id FROM auth_account').fetchone()[0]
        created=[]
        analysis={'mode':'deterministic_tools_only','status':'not_configured','summary':'显式查询范围软件验证','recommendations':[],'risks':[],'counterview':[]}
        for day,period,cutoff in [('2025-01-01','day','2025-01-01T12:00:00Z'),('2025-01-01','day','2025-01-02T00:00:00Z'),('2025-01-02','day','2025-01-03T00:00:00Z'),('2025-01-01','week','2025-01-02T00:00:00Z')]:
            job=self.post('/api/v1/energy/period-reports',{'source_id':self.f.sid,'period':period,'date':day,'observed_until':cutoff,'mode':'reconstruction'})
            with patch('cecep_console.energy_runtime.task_access',return_value=Access(principal=who)),patch('cecep_console.energy_guidance.analyze',return_value=analysis):self.assertTrue(reports.run_one(self.f.db))
            created.append(self.get('/api/v1/energy/period-reports/jobs/'+job['job_id'])['report_id'])
        query={'source_id':self.f.sid,'period':'day','date':'2025-01-01','mode':'reconstruction'}
        rows=self.get('/api/v1/energy/period-reports',query)
        self.assertEqual([x['id'] for x in rows['items']],[created[1],created[0]])
        rows=self.get('/api/v1/energy/period-reports',{**query,'observed_until':'2025-01-01T18:00:00Z'})
        self.assertEqual([x['id'] for x in rows['items']],[created[0]])
        self.assertEqual(self.get('/api/v1/energy/period-reports',{**query,'mode':'strict'})['total'],0)
        self.assertEqual(self.get('/api/v1/energy/period-reports',{**query,'period':'week'})['items'][0]['id'],created[3])
        self.assertEqual(self.get('/api/v1/energy/period-reports',{'source_id':self.f.sid})['total'],4)
        self.assertEqual(self.client.get('/api/v1/energy/period-reports',params={**query,'period':'wrong'}).status_code,409)

    def report(self):
        with sqlite3.connect(self.f.root/'auth.sqlite3') as c:who='local:'+c.execute('SELECT user_id FROM auth_account').fetchone()[0]
        queued=self.post('/api/v1/energy/period-reports',{'source_id':self.f.sid,'period':'day','date':'2025-01-01','observed_until':'2025-01-02T00:00:00Z','mode':'reconstruction'})
        analysis={'mode':'deterministic_tools_only','status':'not_configured','summary':'显式软件复盘汇总','recommendations':[],'risks':[],'counterview':[]}
        with patch('cecep_console.energy_runtime.task_access',return_value=Access(principal=who)),patch('cecep_console.energy_guidance.analyze',return_value=analysis):self.assertTrue(reports.run_one(self.f.db))
        job=self.get('/api/v1/energy/period-reports/jobs/'+queued['job_id']);self.assertEqual(job['state'],'succeeded')
        p=self.get('/api/v1/energy/period-reports/'+job['report_id'])
        self.post('/api/v1/energy/period-reports/'+p['id']+'/archive',{'confirmed':True,'opinion':'显式软件样本核对','content_hash':p['content_hash'],'workspace_hash':self.review_all(p)})
        self.post('/api/v1/energy/period-reports/'+p['id']+'/lessons',{'section_key':'prediction','conclusion':'supported','conditions':'限本来源事后研究，不能视为经营结论','reason':'显式共同样本核对','purpose':'intraday','confirmed':True},key='report-experience-confirm')
        case=self.get('/api/v1/energy/report-experiences',{'source_id':self.f.sid})['items'][0]
        return p,case,who

    def test_report_without_plan_confirms_case_and_preserves_report(self):
        p,case,who=self.report()
        self.assertEqual(case['state'],'active');self.assertEqual(case['purpose'],'intraday');self.assertEqual(case['operator_name'],'隔离主流程验收')
        self.assertEqual(case['reference_total'],0)
        with opened(self.f.db) as c:self.assertEqual(c.execute('SELECT count(*) FROM energy_plan').fetchone()[0],0)
        reread=self.get('/api/v1/energy/period-reports/'+p['id']);self.assertEqual(reread['content_hash'],p['content_hash'])
        self.post('/api/v1/energy/period-reports/'+p['id']+'/lessons',{'section_key':'prediction','conclusion':'supported','conditions':'限本来源事后研究，不能视为经营结论','reason':'显式共同样本核对','purpose':'day_ahead','confirmed':True},key='report-experience-confirm',expected=409)

    def test_actual_agent_tool_records_reuse_then_withdrawal_exclusion(self):
        p,case,who=self.report();ctx=self.context('2025-01-02','2025-01-02T12:00:00Z')
        from cecep_console import energy_agent
        scope={k:ctx[k] for k in ('source_id','day','cutoff','mode','context_key')};scope.update(purpose='intraday',skill='plan_research',question='显式软件验证后续案例核对')
        def run(key):
            access=Access(principal=who)
            with patch('cecep_console.energy_agent.load_settings',return_value=ModelSettings()):
                rid=energy_agent.start(self.f.db,scope,who,key,access);return energy_agent.execute(self.f.db,rid,access)
        first=run('report-case-used')
        fact=next(f for f in first['evidence'] if f.get('report_experience_id')==case['id'])
        self.assertEqual(fact['experience_decision'],'eligible')
        refs=self.get('/api/v1/energy/report-experiences/'+case['id']+'/references',{'source_id':self.f.sid})
        self.assertEqual(refs['items'][0]['decision_name'],'已核对，未引用')
        self.post('/api/v1/energy/report-experiences/'+case['id']+'?source_id='+self.f.sid,{'action':'withdraw','reason':'显式撤回，后续排除','confirmed':True})
        second=run('report-case-excluded')
        excluded=next(f for f in second['evidence'] if f.get('report_experience_id')==case['id'])
        self.assertEqual(excluded['experience_decision'],'excluded');self.assertNotIn(case['text'],excluded['text'])
        refs=self.get('/api/v1/energy/report-experiences/'+case['id']+'/references',{'source_id':self.f.sid})
        self.assertEqual(refs['total'],2);self.assertEqual(refs['items'][0]['decision_name'],'已排除')
        self.assertEqual(refs['items'][1]['decision_name'],'已核对，未引用')

    def test_preexisting_agent_contract_remains_fixed_after_new_experience(self):
        from cecep_console import energy_agent
        with sqlite3.connect(self.f.root/'auth.sqlite3') as c:who='local:'+c.execute('SELECT user_id FROM auth_account').fetchone()[0]
        ctx=self.context('2025-01-02','2025-01-02T12:00:00Z');scope={k:ctx[k] for k in ('source_id','day','cutoff','mode','context_key')};scope.update(purpose='intraday',skill='plan_research',question='显式软件已有任务合同不漂移')
        access=Access(principal=who);rid=energy_agent.start(self.f.db,scope,who,'preexisting-case-contract',access)
        self.report()
        with patch('cecep_console.energy_agent.load_settings',return_value=ModelSettings()):result=energy_agent.execute(self.f.db,rid,access)
        self.assertFalse(any(f.get('report_experience_id') for f in result['evidence']))

    def test_pending_task_keeps_its_case_snapshot_new_task_excludes_withdrawn_text(self):
        from cecep_console import energy_agent
        _,case,who=self.report();ctx=self.context('2025-01-02','2025-01-02T12:00:00Z')
        scope={k:ctx[k] for k in ('source_id','day','cutoff','mode','context_key')};scope.update(purpose='intraday',skill='plan_research',question='核对固定时点的经验适用状态')
        access=Access(principal=who);rid=energy_agent.start(self.f.db,scope,who,'before-case-withdrawal',access)
        self.post('/api/v1/energy/report-experiences/'+case['id']+'?source_id='+self.f.sid,{'action':'withdraw','reason':'后续分析停止使用此条','confirmed':True})
        later=energy_agent.start(self.f.db,scope,who,'after-case-withdrawal',access)
        with patch('cecep_console.energy_agent.load_settings',return_value=ModelSettings()):
            before=energy_agent.execute(self.f.db,rid,access);after=energy_agent.execute(self.f.db,later,access)
        old=next(f for f in before['evidence'] if f.get('report_experience_id')==case['id']);new=next(f for f in after['evidence'] if f.get('report_experience_id')==case['id'])
        self.assertEqual(old['experience_decision'],'eligible');self.assertIn(case['text'],old['text'])
        self.assertEqual(new['experience_decision'],'excluded');self.assertNotIn(case['text'],new['text'])

    def test_simulation_experience_knowledge_clock_is_separate_from_model_batch(self):
        from cecep_console.energy_report_experiences import STATE,capture,_cases
        from cecep_console.energy_store import action
        _,case,_=self.report();ctx=self.context('2025-01-02','2025-01-02T12:00:00Z')
        with opened(self.f.db,write=True) as c:
            cases=_cases(c,self.f.sid)
            cases[0]['approval']={**cases[0]['approval'],'simulation_id':'explicit-clock-round','simulated_confirmed_at':'2025-01-02T12:10:00+00:00'}
            context={**ctx,'purpose':'intraday','simulation':{'id':'explicit-clock-round'}}
            with patch('cecep_console.energy_report_experiences._cases',return_value=cases),patch('cecep_console.energy_report_experiences.business_now',return_value='2025-01-02T12:20:00+00:00'):
                before=capture(c,context)
                action(c,'software-clock',STATE,case['id'],{'state':'withdrawn','reason':'人工撤回','simulation_id':'explicit-clock-round','simulated_at':'2025-01-02T12:19:00+00:00'})
                after=capture(c,context)
        self.assertEqual(before[0]['decision'],'eligible');self.assertEqual(after[0]['decision'],'excluded')
        self.assertNotIn(case['text'],after[0]['text'])

    def test_final_answer_citation_is_distinct_from_tool_check(self):
        _,case,who=self.report();ctx=self.context('2025-01-02','2025-01-02T12:00:00Z')
        from cecep_console import energy_agent
        from tests.test_energy_agent import AgentTests
        from io import BytesIO
        self.requests=[]
        def software_provider(request,timeout):
            response=json.loads(AgentTests.provider(self,request,timeout).read());message=response['choices'][0]['message']
            if message.get('tool_calls'):
                message['tool_calls'].append({'id':'report-case-check','type':'function','function':{'name':'read_experiences','arguments':'{}'}})
            else:
                body=json.loads(request.data);facts=[f for m in body['messages'] if m['role']=='tool' for f in json.loads(m['content']).get('facts',[])]
                fact=next(f for f in facts if f.get('report_experience_id')==case['id'])
                answer=json.loads(message['content']);answer['recommendations'][0]['evidence']=[fact['id']];message['content']=json.dumps(answer,ensure_ascii=False)
            return BytesIO(json.dumps(response,ensure_ascii=False).encode())
        scope={k:ctx[k] for k in ('source_id','day','cutoff','mode','context_key')};scope.update(purpose='intraday',skill='plan_research',question='显式软件验证引用固定报告案例')
        access=Access(principal=who);rid=energy_agent.start(self.f.db,scope,who,'software-report-citation',access)
        settings=ModelSettings(enabled=True,base_url='https://example.invalid/v1',api_key='software-test-only',model='software-fixture')
        with patch('cecep_console.energy_agent.load_settings',return_value=settings),patch('cecep_console.energy_agent.provider_open',side_effect=software_provider):result=energy_agent.execute(self.f.db,rid,access)
        self.assertEqual(result['status'],'succeeded')
        refs=self.get('/api/v1/energy/report-experiences/'+case['id']+'/references',{'source_id':self.f.sid})
        self.assertEqual(refs['items'][0]['decision_name'],'已引用')

    def test_case_conditions_reject_other_purpose_and_unknown_simulation_content(self):
        _,case,_=self.report();ctx=self.context('2025-01-02','2025-01-02T12:00:00Z')
        from cecep_console.energy_report_experiences import choices
        with opened(self.f.db) as c:
            wrong=choices(c,{**ctx,'purpose':'day_ahead'})[0]
            future=choices(c,{**ctx,'purpose':'intraday','simulation':{'id':'explicit-other-round'}})[0]
        for excluded in (wrong,future):
            self.assertEqual(excluded['decision'],'excluded');self.assertNotIn(case['text'],excluded['text'])

    def test_original_plan_experiences_remain_in_library_and_can_be_withdrawn(self):
        pid=self.f.plan();root='/api/v1/energy/plans/'+pid;scope={k:self.f.body[k] for k in ('source_id','day','cutoff','mode')}
        self.post(root+'/archive',{**scope,'confirmed':True,'reason':'显式原方案兼容核对'})
        rid=self.post(root+'/review',{**scope,'observed_until':'2025-01-02T00:00:00Z'})['review_id']
        self.post('/api/v1/energy/reviews/'+rid+'/confirm',{**scope,'confirmed':True,'reason':'显式原方案经验确认','text':'仅供本合成来源研究的原方案经验','kind':'uncertain'})
        case=self.get('/api/v1/energy/report-experiences',{'source_id':self.f.sid})['items'][0]
        self.assertIn('原方案复盘',case['report_name'])
        self.post('/api/v1/energy/report-experiences/'+case['id']+'?source_id='+self.f.sid,{'action':'withdraw','reason':'显式原经验撤回兼容','confirmed':True})
        self.assertEqual(self.get('/api/v1/energy/report-experiences',{'source_id':self.f.sid})['items'][0]['state'],'withdrawn')

if __name__=='__main__':unittest.main()
