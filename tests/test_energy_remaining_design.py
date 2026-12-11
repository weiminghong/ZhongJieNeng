"""Explicit isolated software evidence for remaining design contracts."""
from copy import deepcopy
import unittest
from tests import test_energy_plan_business as base
from tests import test_energy_review_workbench as auth

class RemainingDesignTests(unittest.TestCase):
    setUp=auth.ReviewWorkbenchTests.setUp
    tearDown=auth.ReviewWorkbenchTests.tearDown
    get=auth.ReviewWorkbenchTests.get
    post=auth.ReviewWorkbenchTests.post
    seed=base.PlanBusinessTests.seed

    def test_seven_task_schemas_and_version_bound_profile(self):
        pid,p,c,b=self.seed();route='/api/v1/energy/plans/'+pid+'/business'
        data=self.get(route+'/profile');self.assertEqual(len(data['schemas']),7)
        d=self.get(route)['draft'];body={'kind':'quotation','business_draft_id':d['id'],'values':{'quantity_basis':'隔离研究报量依据','quote_floor':-5,'quote_cap':0},'reason':'明确缺项及报价边界'}
        r=self.post(route+'/profile',body,key='remaining-profile-retry');self.assertEqual(r,self.post(route+'/profile',body,key='remaining-profile-retry'))
        self.assertIn('交易主体',r['profile']['missing']);self.assertTrue(r['requires_reassessment'])
        self.post(route+'/profile',body,expected=409)
        latest=self.get(route);self.assertNotEqual(d['content_hash'],latest['draft']['content_hash']);self.assertFalse(latest['analysis_current'])
        self.assertEqual(self.get(route,{'draft_id':d['id']})['draft'],d)
        self.assertEqual(self.get('/api/v1/energy/plans/'+pid)['points'],p['points'])

    def test_green_batch_cannot_be_allocated_twice(self):
        pid,p,c,b=self.seed();second=self.f.plan(key='remaining-second-green-plan')
        self.post('/api/v1/energy/plans/'+second+'/business',b)
        values={'attribute_batch':'隔离属性批次','rights_owner':'隔离主体','entitled_mwh':10,'allocated_mwh':6,'attribute_price':0,'ownership_basis':'合成资料用于软件验证'}
        def body(plan):return {'kind':'green','business_draft_id':self.get('/api/v1/energy/plans/'+plan+'/business')['draft']['id'],'values':values,'reason':'隔离绿电权益防重复分配'}
        self.post('/api/v1/energy/plans/'+pid+'/business/profile',body(pid))
        self.post('/api/v1/energy/plans/'+second+'/business/profile',body(second),expected=409)
        values['allocated_mwh']=4;self.post('/api/v1/energy/plans/'+second+'/business/profile',body(second))

class ComparisonTests(unittest.TestCase):
    def test_common_inputs_fee_attribution_and_zero_baseline(self):
        from cecep_console.energy_business_comparison import compare
        a={'id':'a','content_hash':'a','source_id':'s','source_hash':'h','program':'same','phase':'observed','observed_until':'2025-01-02','currency':'USD',
           'rows':[{'start':'hour','end':'end','inputs':{'target_quantity':0,'day_price':-1,'rt_price':0},'outputs':{'day_ahead':0,'real_time_difference':0,'contract_difference':0,'cost':0,'net_reference':0}}]}
        b=deepcopy(a);b['id']='b';b['rows'][0]['outputs'].update(cost=3,net_reference=-3)
        r=compare(a,b);self.assertEqual(r['difference'],-3);self.assertEqual(r['attribution']['fees'],-3);self.assertIsNone(r['relative_to_absolute_baseline'])
        b['rows'][0]['inputs']['target_quantity']=1
        with self.assertRaises(ValueError):compare(a,b)

    def test_structured_experience_conditions_do_not_read_future_weather(self):
        from cecep_console.energy_experience_conditions import validate,match
        rules=validate([{'field':'cloud_cover','operator':'gte','value':50}]);ctx={'cutoff':'2025-01-01T12:00:00Z','points':[{'end':'2025-01-01T13:00:00Z','actual_visible':False,'values':{'cloud_cover':90}}]}
        self.assertFalse(match(rules,ctx)[0]);ctx['points'][0].update(end='2025-01-01T11:00:00Z',actual_visible=True);self.assertTrue(match(rules,ctx)[0])
