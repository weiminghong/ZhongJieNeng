"""Agent behavior and safety, using explicit software fixtures and fake providers."""
from contextlib import contextmanager
import json
import unittest
from unittest.mock import patch
from tests import test_energy_workflow as fixtures
from cecep_console.energy_store import opened,encoded,ident,now
from cecep_console.energy_agent_tools import Tools
from cecep_console.energy_skills import spec
from cecep_console import energy_agent as agent
from cecep_console.knowledge_core import Access
from cecep_console.model_settings import ModelSettings


class AgentTests(unittest.TestCase):
    def test_forecast_tool_keeps_bound_baseline_separate_from_adopted_level_and_residual(self):
        tools=Tools(self.f.db,self.body,self.access)
        facts=tools.execute('read_forecasts',{'module':'pv_update','hours':[12]},spec('plan_research'))['facts']
        point=next(p for p in tools.ctx['points'] if p['start'][11:16]=='12:00')['predictions']['pv_update']
        baseline=next(f for f in facts if '绑定的日前功率基线' in f['name'])
        self.assertEqual(baseline['value'],point['baseline'])
        self.assertTrue(any(f['value']==point['value'] and '绑定的日前' not in f['name'] for f in facts))
        self.assertTrue(any(f['value']==point['correction'] and '残差' in f['name'] for f in facts))
    def test_answer_must_select_relevant_citations_instead_of_overflowing_output(self):
        facts=[{'id':'fact-'+str(i),'kind':'prediction','name':'固定参考','value':1,'start':None} for i in range(4)]
        item={'title':'核对固定参考','text':'核对适用范围后再采用。','evidence':[f['id'] for f in facts]};report={'summary':'核对当前参考','recommendations':[item],'risks':[item],'counterview':[item]}
        with self.assertRaisesRegex(ValueError,'最多引用三个'):agent.validate_answer(report,facts,{})
        item['evidence']=item['evidence'][:3];self.assertEqual(agent.validate_answer(report,facts,{})['summary'],report['summary'])
    def test_rolling_analysis_focuses_on_unstarted_revision_not_retained_current_hour(self):
        from cecep_console.energy_agent_tools import analysis_start
        points=[{'start':'2025-01-02T'+hour+':00:00+00:00','predictions':{'pv_update':{'value':1},'price_update':{'value':1},'pv_day':{'value':0}}} for hour in ['11','12','13','14']]
        ctx={'cutoff':'2025-01-02T12:00:00+00:00','points':points,'simulation':{'id':'software-round'}}
        self.assertEqual(analysis_start(ctx,'intraday'),points[2]['start'])
    def test_clock_feedback_identifies_the_unsupported_time_and_keeps_citation_guard(self):
        fact={'id':'future-price','kind':'prediction','name':'价格参考','value':12,'unit':'美元/MWh','start':'2025-01-02T13:00:00+00:00'}
        item={'title':'核对价格参考','text':'核对12时价格。','evidence':[fact['id']]}
        report={'summary':'核对当前价格参考','recommendations':[item],'risks':[item],'counterview':[item]}
        with self.assertRaises(ValueError) as error:agent.validate_answer(report,[fact],{})
        self.assertIn('12:00',str(error.exception));self.assertIn('13:00',str(error.exception))
    def test_quantity_feedback_reports_all_offending_tokens_without_weakening_guard(self):
        fact={'id':'counted-window','kind':'coverage','name':'共同样本','value':4,'unit':'小时','start':None}
        item={'title':'核对覆盖范围','text':'共同覆盖仅四小时，历史误差95分位较高。','evidence':[fact['id']]}
        report={'summary':'核对当前量价参考','recommendations':[item],'risks':[item],'counterview':[item]}
        with self.assertRaises(ValueError) as failure:agent.validate_answer(report,[fact],{})
        self.assertIn('四小时',str(failure.exception));self.assertIn('95',str(failure.exception))
        item['text']='共同覆盖范围有限，历史误差较大。'
        self.assertEqual(agent.validate_answer(report,[fact],{})['summary'],report['summary'])
    def test_revoked_source_scope_cannot_reuse_completed_task_or_read_report(self):
        rid=agent.start(self.f.db,self.body,self.actor,'scoped-task-result',self.access)
        self.execute(rid)
        restricted=Access(principal=self.actor,scopes=('another-source',))
        with self.assertRaises(PermissionError):agent.start(self.f.db,self.body,self.actor,'scoped-task-result',restricted)
        with self.assertRaises(PermissionError):agent.execute(self.f.db,rid,restricted)
        with self.assertRaises(PermissionError):agent.get_result(self.f.db,rid,self.actor,restricted,report=True)
    def test_nonzero_manual_delta_cannot_be_described_as_unchanged(self):
        facts=[{'id':'manual-difference','name':'人工功率相对原模型差量','kind':'manual_delta','value':1,'unit':'MW','start':None,'text':'显式软件差量'}]
        item={'title':'核对采用值','text':'人工采用值需要独立复核。','evidence':['manual-difference']}
        report={'summary':'当前人工采用值与原模型参考一致。','recommendations':[item],'risks':[item],'counterview':[item]}
        with self.assertRaisesRegex(ValueError,'非零人工差量'):agent.validate_answer(report,facts,{})
        report['summary']='当前人工采用值存在修改，需按新值复核。'
        self.assertEqual(agent.validate_answer(report,facts,{})['summary'],report['summary'])

    def test_warning_against_false_equality_is_not_an_equality_claim(self):
        facts=[{'id':'manual-difference','name':'人工功率差量','kind':'manual_delta','value':1,'unit':'MW','start':None,'text':'显式软件差量'}]
        item={'title':'区分人工和模型','text':'当前人工采用值存在非零差量。','evidence':['manual-difference']}
        report={'summary':'当前人工采用值存在修改。','recommendations':[item],'risks':[dict(item)],'counterview':[dict(item)]}
        for warning in ('不得表述为采用值与原模型一致。','不能说人工采用值与原模型相同。','并非当前采用功率与模型参考完全一致。'):
            with self.subTest(warning=warning):
                report['recommendations'][0]['text']=warning
                self.assertEqual(agent.validate_answer(report,facts,{})['recommendations'][0]['text'],warning)
        for claim in ('不得忽略差量；当前采用值与原模型一致。','不是原始数据缺失，当前采用功率与模型参考完全一致。'):
            with self.subTest(claim=claim):
                report['recommendations'][0]['text']=claim
                with self.assertRaisesRegex(ValueError,'非零人工差量'):agent.validate_answer(report,facts,{})

    def setUp(self):
        self.f=fixtures.EnergyFlow();self.f.setUp();self.actor='test:agent-owner';self.access=Access(principal=self.actor)
        self.body={k:self.f.body[k] for k in ('source_id','day','cutoff','mode','context_key','purpose')};self.body.update(skill='plan_research',question='核对量价关系并给出有依据的建议')
    def tearDown(self):self.f.tearDown()

    def provider(self,request,timeout):
        body=json.loads(request.data);self.requests.append(body)
        if not any(x['role']=='tool' for x in body['messages']):
            wanted=[('inspect_context',{}),('read_forecasts',{'module':'pv_update'}),('read_forecasts',{'module':'price_update'}),('quantity_price_facts',{}),('search_documents',{'question':'光伏量价方案'}),('check_rules',{}),('assess_risk',{})]
            message={'role':'assistant','content':None,'tool_calls':[{'id':'call-'+str(i),'type':'function','function':{'name':n,'arguments':encoded(a)}} for i,(n,a) in enumerate(wanted)]}
        else:
            facts=[f for m in body['messages'] if m['role']=='tool' for f in json.loads(m['content']).get('facts',[])];oid=next(f['id'] for f in facts if f['kind']=='relationship')
            item={'title':'优先核对量价同点关系','text':'先核对已有量价关系，再由人工比较基线和修订。','evidence':[oid]}
            message={'role':'assistant','content':encoded({'summary':'当前量价关系值得优先核对。','recommendations':[item,item],'risks':[{'title':'金额依据仍缺项','text':'保留量价研究，正式金额需另核依据。','evidence':[facts[0]['id']]}],'counterview':[{'title':'关系不代表因果','text':'时间关系不能直接证明交易收益。','evidence':[oid]}]})}
        class Response:
            def __enter__(self):return self
            def __exit__(self,*args):pass
            def read(self,*args):return encoded({'choices':[{'message':message,'finish_reason':'tool_calls' if message.get('tool_calls') else 'stop'}]}).encode()
        return Response()

    def execute(self,rid):
        self.requests=[]
        settings=ModelSettings(enabled=True,base_url='https://example.invalid/v1',api_key='software-test-only',model='qwen-test')
        with patch('cecep_console.energy_agent.load_settings',return_value=settings),patch('cecep_console.energy_agent.provider_open',side_effect=self.provider):return agent.execute(self.f.db,rid,self.access)

    def test_real_dispatch_trace_and_pinned_skill(self):
        rid=agent.start(self.f.db,self.body,self.actor,'test-agent-run',self.access);r=self.execute(rid)
        self.assertEqual(r['status'],'succeeded');self.assertEqual(r['agent']['native_tool_calls'],7);self.assertEqual(len(self.requests),2)
        view=agent.get_result(self.f.db,rid,self.actor,self.access);self.assertEqual(len(view['steps']),7);self.assertTrue(view['can_save_draft'])
        self.assertTrue(any(s['name']=='计算数值风险依据' for s in view['steps']))
        self.assertTrue(all(s['selection']=='大模型选用' for s in view['steps']))
        self.assertEqual(agent.start(self.f.db,self.body,self.actor,'test-agent-run',self.access),rid)
        with patch('cecep_console.energy_agent.provider_open',side_effect=AssertionError('completed run must not call model again')):self.assertEqual(agent.execute(self.f.db,rid,self.access),r)
        with opened(self.f.db) as c:
            self.assertEqual(c.execute("select count(*) from energy_run where origin='inference'").fetchone()[0],0);self.assertEqual(c.execute('select count(*) from energy_archive').fetchone()[0],0)

    def test_optional_calls_do_not_consume_required_check_budget(self):
        rid=agent.start(self.f.db,self.body,self.actor,'test-reserved-budget',self.access)
        original_provider=self.provider
        def provider(request,timeout):
            body=json.loads(request.data)
            if any(m['role']=='tool' for m in body['messages']):return original_provider(request,timeout)
            optional=[('inspect_context',{})]+[('model_readiness',{}) for _ in range(9)]
            required=[('read_forecasts',{'module':'pv_update'}),('read_forecasts',{'module':'price_update'}),
                ('quantity_price_facts',{}),('search_documents',{'question':'量价研究'}),('assess_risk',{})]
            calls=[{'id':'budget-'+str(i),'type':'function','function':{'name':n,'arguments':encoded(a)}} for i,(n,a) in enumerate(optional+required)]
            class Response:
                def __enter__(self):return self
                def __exit__(self,*args):pass
                def read(self,*args):return encoded({'choices':[{'message':{'role':'assistant','content':None,'tool_calls':calls},'finish_reason':'tool_calls'}]}).encode()
            self.requests.append(body);return Response()
        self.requests=[]
        with patch('cecep_console.energy_agent.load_settings',return_value=ModelSettings(enabled=True,base_url='https://example.invalid/v1',api_key='software-test-only',model='qwen-test')),patch('cecep_console.energy_agent.provider_open',side_effect=provider):
            result=agent.execute(self.f.db,rid,self.access)
        self.assertEqual(result['status'],'succeeded')
        self.assertLessEqual(result['agent']['native_tool_calls'],12)
        view=agent.get_result(self.f.db,rid,self.actor,self.access)
        self.assertTrue(any(s['name']=='计算数值风险依据' for s in view['steps']))

    def test_tool_scope_time_and_write_denial(self):
        body=self.f.scope('2025-01-01');body={k:body[k] for k in ('source_id','day','cutoff','mode','context_key','purpose')};body.update(self.body,cutoff=body['cutoff'])
        with opened(self.f.db) as c:
            from cecep_console.energy_views import context
            ctx=context(c,self.f.sid,'2025-01-01','2025-01-01T12:00:00Z','reconstruction')
        body.update(cutoff=ctx['cutoff'],context_key=ctx['context_key']);tools=Tools(self.f.db,body,self.access)
        hidden=tools.execute('read_series',{'field':'dam_lmp','hours':[20]},spec('plan_research'))
        self.assertIsNone(hidden['facts'][0]['value']);self.assertEqual(hidden['facts'][0]['kind'],'gap')
        for name in ('plan.archive','rule.execute','web.fetch','rsi.train'):
            with self.assertRaises(PermissionError):tools.execute(name,{},spec('plan_research'))
        with self.assertRaises(ValueError):tools.execute('read_forecasts',{'module':'pv_day','source_id':'other'},spec('plan_research'))

    def test_new_global_prediction_does_not_replace_task_snapshot(self):
        rid=agent.start(self.f.db,self.body,self.actor,'snapshot-agent',self.access)
        with opened(self.f.db,write=True) as c:
            row=dict(c.execute("SELECT * FROM energy_run WHERE module='pv_day' AND day='2025-01-01' LIMIT 1").fetchone());row.update(id=ident('run'),created_at=now(),request_key='new-global-baseline')
            c.execute('INSERT INTO energy_run VALUES('+','.join('?' for _ in row)+')',list(row.values()));c.execute('INSERT INTO energy_prediction VALUES(?,?,?,?,?,?,?,?,?)',(row['id'],'2025-01-01T00:00:00+00:00','2025-01-01T01:00:00+00:00',999,None,None,999,None,None))
        r=self.execute(rid);self.assertEqual(r['status'],'succeeded');self.assertFalse(any(f.get('value')==999 for f in r['evidence']))
        self.assertEqual(agent.start(self.f.db,self.body,self.actor,'snapshot-agent',self.access),rid)

    def test_actor_and_draft_save_link(self):
        rid=agent.start(self.f.db,self.body,self.actor,'save-agent',self.access);r=self.execute(rid)
        with self.assertRaises(PermissionError):agent.get_result(self.f.db,rid,'other-user',Access(principal='other-user'))
        from cecep_console.energy_workflow import create_plan,plan_detail
        plan=create_plan(self.f.db,{**self.f.body,'agent_run_id':rid},self.actor,'from-agent',access=self.access)
        with opened(self.f.db) as c:p=plan_detail(c,plan['plan_id'])
        self.assertEqual(p['analysis']['agent']['run_id'],rid);self.assertEqual(p['analysis']['agent']['native_tool_calls'],7)
        references={f['id'] for f in p['evidence']};self.assertTrue(all(x in references for section in ('recommendations','risks','counterview') for item in p['analysis'][section] for x in item['evidence']))

    def test_llm_disabled_fallback_is_explicit(self):
        rid=agent.start(self.f.db,self.body,self.actor,'tools-only-agent',self.access)
        with patch('cecep_console.energy_agent.load_settings',return_value=ModelSettings()):r=agent.execute(self.f.db,rid,self.access)
        self.assertEqual(r['status'],'tools_only');self.assertEqual(r['agent']['native_tool_calls'],0);self.assertEqual(r['analysis']['mode'],'deterministic_tools_only')

    def test_cancellation_only_stops_own_agent_job(self):
        q=agent.enqueue(self.f.db,self.body,self.actor,'cancel-agent',self.access)
        with self.assertRaises(PermissionError):agent.cancel(self.f.db,q['agent_run_id'],'other-user','forbidden-cancel')
        agent.cancel(self.f.db,q['agent_run_id'],self.actor,'cancel-mine')
        with opened(self.f.db) as c:
            self.assertEqual(c.execute('SELECT state FROM energy_job WHERE id=?',(q['job_id'],)).fetchone()[0],'failed')
            self.assertEqual(c.execute("SELECT count(*) FROM energy_run WHERE origin='inference'").fetchone()[0],0)

    def test_clock_time_requires_matching_cited_point(self):
        item={'title':'核对峰值时段','text':'优先核对20时量价同点关系。','evidence':['point']}
        report={'summary':'当前重点在20:00。','recommendations':[item],'risks':[dict(item)],'counterview':[dict(item)]}
        facts=[{'id':'point','start':'2025-01-01T20:00:00+00:00','value':100,'unit':'MW'}]
        self.assertEqual(agent.validate_answer(report,facts,{})['summary'],report['summary'])
        with self.assertRaises(ValueError):agent.validate_answer(report,[{**facts[0],'start':'2025-01-01T19:00:00+00:00'}],{})
        with self.assertRaises(ValueError):agent.validate_answer({**report,'summary':'费用为10元。'},facts,{})
        self.assertEqual(agent.validate_answer({**report,'summary':'将量价放在同一小时核对。'},facts,{})['summary'],'将量价放在同一小时核对。')
        with self.assertRaises(ValueError):agent.validate_answer({**report,'summary':'未来一小时将上升。'},facts,{})


if __name__=='__main__':unittest.main()
