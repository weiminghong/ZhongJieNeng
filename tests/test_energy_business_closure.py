"""Authenticated synthetic contracts for scope, reservations, pricing and closeout."""
from copy import deepcopy
import unittest
from unittest.mock import patch
from tests import test_energy_plan_business as base
from tests import test_energy_review_workbench as auth
from cecep_console.energy_store import opened
from cecep_console.energy_business_calculation import PROGRAM


class NumericClosureTests(unittest.TestCase):
    def test_fee_allocation_conserves_amount_and_never_infers_zero(self):
        from cecep_console.energy_business_costs import allocate,fees
        item={'name':'明确软件费用','basis':'fixed','rate':10.,'allocation':'by_energy','currency':'USD','evidence':'隔离计算假设'}
        self.assertEqual(allocate([item],[1.,3.]),[2.5,7.5]);self.assertEqual(allocate([item],[0.,0.]),[None,None])
        self.assertEqual(allocate([{**item,'allocation':'equal_intervals'}],[0.,0.]),[5.,5.])
        self.assertIsNone(fees({},'USD'))
        with self.assertRaises(ValueError):fees({'fee_items':[{**item,'rate':None}]},'USD')

    def test_fixed_and_floating_price_rules_use_same_interval_basis(self):
        from cecep_console.energy_contract_pricing import resolve
        r={'values':{'price':-3,'currency':'USD'},'contract_details':{'price_mode':'fixed'}}
        self.assertEqual(resolve(r,None,70,100,'USD'),(-3,None))
        clause={'rule':{'kind':'indexed_difference','currency':'USD','index':'real_time','multiplier':.5,'offset':-5,'floor':-10,'cap':30}}
        self.assertEqual(resolve(r,clause,70,100,'USD'),(30,None))
        self.assertIsNone(resolve(r,clause,70,None,'USD')[0])
        self.assertEqual(resolve(r,clause,0,-10,'USD'),(-10,None))

    def test_zero_error_unchanged_direction_and_small_sample_guards(self):
        from cecep_console.energy_report_judgement import assess,validate
        j=assess({'count':2,'before_mae':0.,'after_mae':0.})
        validate({'judgement':j},{'conclusion':'当前样本误差均为零，没有进一步改善空间','cause':'原因未确认','action':'核对原生样本','condition':'限当前样本','verification':'继续积累独立样本'})
        for text in ('修正无效，需排查模型故障','误差显著改善，可以推广'):
            with self.assertRaises(ValueError):validate({'judgement':j},{'conclusion':text})
        with self.assertRaises(ValueError):validate({'judgement':assess({'count':1,'before_mae':2.,'after_mae':1.})},{'conclusion':'整体有效，可以推广'})
        with self.assertRaises(ValueError):validate({'judgement':assess({'count':48,'before_mae':1.,'after_mae':2.})},{'conclusion':'误差降低'})


class BusinessClosureTests(unittest.TestCase):
    setUp=auth.ReviewWorkbenchTests.setUp
    tearDown=auth.ReviewWorkbenchTests.tearDown
    get=auth.ReviewWorkbenchTests.get
    post=auth.ReviewWorkbenchTests.post
    context=auth.ReviewWorkbenchTests.context
    seed=base.PlanBusinessTests.seed
    scope=base.PlanBusinessTests.scope
    archive=base.PlanBusinessTests.archive

    def update(self,pid,b,revision,quantity=4,start=None):
        p=self.get('/api/v1/energy/plans/'+pid)
        return self.post('/api/v1/energy/plans/'+pid+'/business',{**b,'expected_revision':revision,'rows':[{'start':start or p['points'][12]['start'],'quantity':quantity,'price':0,'contract_quantity':quantity,'reason':'隔离合同分解与计划量'}],'reason':'隔离更新分配'})

    def test_cross_plan_reservation_release_and_termination(self):
        pid,p,c,b=self.seed();self.update(pid,b,1)
        second=self.f.plan(key='another-contract-consumer');q={**b,'expected_revision':0,'rows':[{'start':p['points'][12]['start'],'quantity':3,'price':0,'contract_quantity':3,'reason':'隔离重复占用'}]}
        self.post('/api/v1/energy/plans/'+second+'/business',q,expected=409)
        d=self.get('/api/v1/energy/plans/'+pid+'/business')['draft']
        release={'action':'release','business_draft_id':d['id'],'confirmed':True,'reason':'隔离取消未采用草案占用'}
        route='/api/v1/energy/plans/'+pid+'/business/allocations'
        first=self.post(route,release,key='closure-release-retry');self.assertEqual(first,self.post(route,release,key='closure-release-retry'))
        self.post('/api/v1/energy/plans/'+second+'/business',q)
        self.post(route,{**release,'action':'reserve'},expected=409)
        lifecycle='/api/v1/energy/business-records/'+c+'/lifecycle?source_id='+self.f.sid
        self.post(lifecycle,{'expected_revision':0,'state':'terminated','reason':'仍有占用不可直接终止','confirmed':True},expected=409)
        d2=self.get('/api/v1/energy/plans/'+second+'/business')['draft'];self.post('/api/v1/energy/plans/'+second+'/business/allocations',{**release,'business_draft_id':d2['id']})
        self.post(lifecycle,{'expected_revision':0,'state':'terminated','reason':'隔离合同终止后阻断后续分配','confirmed':True})
        self.post(route,{**release,'action':'reserve'},expected=409)

    def test_cross_day_balance_and_contract_amendment_conserve_total(self):
        pid,p,c,b=self.seed();self.update(pid,b,1,quantity=70)
        record=self.get('/api/v1/energy/business-records/'+c,{'source_id':self.f.sid})
        self.post('/api/v1/energy/business-records',{'source_id':self.f.sid,'object_name':record['object_name'],'kind':'contract','start':record['start'],'end':record['end'],'origin':'research','basis':record['basis'],'values':{**record['values'],'quantity':60},'contract_details':record['contract_details'],'replaces':c,'reason':'修订总量不得小于占用'},expected=409)
        portfolio=self.get('/api/v1/energy/plans/'+pid+'/business')['contract_portfolio']['contracts'][0]
        self.assertEqual((portfolio['reserved'],portfolio['remaining']),(70,30))

    def test_pricing_is_versioned_and_only_resaving_rebinds_draft(self):
        pid,p,c,b=self.seed();route='/api/v1/energy/business-records/'+c+'/pricing?source_id='+self.f.sid
        before=self.get('/api/v1/energy/plans/'+pid+'/business')['draft']
        rule={'expected_revision':0,'kind':'indexed_difference','index':'real_time','multiplier':.5,'offset':-5,'floor':None,'cap':30,'currency':'USD','basis':'隔离指数浮动条款','reason':'明确研究计价参数','confirmed':True}
        first=self.post(route,rule,key='closure-pricing-retry');self.assertEqual(first,self.post(route,rule,key='closure-pricing-retry'))
        self.post(route,rule,expected=409)
        self.assertEqual(self.get('/api/v1/energy/plans/'+pid+'/business')['draft'],before)
        self.update(pid,b,1)
        d=self.get('/api/v1/energy/plans/'+pid+'/business')['draft'];self.assertEqual(d['body']['contracts'][0]['pricing']['revision'],1)

    def test_scope_api_and_calculation_use_business_rows_not_all_forecast_points(self):
        pid,p,c,b=self.seed();s=self.get('/api/v1/energy/plans/'+pid+'/business')
        self.assertEqual((s['scope']['draft']['count'],s['scope']['confirmed']['count']),(1,0))
        r=self.post('/api/v1/energy/plans/'+pid+'/business/calculations',{'business_draft_id':s['draft']['id'],'phase':'expected','program':PROGRAM,'reason':'隔离只核算所选草案时段'})
        self.assertEqual(len(r['rows']),1);self.assertEqual(r['scope']['kind'],'draft')
        self.assertEqual(self.get('/api/v1/energy/plans/'+pid)['points'],p['points'])
