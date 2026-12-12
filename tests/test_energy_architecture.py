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
        self.assertEqual(after['body']['components']['generation']['values']['dispatch_limit'],150)
        self.assertEqual(self.get(root,{'draft_id':original['id']})['draft']['body'],original['body'])
        self.assertEqual(self.get('/api/v1/energy/plans/'+pid)['points'],p['points'])
        self.post(root+'/profile',{'kind':'settlement','business_draft_id':after['id'],'values':{**common,'site':'另一个站'},'reason':'异对象不能夹进同一方案'},expected=409)

    def test_mismatched_clearing_anchor_blocks_estimate_and_does_not_mutate_plan(self):
        from cecep_console.energy_business_basis import require
        p={'purpose':'intraday','points':[{'start':'2025-01-01T12:00:00+00:00','end':'2025-01-01T13:00:00+00:00','price_anchor':{'kind':'cleared_day_ahead','value':37.05858}}]}
        d={'body':{'quote_currency':'USD','commitments':[]}}
        with patch('cecep_console.energy_business_terms.position',return_value={'day_price':70,'quantity':10,'record_ids':['fixture']}):
            with self.assertRaisesRegex(ValueError,'价格基准不一致'):require(p,d)
        with patch('cecep_console.energy_business_terms.position',return_value={'day_price':37.05858,'quantity':10,'record_ids':['fixture']}):require(p,d)
        self.assertEqual(p['points'][0]['price_anchor']['value'],37.05858)

    def test_explicit_fee_completion_recomputes_row_state(self):
        from cecep_console.energy_business_calculation import calculate
        pid,p,c,b=self.seed();d=self.get('/api/v1/energy/plans/'+pid+'/business')['draft']
        from cecep_console.energy_store import opened
        with opened(self.f.db) as conn:
            r=calculate(conn,p,{'draft':d,'executions':[]},{'business_draft_id':d['id'],'phase':'expected','fee_per_mwh':0,'fixed_fee':0})
        self.assertTrue(r['totals']['complete'])
        self.assertTrue(all(x['outputs']['state']=='calculated' and not x['outputs']['missing'] for x in r['rows']))

