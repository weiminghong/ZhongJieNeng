"""Isolated API and numerical contracts, never production trading evidence."""
from copy import deepcopy
import json
import unittest
from unittest.mock import patch

from tests import test_energy_plan_business as business_base
from tests import test_energy_review_workbench as report_base
from cecep_console.energy_store import opened
from cecep_console.energy_business_calculation import ledger,PROGRAM


class LedgerTests(unittest.TestCase):
    def test_only_separate_qualified_research_predeclaration_can_enter_day_ahead_stage(self):
        from cecep_console.energy_time_policy import stage_modules
        ctx={'mode':'reconstruction','coverage':[{'key':'price_update','stage':'pre_declaration','input_qualified':True,'pre_declaration_qualified':True,'run_id':'actual-bound-run'}]}
        self.assertIn('price_update',stage_modules('day_ahead',ctx))
        self.assertNotIn('price_update',stage_modules('day_ahead',{**ctx,'mode':'strict'}))
        other=deepcopy(ctx);other['coverage'][0]['stage']='intraday'
        self.assertNotIn('price_update',stage_modules('day_ahead',other))

    def test_explicit_negative_execution_is_not_an_affirmative_claim(self):
        from cecep_console.energy_guidance import validate_report
        item={'title':'当前待核对','text':'不能视为已申报或结算','evidence':['fact']}
        report={'summary':'本版待人工核对','recommendations':[item],'risks':[item],'counterview':[item]}
        self.assertEqual(validate_report(report,{'fact'})['summary'],'本版待人工核对')
        for text in ('不能推定已申报或收益成立','不能据此证明已经成交','不得直接声称已取得收益'):
            negative=deepcopy(report);negative['recommendations'][0]['text']=text
            validate_report(negative,{'fact'})
        for text in ('已申报','已经成交','不能视为已申报，但本次已成交','不得声称已成交；保证收益','不能视为已申报，收益增加5%'):
            bad=deepcopy(report);bad['recommendations'][0]['text']=text
            with self.assertRaises(ValueError):validate_report(bad,{'fact'})

    def test_short_citations_restore_only_actually_executed_fact_ids(self):
        from cecep_console.energy_agent_references import References
        refs=References();original={'facts':[{'id':'saved-long-fact-one','name':'研究毛额'}]}
        wire=refs.wire(original);self.assertEqual(wire['facts'][0]['id'],'E0001')
        self.assertEqual(original['facts'][0]['id'],'saved-long-fact-one')
        answer={'recommendations':[{'evidence':['E0001','E9999']}], 'risks':[], 'counterview':[]}
        restored=refs.restore(answer);self.assertEqual(restored['recommendations'][0]['evidence'],['saved-long-fact-one','E9999'])
        self.assertEqual(answer['recommendations'][0]['evidence'][0],'E0001')

    def test_components_zero_negative_price_and_no_default_fees(self):
        r=ledger(0,2,-4,0,contract_q=1,contract_price=-6,contract_applies=True)
        self.assertEqual((r['day_ahead'],r['real_time_difference'],r['contract_difference'],r['gross']),(0,0,-2,-2))
        self.assertIsNone(r['net_reference'])
        self.assertEqual(ledger(0,2,-4,0,fee_per_mwh=0,fixed_fee=0)['net_reference'],0)
        self.assertIsNone(ledger(None,2,1,1)['gross'])
        self.assertIsNone(ledger(1,2,1,1,contract_applies=True)['gross'])

    def test_intraday_only_revised_hours_and_retained_hours_are_separate(self):
        from cecep_console.energy_simulation_effects import adoption_window
        points=[{'start':'2025-01-01T10:00:00+00:00','pv':0,'price':0,'updated_pv':0},
                {'start':'2025-01-01T11:00:00+00:00','pv':1,'price':1,'updated_pv':None}]
        w=adoption_window(points,'intraday','2025-01-01T09:00:00+00:00')
        self.assertEqual(w['starts'],[points[0]['start']]);self.assertEqual(w['retained_starts'],[points[1]['start']])
        self.assertFalse(adoption_window(points,'intraday','2025-01-01T10:30:00+00:00')['allowed'])


class BusinessFrameworkTests(unittest.TestCase):
    setUp=report_base.ReviewWorkbenchTests.setUp
    tearDown=report_base.ReviewWorkbenchTests.tearDown
    get=report_base.ReviewWorkbenchTests.get
    post=report_base.ReviewWorkbenchTests.post
    context=report_base.ReviewWorkbenchTests.context
    seed=business_base.PlanBusinessTests.seed

    def test_selected_plan_fill_retries_without_retyping_and_old_values_stay_fixed(self):
        pid=self.f.plan();p=self.get('/api/v1/energy/plans/'+pid)
        b={'expected_revision':0,'object_name':'合成闭环对象','quote_currency':'USD','average_power_assumption':True,
           'rows':[],'fill_from_plan':'adopted_power_and_price','reason':'从固定方案生成软件业务草案'}
        first=self.post('/api/v1/energy/plans/'+pid+'/business',b,key='framework-fill-retry')
        self.assertEqual(first,self.post('/api/v1/energy/plans/'+pid+'/business',b,key='framework-fill-retry'))
        state=self.get('/api/v1/energy/plans/'+pid+'/business');d=state['draft']
        self.assertEqual(d['body']['rows'][12]['quantity'],p['points'][12]['pv'])
        self.assertEqual(d['body']['rows'][12]['price'],p['points'][12]['price'])
        payload={'business_draft_id':d['id'],'phase':'expected','program':PROGRAM,'reason':'隔离业务估算，不是正式结算'}
        r=self.post('/api/v1/energy/plans/'+pid+'/business/calculations',payload,key='framework-calc-retry')
        self.assertEqual(r,self.post('/api/v1/energy/plans/'+pid+'/business/calculations',payload,key='framework-calc-retry'))
        self.assertEqual(r['totals']['covered'],0);self.assertTrue(all(row['inputs']['quantity'] is None for row in r['rows']))
        self.assertIsNone(r['totals']['net_reference']);self.assertIsNone(r['formal_net'])
        self.assertEqual(self.get('/api/v1/energy/plans/'+pid)['points'],p['points'])
        changed={**b,'expected_revision':1,'fill_from_plan':None,'rows':[{**d['body']['rows'][12],'quantity':0}],'reason':'明确更改隔离申报电量'}
        self.post('/api/v1/energy/plans/'+pid+'/business',changed)
        latest=self.get('/api/v1/energy/plans/'+pid+'/business');self.assertIsNone(latest['calculation'])
        self.assertEqual(latest['calculation_versions'][0]['id'],r['id'])

    def test_fees_currency_and_assumption_require_explicit_choices(self):
        pid,p,_,_=self.seed();d=self.get('/api/v1/energy/plans/'+pid+'/business')['draft']
        base={'business_draft_id':d['id'],'phase':'expected','program':PROGRAM,'reason':'隔离研究核算逐项校验'}
        for extra in ({'fee_per_mwh':0},{'fee_per_mwh':True,'fixed_fee':0},{'fee_per_mwh':-1,'fixed_fee':0},{'program':'unknown'}):
            self.post('/api/v1/energy/plans/'+pid+'/business/calculations',{**base,**extra},expected=409)
        r=self.post('/api/v1/energy/plans/'+pid+'/business/calculations',{**base,'fee_per_mwh':0,'fixed_fee':0})
        self.assertFalse(r['totals']['complete']);self.assertEqual(r['totals']['cost'],0)
        self.assertEqual(len(r['rows']),1);self.assertEqual(r['rows'][0]['outputs']['cost'],0)

    def test_observed_research_is_closed_interval_only_and_does_not_forge_execution(self):
        pid,p,_,_=self.seed();d=self.get('/api/v1/energy/plans/'+pid+'/business')['draft']
        r=self.post('/api/v1/energy/plans/'+pid+'/business/calculations',{'business_draft_id':d['id'],'phase':'observed',
            'observed_until':p['points'][12]['start'],'program':PROGRAM,'reason':'只核对已结束时段的软件样本'})
        self.assertTrue(all(x['end']<=r['observed_until'] for x in r['rows']))
        self.assertEqual(self.get('/api/v1/energy/plans/'+pid+'/business')['executions'],[])
        self.assertIsNone(r['formal_net'])

    def test_calculation_is_real_tool_input_and_fee_change_invalidates_queued_analysis(self):
        from cecep_console.energy_agent_tools import Tools
        from cecep_console.knowledge_core import Access
        from cecep_console.energy_runtime import run_one
        pid,p,_,_=self.seed();d=self.get('/api/v1/energy/plans/'+pid+'/business')['draft']
        body={'business_draft_id':d['id'],'phase':'expected','program':PROGRAM,'fee_per_mwh':0,'fixed_fee':0,'reason':'明确隔离软件费用假设'}
        first=self.post('/api/v1/energy/plans/'+pid+'/business/calculations',body)
        ctx=self.context(p['day'],p['cutoff_at'])
        scope={k:ctx[k] for k in ('source_id','day','cutoff','mode','context_key')}
        scope.update(plan_id=pid,bundle_id=p['bundle_id'],purpose=p['purpose'])
        facts=Tools(self.f.db,scope,Access()).read_plan()
        self.assertTrue(any(x.get('calculation_id')==first['id'] for x in facts))
        queued=self.post('/api/v1/energy/plans/'+pid+'/reassess',{'source_id':p['source_id'],'day':p['day'],'cutoff':p['cutoff_at'],
            'mode':p['mode'],'selected_start':p['points'][12]['start'],'reason':'固定原费用条件的隔离研判'})
        self.post('/api/v1/energy/plans/'+pid+'/business/calculations',{**body,'fee_per_mwh':1,'reason':'排队后明确改变隔离费用假设'})
        with opened(self.f.db) as c:actor=c.execute('SELECT actor FROM energy_job WHERE id=?',(queued['job_id'],)).fetchone()[0]
        with patch('cecep_console.energy_runtime.task_access',return_value=Access(principal=actor)):run_one(self.f.db,job_id=queued['job_id'])
        task=self.get('/api/v1/energy/tasks/'+queued['job_id'])
        self.assertEqual(task['state'],'failed');self.assertIn('核算假设',task['message'])
        self.assertEqual(self.get('/api/v1/energy/plans/'+pid)['points'],p['points'])

    def test_cross_round_experience_requires_ended_source_samples_and_preserves_withdrawal(self):
        from cecep_console import energy_report_experiences as cases
        with opened(self.f.db) as c:
            from cecep_console.energy_store import source
            h=source(c,self.f.sid)['content_hash']
            approval={'mode':'reconstruction','purpose':'intraday','simulation_id':'old-round','known_at':'2026-01-01T00:00:00+00:00',
                'observed_until':'2025-01-02T00:00:00+00:00','simulated_confirmed_at':'2025-01-02T00:00:00+00:00',
                'source_hash':h,'reuse_protocol':'source_chronology_v2','text':'合成前轮经验','conditions':'核对相同来源','conclusion':'uncertain'}
            ctx={'source_id':self.f.sid,'mode':'reconstruction','purpose':'intraday','simulation':{'id':'next-round'},
                 'cutoff':'2025-01-02T12:00:00+00:00','_experience_event_max':0,'_experience_captured_at':'2026-01-02T00:00:00+00:00'}
            with patch.object(cases,'_cases',return_value=[{'id':'software-case','approval':approval}]),patch.object(cases,'_state',return_value={'state':'active'}),patch('cecep_console.energy_simulation.get_session',return_value={'source_id':self.f.sid}):
                self.assertEqual(cases.choices(c,ctx)[0]['decision'],'eligible')
                self.assertEqual(cases.choices(c,{**ctx,'cutoff':'2025-01-01T09:00:00+00:00'})[0]['decision'],'excluded')
                self.assertEqual(cases.choices(c,{**ctx,'mode':'strict'})[0]['decision'],'excluded')
            with patch.object(cases,'_cases',return_value=[{'id':'software-case','approval':approval}]),patch.object(cases,'_state',return_value={'state':'withdrawn'}):
                self.assertNotIn('合成前轮经验',cases.choices(c,ctx)[0]['text'])


class MatchedImprovementTests(unittest.TestCase):
    def test_same_actual_same_cutoff_and_real_version_are_required(self):
        from cecep_console.energy_improvement_validation import evaluate
        from unittest.mock import Mock
        point={'start':'2025-01-01T12:00:00+00:00','end':'2025-01-01T13:00:00+00:00','updated_pv':3.,'pv_actual':1.,'prediction_refs':{'pv_update':'one'}}
        run={'id':'one','model_id':'model','module':'pv_update','cutoff_at':'2025-01-01T11:00:00+00:00'}
        a={'id':'report-one','source_id':'synthetic','period_start':'2025-01-01','period_end':'2025-01-02','mode':'reconstruction',
           'observed_until':'2025-01-02T00:00:00+00:00','content_hash':'one','body':{'forecast_snapshot':{'runs':[run],'points':[point]}}}
        b=deepcopy(a);b['id']='report-two';b['content_hash']='two';b['body']['forecast_snapshot']['points'][0]['updated_pv']=2.
        c=Mock();c.execute.return_value.fetchone.return_value=None
        with patch('cecep_console.energy_period_report.report_evidence',return_value={'status':'verified'}):
            r=evaluate(c,a,b,'updated_pv');self.assertEqual(r['count'],1);self.assertEqual(r['result'],'improved')
            b['body']['forecast_snapshot']['points'][0]['pv_actual']=10
            with self.assertRaises(ValueError):evaluate(c,a,b,'updated_pv')
            b['body']['forecast_snapshot']['points'][0]['pv_actual']=1
            b['body']['forecast_snapshot']['runs'][0]['cutoff_at']='2025-01-01T12:00:00+00:00'
            with self.assertRaises(ValueError):evaluate(c,a,b,'updated_pv')
