"""Synthetic software contracts. Frozen native inference has separate receipts."""
from copy import deepcopy
import unittest
from unittest.mock import patch
from tests import test_energy_plan_business as base
from tests import test_energy_review_workbench as auth
from cecep_console.energy_business_calculation import calculate,PROGRAM
from cecep_console.energy_store import opened


class PositionLedgerTests(unittest.TestCase):
    def test_saved_archive_fact_is_not_a_new_agent_write(self):
        from cecep_console.energy_agent import validate_action_claims
        facts=[{'kind':'plan','archived':True}]
        validate_action_claims('已归档版本可核对原始依据',facts)
        validate_action_claims('所选方案已归档，保持原记录只读',facts)
        for text,proof in [('已归档版本可核对原始依据',[]),('已归档版本可核对，我已归档本次结果',facts),('已重新运行预测模型',facts),('已修改当前方案',facts)]:
            with self.assertRaises(ValueError):validate_action_claims(text,proof)

    def calculate(self,commitments=True):
        start='2025-01-01T12:00:00+00:00';end='2025-01-01T13:00:00+00:00'
        point={'start':start,'end':end,'pv':7.,'baseline_pv':9.,'baseline_price':50.,'price':100.,'updated_price':100.}
        p={'id':'synthetic-plan','version':1,'source_id':'synthetic','purpose':'intraday','mode':'reconstruction','archive':None,'points':[point]}
        record={'id':'cleared','start':start,'end':end,'values':{'quantity':10.,'price':70.,'currency':'USD'}}
        contracts=[{'record':{'id':cid,'object_name':'合成合同对象','values':{'price':price,'currency':'USD'},'contract_details':{'price_mode':'fixed'}}} for cid,price in [('one',80.),('two',60.)]]
        draft={'id':'draft','content_hash':'frozen','contract':None,'body':{'average_power_assumption':True,'quote_currency':'USD','contracts':contracts,
            'rows':[{'start':start,'quantity':7.,'contract_allocations':[{'contract_id':'one','quantity':2.},{'contract_id':'two','quantity':1.}]}],
            'commitments':[{'record':record}] if commitments else []}}
        with patch('cecep_console.energy_business_calculation.source',return_value={'content_hash':'synthetic-source'}):
            return calculate(None,p,{'draft':draft},{'business_draft_id':'draft','phase':'expected'})

    def test_intraday_keeps_cleared_position_and_sums_contracts(self):
        r=self.calculate();row=r['rows'][0]
        self.assertEqual((row['inputs']['quantity'],row['inputs']['day_price']),(10.,70.))
        self.assertEqual((row['outputs']['day_ahead'],row['outputs']['real_time_difference'],row['outputs']['contract_difference'],row['outputs']['gross']),(700.,-300.,10.,410.))
        self.assertEqual(row['comparisons'],[]);self.assertIsNone(r['totals']['net_reference']);self.assertIsNone(r['formal_net'])

    def test_missing_clearing_never_falls_back_to_proposed_quantity_or_predicted_price(self):
        row=self.calculate(False)['rows'][0]
        self.assertIsNone(row['inputs']['quantity']);self.assertIsNone(row['inputs']['day_price']);self.assertIsNone(row['outputs']['gross'])

    def test_generated_detail_numbers_and_execution_claims_are_validated(self):
        from cecep_console.energy_agent import validate_answer
        item={'title':'合同核对','text':'合同覆盖待核对','details':{'action':'核对分时覆盖','condition':'原件与权益齐备','alternative':'保留待补状态'},'evidence':['fact']}
        value={'summary':'待核对业务条件','recommendations':[item],'risks':[item],'counterview':[item]}
        validate_answer(value,[{'id':'fact'}],{})
        for bad in ('保证收益','增加5万元','已成交'):
            changed=deepcopy(value);changed['recommendations'][0]['details']['action']=bad
            with self.assertRaises(ValueError):validate_answer(changed,[{'id':'fact'}],{})


class PositionApiTests(unittest.TestCase):
    setUp=auth.ReviewWorkbenchTests.setUp
    tearDown=auth.ReviewWorkbenchTests.tearDown
    get=auth.ReviewWorkbenchTests.get
    post=auth.ReviewWorkbenchTests.post
    context=auth.ReviewWorkbenchTests.context
    seed=base.PlanBusinessTests.seed
    scope=base.PlanBusinessTests.scope
    archive=base.PlanBusinessTests.archive

    def record(self,p,kind,values,**extra):
        body={'source_id':self.f.sid,'object_name':'合成研究对象','kind':kind,'start':p['points'][12]['start'],'end':p['points'][12]['end'],
              'origin':'research','basis':'隔离软件记录，非正式经营数据','values':values,**extra}
        return self.post('/api/v1/energy/business-records',body)['id']

    def test_binding_freezes_clearing_no_late_replacement_and_source_check(self):
        pid,p,c,b=self.seed()
        rid=self.record(p,'clearing',{'quantity':10,'price':70,'currency':'USD','stage':'day_ahead'},available_at=p['cutoff_at'])
        body={**b,'expected_revision':1,'commitment_ids':[rid],'reason':'绑定明确的隔离日前成交依据'}
        self.post('/api/v1/energy/plans/'+pid+'/business',body)
        d=self.get('/api/v1/energy/plans/'+pid+'/business')['draft']
        new=self.record(p,'clearing',{'quantity':12,'price':75,'currency':'USD','stage':'day_ahead'},available_at=p['cutoff_at'],replaces=rid,reason='隔离原件追加补正')
        self.assertEqual(self.get('/api/v1/energy/plans/'+pid+'/business')['draft']['body']['commitments'][0]['record']['values']['quantity'],10)
        self.post('/api/v1/energy/plans/'+pid+'/business',{**body,'expected_revision':2},expected=409)
        self.post('/api/v1/energy/plans/'+pid+'/business',{**body,'expected_revision':2,'commitment_ids':[new]})
        old=self.get('/api/v1/energy/plans/'+pid+'/business',{'draft_id':d['id']})
        self.assertEqual(old['draft']['body']['commitment_ids'],[rid])
        missing=self.record(p,'clearing',{'quantity':0,'price':0,'currency':'USD','stage':'day_ahead'})
        self.post('/api/v1/energy/plans/'+pid+'/business',{**body,'expected_revision':3,'commitment_ids':[missing]},expected=409)
        future=self.record(p,'clearing',{'quantity':0,'price':0,'currency':'USD','stage':'day_ahead'},available_at='2025-01-02T00:00:00Z')
        self.post('/api/v1/energy/plans/'+pid+'/business',{**body,'expected_revision':3,'commitment_ids':[future]},expected=409)

    def test_record_check_is_append_only_with_retry_and_version_guard(self):
        pid,p,c,b=self.seed();route='/api/v1/energy/business-records/'+c+'/check?source_id='+self.f.sid
        payload={'expected_revision':0,'state':'checked','reason':'核对隔离原件条款','evidence':'合成原件页码与条款','confirmed':True}
        r=self.post(route,payload,key='check-record-unique');self.assertEqual(r,self.post(route,payload,key='check-record-unique'))
        self.post(route,payload,expected=409)
        original=self.get('/api/v1/energy/business-records/'+c,{'source_id':self.f.sid})
        self.assertEqual(original['verification'],'unverified');self.assertEqual(original['check']['state'],'checked')
        self.post(route,{**payload,'expected_revision':1,'state':'void','reason':'隔离原件明确作废'})
        self.post('/api/v1/energy/plans/'+pid+'/business',{**b,'expected_revision':1},expected=409)
        self.assertEqual(self.get('/api/v1/energy/plans/'+pid+'/business')['draft']['contract']['values']['price'],-2)

    def test_multi_contract_allocations_are_explicit_and_conserved(self):
        pid,p,c,b=self.seed()
        second=self.record(p,'contract',{'quantity':5,'price':3,'currency':'USD'},contract_details={'name':'合成第二合同','price_mode':'fixed'})
        body={**b,'expected_revision':1,'contract_ids':[c,second],'rows':[{'start':p['points'][12]['start'],'quantity':2,'price':0,'reason':'原件分时核对','contract_allocations':[{'contract_id':c,'quantity':0},{'contract_id':second,'quantity':2}]}]}
        self.post('/api/v1/energy/plans/'+pid+'/business',body)
        body['expected_revision']=2;body['rows'][0]['contract_allocations'][1]['quantity']=6
        self.post('/api/v1/energy/plans/'+pid+'/business',body,expected=409)

    def test_interval_receipts_reconcile_without_uniform_allocation(self):
        pid,p,c,b=self.seed();d=self.archive(pid,p)
        points=p['points'][12:14]
        body={'source_id':self.f.sid,'object_name':'合成研究对象','kind':'metering','start':points[0]['start'],'end':points[1]['end'],'origin':'research',
              'basis':'显式合成两小时分时计量','values':{'quantity':10},'intervals':[{'start':r['start'],'end':r['end'],'values':{'quantity':q}} for r,q in zip(points,[3,7])]}
        bad=deepcopy(body);bad['intervals'][1]['values']['quantity']=6
        self.post('/api/v1/energy/business-records',bad,expected=409)
        rid=self.post('/api/v1/energy/business-records',body)['id']
        self.post('/api/v1/energy/plans/'+pid+'/business/executions',{'record_id':rid,'business_draft_id':d['id']})
        q={'action':'evaluate','expected_revision':0,'observed_until':'2025-01-02T00:00:00Z','reason':'隔离执行原件逐时对账'}
        route='/api/v1/energy/plans/'+pid+'/business/reconciliation'
        r=self.post(route,q,key='reconciliation-repeat');self.assertEqual(r,self.post(route,q,key='reconciliation-repeat'))
        self.assertEqual([x['metered_quantity'] for x in r['rows']],[3,7]);self.assertGreater(r['open_count'],0)
        missing=next(x for x in r['issues'] if x['kind']=='missing')
        self.post(route,{'action':'acknowledge','expected_revision':1,'issue_id':missing['id'],'reason':'缺项不能直接确认结清','confirmed':True},expected=409)
        self.assertEqual(self.get('/api/v1/energy/plans/'+pid)['points'],p['points'])

    def test_new_write_routes_require_editor_and_matching_source(self):
        pid,p,c,b=self.seed()
        import sqlite3,os,json
        with sqlite3.connect(self.f.root/'auth.sqlite3') as db:who='local:'+db.execute('SELECT user_id FROM auth_account').fetchone()[0]
        self.client.headers['x-knowledge-token']='isolated-position-scope'
        for scopes,roles in (([self.f.sid],['reader']),(['different-source'],['reader','editor'])):
            access={'principal':who,'roles':roles,'scopes':scopes,'visibilities':['public','internal'],'environments':['research','synthetic']}
            with patch.dict(os.environ,{'CECEP_KNOWLEDGE_ACCESS_JSON':json.dumps({'isolated-position-scope':access})}):
                self.post('/api/v1/energy/business-records/'+c+'/check?source_id='+self.f.sid,{'expected_revision':0,'state':'checked','confirmed':True,'reason':'隔离权限检查','evidence':'不能绕过权限'},expected=403)
                self.post('/api/v1/energy/plans/'+pid+'/business/reconciliation',{'action':'evaluate','expected_revision':0,'observed_until':'2025-01-02T00:00:00Z','reason':'隔离权限检查'},expected=403)
