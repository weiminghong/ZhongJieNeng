"""Authenticated, isolated regressions for the operating-day design."""
from copy import deepcopy
import unittest
from unittest.mock import patch
from tests import test_energy_plan_business as base
from tests import test_energy_review_workbench as auth

class ArchitectureTests(unittest.TestCase):
    setUp=auth.ReviewWorkbenchTests.setUp
    tearDown=auth.ReviewWorkbenchTests.tearDown
    get=auth.ReviewWorkbenchTests.get
    post=auth.ReviewWorkbenchTests.post
    seed=base.PlanBusinessTests.seed

    def test_market_calendar_handles_dst_and_freezes_mapping(self):
        from cecep_console.energy_operating_day import intervals
        self.assertEqual(len(intervals('2025-03-09','America/Los_Angeles',15)),92)
        self.assertEqual(len(intervals('2025-11-02','America/Los_Angeles',60)),25)
        pid,p,c,b=self.seed();root='/api/v1/energy/plans/'+pid+'/business';d=self.get(root)['draft']
        values={'market':'隔离研究市场','legal_entity':'隔离主体','trading_unit':'隔离交易单元','site':'隔离场站','dispatch_unit':'隔离调度单元','metering_point':'隔离计量点','market_node':'隔离节点','mapping_basis':'隔离原件声明'}
        self.post(root+'/day',{'business_draft_id':d['id'],'values':values,'valid_from':'2025-01-01T00:00:00Z','valid_until':'2025-01-02T00:00:00Z','timezone':'UTC','interval_minutes':60,'reason':'隔离运行日对象映射'})
        view=self.get(root+'/day');self.assertEqual(view['scope']['unit'],'隔离交易单元');self.assertEqual(view['calendar_intervals'],24)
        self.assertIsNone(self.get(root,{'draft_id':d['id']})['draft']['body'].get('object_mapping'))

    def test_adoption_preview_does_not_silently_drop_elapsed_hour(self):
        from cecep_console.energy_adoption_scope import preview,require
        p={'id':'fixture','purpose':'intraday','cutoff_at':'2025-01-01T09:00:00+00:00','coverage_start':'2025-01-01T10:00:00+00:00','simulation':{'current_business_time':'2025-01-01T09:00:00+00:00'},'points':[{'start':'2025-01-01T10:00:00+00:00','end':'2025-01-01T11:00:00+00:00','pv':1,'price':0,'updated_pv':1},{'start':'2025-01-01T11:00:00+00:00','end':'2025-01-01T12:00:00+00:00','pv':1,'price':0,'updated_pv':1}]}
        d={'content_hash':'fixture','body':{'rows':[{'start':x['start'],'quantity':1} for x in p['points']]}}
        original=preview(p,d);p['simulation']['current_business_time']='2025-01-01T10:15:00+00:00'
        with self.assertRaisesRegex(ValueError,'可采用时段或数量已变化'):require(p,d,{'adoption_scope_hash':original['scope_hash']})
        new=preview(p,d);self.assertEqual((new['count'],new['quantity']),(1,1))

    def test_reassessed_fork_keeps_original_adoption_replacement_identity(self):
        from cecep_console.energy_store import opened,action,ident
        from cecep_console.energy_plan_business import inherit,_plan,current
        from cecep_console.energy_contract_ledger import check
        pid,p,contract,b=self.seed();b['rows'][0]['contract_quantity']=1
        self.post('/api/v1/energy/plans/'+pid+'/business',{**b,'expected_revision':1})
        d=self.get('/api/v1/energy/plans/'+pid+'/business')['draft']
        self.post('/api/v1/energy/plans/'+pid+'/archive',{'source_id':p['source_id'],'day':p['day'],'cutoff':p['cutoff_at'],'mode':p['mode'],'confirmed':True,'reason':'隔离原采用','business_draft_id':d['id'],'business_confirmed':True})
        fork=self.f.plan(key='isolated-new-family')
        with opened(self.f.db,write=True) as conn:action(conn,'test:fixture','simulation_plan_forked_from_archive',fork,{'archived_plan_id':pid,'decision_time':p['points'][0]['start'],'future_starts':[b['rows'][0]['start']]})
        self.post('/api/v1/energy/plans/'+fork+'/business',b)
        with opened(self.f.db,write=True) as conn:
            old=dict(conn.execute('SELECT * FROM energy_plan WHERE id=?',(fork,)).fetchone());new=ident('plan');old.update(id=new,parent_id=fork,version=old['version']+1)
            conn.execute('INSERT INTO energy_plan VALUES('+','.join('?' for _ in old)+')',tuple(old.values()))
            inherit(conn,fork,new,'test:fixture')
            check(conn,_plan(conn,new),current(conn,new)['draft'])

    def test_partial_fills_and_duplicate_external_document(self):
        from cecep_console.energy_execution_lines import aggregate
        records=[{'kind':'clearing','values':{'quantity':5,'price':2,'currency':'USD','stage':'day_ahead'},'external':{'number':'one'}},{'kind':'clearing','values':{'quantity':4,'price':3,'currency':'USD','stage':'day_ahead'},'external':{'number':'two'}}]
        self.assertEqual(aggregate(records,'clearing','quantity','day_ahead'),9);self.assertAlmostEqual(aggregate(records,'clearing','price','day_ahead'),22/9)
        records[1]['external']=records[0]['external'];self.assertIsNone(aggregate(records,'clearing','quantity','day_ahead'))
        body={'source_id':self.f.sid,'object_name':'隔离外部凭据对象','kind':'submission','start':'2025-01-01T12:00:00Z','end':'2025-01-01T13:00:00Z','origin':'research','basis':'隔离原件','values':{'quantity':12},'external':{'institution':'隔离机构','document_number':'fixture-order','line_number':'1','revision':'1'}}
        self.post('/api/v1/energy/business-records',body)
        self.post('/api/v1/energy/business-records',body,expected=409)

    def test_monthly_document_allocates_without_implicit_uniform_split(self):
        pid,p,contract,b=self.seed();root='/api/v1/energy/plans/'+pid;d=self.get(root+'/business')['draft']
        self.post(root+'/archive',{'source_id':p['source_id'],'day':p['day'],'cutoff':p['cutoff_at'],'mode':p['mode'],'confirmed':True,'reason':'隔离分配测试采用','business_draft_id':d['id'],'business_confirmed':True})
        record=self.post('/api/v1/energy/business-records',{'source_id':self.f.sid,'object_name':'合成研究对象','kind':'settlement','start':p['day']+'T00:00:00Z','end':'2025-02-01T00:00:00Z','origin':'research','basis':'隔离月度账单','values':{'amount':100,'currency':'USD','amount_basis':'net'}})
        point=p['points'][12]
        payload={'record_id':record['id'],'rows':[{'start':point['start'],'end':point['end'],'quantity':None,'amount':40}],'reason':'原件明确分配四十美元'}
        self.post(root+'/business/execution-lines',payload)
        self.post(root+'/business/execution-lines',{**payload,'rows':[{**payload['rows'][0],'amount':101}]},expected=409)
        from cecep_console.energy_plan_business import capture,verify_capture
        from cecep_console.energy_store import opened
        with opened(self.f.db) as conn:
            items=capture(conn,{'source_id':self.f.sid,'mode':p['mode'],'period_start':p['day']+'T00:00:00+00:00','period_end':'2025-01-02T00:00:00+00:00','observed_until':p['coverage_end']})
            verify_capture(conn,items)
            selected=next(x for x in items if x['plan_id']==pid)
            self.assertEqual(next(r for r in selected['comparisons'] if r['start']==point['start'])['original_bill_amount'],40)

    def test_joint_coverage_and_neutral_band_do_not_relabel_marginal_coverage(self):
        from cecep_console.energy_evaluation_policy import score
        row=lambda value:{'start':'fixture','actual':value,'absolute_error':0,'interval':{'available':True,'q10':0,'q90':10}}
        groups=[{'module':'pv_day','dimension':'all','rows':[row(1)]},{'module':'price_day','dimension':'all','rows':[row(11)]}]
        policy={'power_denominator':'actual_energy','minimum_samples':1,'neutral_band':1}
        result=score({'points':[{'predeclaration_spread':0,'spread_actual':0},{'predeclaration_spread':2,'spread_actual':2}]},policy,groups)
        self.assertEqual(result['joint'][0]['covered'],0);self.assertEqual(result['direction'][0]['neutral'],1);self.assertEqual(result['direction'][0]['accuracy'],1)

    def test_strategy_generation_freezes_decisions_before_matching_actuals(self):
        import json
        from cecep_console.energy_strategy import save,evaluate
        from cecep_console.energy_store import opened,action,source,digest
        pid,p,c,b=self.seed();d=self.get('/api/v1/energy/plans/'+pid+'/business')['draft']
        p=deepcopy(p);p['purpose']='day_ahead';p['cutoff_at']='2024-12-31T12:00:00+00:00'
        point=p['points'][12];point.update(model_pv=10,baseline_price=20,pre_declaration_price_reference=10)
        p['points']=[point];d=deepcopy(d);d['body']['rows']=[{**b['rows'][0],'entitled_quantity':20,'contract_quantity':0}]
        with patch('cecep_console.energy_plan_business._plan',return_value=p),patch('cecep_console.energy_plan_business.current',return_value={'draft':d,'editable':True}):
            frozen=save(self.f.db,pid,{'baseline_plan_id':pid,'business_draft_id':d['id'],'base_ratio':.5,'adjustment_ratio':.1,'quantity_cap':20,'fee_items':[{'name':'隔离费用','basis':'per_mwh','rate':0,'allocation':'by_energy','currency':'USD','evidence':'隔离明确零费'}],'fill_assumption':'all_accepted','basis':'固定生成策略，不读取未来实绩'},'test:isolated','fixture-strategy')
        self.assertEqual((frozen['rows'][0]['baseline'],frozen['rows'][0]['coupled']),(5,6))
        with patch('cecep_console.energy_plan_business._plan',return_value=p),patch('cecep_console.energy_business_calculation._observations',return_value={'power':0,'day_price':-2,'rt_price':0}),patch('cecep_console.energy_business_terms.contract_difference',return_value={'amount':0}):
            r=evaluate(self.f.db,pid,{'strategy_id':frozen['id'],'observed_until':p['coverage_end'],'reason':'核对负价与零实际'},'test:isolated','fixture-strategy-eval')
        self.assertEqual(r['totals']['baseline'],-10);self.assertEqual(r['differences']['price_strategy'],-2);self.assertIsNone(r['per_mwh']['baseline'])
        self.assertFalse(r['causal_claim']);self.assertEqual(frozen['rows'][0]['coupled'],6)
    def test_components_coexist_and_resave_keeps_each_constraint(self):
        from cecep_console.energy_business_profiles import COMMON
        pid,p,c,b=self.seed();root='/api/v1/energy/plans/'+pid+'/business'
        common={k:'隔离'+name for k,name,_ in COMMON}
        def save(kind,values):
            d=self.get(root)['draft']
            return self.post(root+'/profile',{'kind':kind,'values':{**common,**values},'business_draft_id':d['id'],'reason':'隔离组合分项保存'})
        original=self.get(root)['draft']
        save('generation',{'available_capacity':200,'dispatch_limit':150,'constraint_basis':'隔离设备上限假设'})
        save('quotation',{'quantity_basis':'明确独立报量依据','quote_floor':-10,'quote_cap':100,'deadline':'2025-01-02T00:00:00Z','alternative':'未受理时保留原版'})
        state=self.get(root+'/profile');self.assertEqual({x['kind'] for x in state['components']},{'generation','quotation'})
        d=self.get(root)['draft']
        self.post(root,{**b,'expected_revision':d['revision'],'rows':[{**b['rows'][0],'price':-1}]})
        after=self.get(root)['draft'];self.assertEqual(set(after['body']['components']),{'generation','quotation'})
        self.assertEqual(self.get(root+'/profile')['business_draft_id'],after['id'])
        self.assertEqual(after['body']['components']['generation']['values']['dispatch_limit'],150)
        self.post(root+'/profile',{'kind':'quotation','operation':'retire','business_draft_id':after['id'],'reason':'本版撤下报价分项，其他条件保留'})
        retired=self.get(root)['draft']
        self.assertEqual(set(retired['body']['components']),{'generation'})
        self.assertIn('quotation',self.get(root,{'draft_id':after['id']})['draft']['body']['components'])
        self.assertEqual(self.get(root,{'draft_id':original['id']})['draft']['body'],original['body'])
        self.assertEqual(self.get('/api/v1/energy/plans/'+pid)['points'],p['points'])
        self.post(root+'/profile',{'kind':'settlement','business_draft_id':after['id'],'values':{**common,'site':'另一个站'},'reason':'异对象不能夹进同一方案'},expected=409)

    def test_new_routes_reject_readers_and_other_sources(self):
        import sqlite3,os,json
        pid,p,contract,b=self.seed()
        with sqlite3.connect(self.f.root/'auth.sqlite3') as conn:who='local:'+conn.execute('SELECT user_id FROM auth_account').fetchone()[0]
        self.client.headers['x-knowledge-token']='architecture-scope'
        for scopes,roles in (([self.f.sid],['reader']),(['another-source'],['reader','editor','reviewer','publisher'])):
            policy={'principal':who,'roles':roles,'scopes':scopes,'visibilities':['public','internal'],'environments':['research','synthetic']}
            with patch.dict(os.environ,{'CECEP_KNOWLEDGE_ACCESS_JSON':json.dumps({'architecture-scope':policy})}):
                for suffix in ('day','strategies','strategies/evaluate','execution-lines'):
                    self.post('/api/v1/energy/plans/'+pid+'/business/'+suffix,{},expected=403)
                self.post('/api/v1/energy/evaluation-policy?source_id='+self.f.sid,{},expected=403)

    def test_mismatched_clearing_anchor_blocks_estimate_and_does_not_mutate_plan(self):
        from cecep_console.energy_business_basis import require
        p={'purpose':'intraday','points':[{'start':'2025-01-01T12:00:00+00:00','end':'2025-01-01T13:00:00+00:00','price_anchor':{'kind':'cleared_day_ahead','value':37.05858}}]}
        d={'body':{'quote_currency':'USD','commitments':[]}}
        with patch('cecep_console.energy_business_terms.position',return_value={'day_price':70,'quantity':10,'record_ids':['fixture']}):
            with self.assertRaisesRegex(ValueError,'价格基准不一致'):require(p,d)
        with patch('cecep_console.energy_business_terms.position',return_value={'day_price':37.05858,'quantity':10,'record_ids':['fixture']}):require(p,d)
        self.assertEqual(p['points'][0]['price_anchor']['value'],37.05858)
        d['body']['object_mapping']={'values':{'market':'same','trading_unit':'unit','market_node':'one'}}
        d['body']['commitments']=[{'record':{'id':'fixture','start':p['points'][0]['start'],'end':p['points'][0]['end'],'market_scope':{'market':'same','trading_unit':'unit','node':'different','product':'day_ahead'}}}]
        with patch('cecep_console.energy_business_terms.position',return_value={'day_price':37.05858,'quantity':10,'record_ids':['fixture']}):
            with self.assertRaisesRegex(ValueError,'市场或节点'):require(p,d)

    def test_negative_execution_statement_does_not_allow_later_affirmative_claim(self):
        from cecep_console.energy_guidance import validate_report
        item={'title':'执行核验','text':'不应将内部采用视为已成交','evidence':['e']}
        report={'summary':'仍需外部回执','recommendations':[item],'risks':[item],'counterview':[item]}
        validate_report(report,{'e'},[{'id':'e','kind':'gap'}])
        invalid=deepcopy(report);invalid['summary']='不应将内部采用视为已成交。但本次已成交'
        with self.assertRaises(ValueError):validate_report(invalid,{'e'},[{'id':'e','kind':'gap'}])

    def test_explicit_fee_completion_recomputes_row_state(self):
        from cecep_console.energy_business_calculation import calculate
        pid,p,c,b=self.seed();d=self.get('/api/v1/energy/plans/'+pid+'/business')['draft']
        p=deepcopy(p);p['purpose']='day_ahead'
        for point in p['points']:point['pre_declaration_price_reference']=2
        from cecep_console.energy_store import opened
        with opened(self.f.db) as conn:
            r=calculate(conn,p,{'draft':d,'executions':[]},{'business_draft_id':d['id'],'phase':'expected','fee_per_mwh':0,'fixed_fee':0})
        self.assertTrue(r['totals']['complete'])
        self.assertTrue(all(x['outputs']['state']=='calculated' and not x['outputs']['missing'] for x in r['rows']))

