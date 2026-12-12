"""Deterministic and authenticated boundaries for reviewed adjustment candidates."""
from copy import deepcopy
import unittest
from unittest.mock import patch

from cecep_console import energy_dispatch_search as offers
from cecep_console import energy_feedback_trial as trial
from cecep_console import energy_rolling_business as rolling
from cecep_console.energy_store import digest,opened,action
from tests import test_energy_review_workbench as fixture
from tests import test_energy_plan_business as business


class OptimizationTests(unittest.TestCase):
    def test_segment_limits_negative_prices_and_equal_ticks(self):
        curve=offers.quote(42,[-10,0,30],3,-5,10)
        self.assertEqual([x['price'] for x in curve],[-5,0,10])
        self.assertAlmostEqual(sum(r['quantity'] for r in curve),42)
        self.assertEqual(offers.quote(10,[0,1,3],3,-2,0),[dict(price=0,quantity=10)])
        with self.assertRaises(ValueError):offers.quote(10,[-1,0,1],0,3,2)

    def test_green_fixed_hours_and_zero_entitlement(self):
        g=dict(allocated_mwh=7,entitled_mwh=7,attribute_price=0,green_rows=[
            dict(start=t,quantity=q) for t,q in [('before',2),('a',5),('b',0)]])
        old=deepcopy(g)
        self.assertEqual(offers.distribute(g,{'a':4,'b':6}),{'a':2,'b':3})
        self.assertEqual(offers.distribute(g,{'a':0,'b':6}),{'a':0,'b':5})
        with self.assertRaisesRegex(ValueError,'剩余'):offers.distribute(g,{'a':1,'b':1})
        with self.assertRaises(ValueError):offers.distribute(dict(g,entitled_mwh=6),{'a':4,'b':6})
        self.assertEqual(g,old)

    def test_fixed_prices_compare_partial_fill_and_preserve_negative_spread(self):
        row=dict(input={},end='b',physical=0,segments=[dict(price=-4,quantity=2),dict(price=2,quantity=6)],green=2,attribute_price=3)
        d={'body':{'contracts':[]}}
        value=offers._cash(d,row,1,-1,-5,{'fill_assumption':'price_taker'},1)
        self.assertEqual(value['assumed_accepted'],2)
        self.assertEqual(value['net'],-2+5+3-1)
        self.assertEqual(value['green_gap'],1)
        self.assertIsNone(value['penalty'])

    def test_rank_requires_improvement_and_sample_size(self):
        def ranked(scores,minimum=4,selected=0):
            r=dict(count=4,hash='ok',applied_index=selected,values=[
                dict(index=i,name='显式参数',net=v,scale=1,mode=2,rows=[dict(start=str(h),net=v/4) for h in range(4)]) for i,v in enumerate(scores)])
            return trial.ranked([dict(replay=r,identity='same',params='fixed',object_name='隔离对象')],minimum)
        self.assertFalse(ranked([1,3],5)['eligible'])
        self.assertFalse(ranked([1,1])['eligible'])
        self.assertTrue(ranked([1,3])['eligible'])
        self.assertEqual(ranked([3,1],selected=1)['change'],2)

    def test_model_requires_same_sample_protection(self):
        rows=[dict(actual=0,original=2,trial=1),dict(actual=2,original=1,trial=2)]
        self.assertTrue(trial.model_score(rows,2)['eligible'])
        self.assertFalse(trial.model_score(rows,3)['eligible'])
        self.assertFalse(trial.model_score(rows,None)['eligible'])
        rows[0]['trial']=2.1
        self.assertFalse(trial.model_score(rows,2)['eligible'])
        self.assertIsNone(trial.model_score([],1))

    def test_price_rule_can_only_change_a_tie_on_future_candidates(self):
        entries=[dict(worst=-3,scale=0,mode=0),dict(worst=-3,scale=.5,mode=1),dict(worst=-4,scale=1,mode=2)]
        self.assertFalse(offers.promote(entries,{'scale':1,'mode':2}))
        self.assertFalse(offers.promote(entries,{'scale':1,'mode':0}))
        self.assertTrue(offers.promote(entries,{'scale':.5,'mode':1}))
        self.assertEqual(entries[0]['mode'],1)

    def test_fractional_adoption_time_is_not_rounded_back_to_hour(self):
        from cecep_console.energy_wallclock import clock
        from cecep_console.energy_simulation_effects import adoption_window
        when=clock('2025-12-31','2026-12-10T09:00:00.001+08:00')['source_now']
        starts=['2025-12-31T09:00:00+00:00','2025-12-31T10:00:00+00:00']
        result=adoption_window([dict(start=t,pv=1) for t in starts],'day_ahead',when)
        self.assertEqual(result['starts'],starts[1:])

    def test_approved_candidate_comparison_uses_real_chosen_strategy(self):
        v=dict(hash='isolated',count=4,applied_index=1,values=[dict(index=0,name='甲',net=5,scale=0,mode=0),dict(index=1,name='乙',net=3,scale=1,mode=2)])
        for arm in v['values']:arm['rows']=[dict(start=str(h),net=arm['net']/4) for h in range(4)]
        result=trial.ranked([dict(replay=v,identity='user',params='terms',object_name='scope')],4)
        self.assertEqual(result['change'],2)
        self.assertTrue(result['eligible'])

    def test_history_cutoff_and_approval_integrity(self):
        session=dict(source_id='s',source_hash='h',model_ids={'pv_day':'a'},joint_protocol=trial.PROTOCOL)
        t=dict(active=True,evidence=dict(source_hash='h',model_ids=session['model_ids'],until='2025-02-01',version=trial.VERSION))
        t['hash']=digest(t)
        with patch.object(trial,'recent',return_value=t):
            self.assertIsNone(trial.active(None,session,'2025-01-31'))
            self.assertIsNone(trial.active(None,dict(session,source_hash='changed'),'2025-02-02'))
            self.assertEqual(trial.active(None,session,'2025-02-02'),t)
            t['revision']=2
            with self.assertRaises(ValueError):trial.active(None,session,'2025-02-02')

    def test_withdrawn_trial_blocks_pending_copies(self):
        with patch.object(trial,'recent',return_value={'hash':'next'}):
            with self.assertRaisesRegex(ValueError,'撤回'):
                rolling.guard_trial(None,'s',[dict(trial_reference={'trial_hash':'previous'})])
            rolling.guard_trial(None,'s',[{}])

    def test_price_taker_grid_has_no_order_or_fact_mutation(self):
        s=dict(start='t',end='z',input={},physical=1,supply=[1,3,5],prices=[-1,0,1],spread=[-3,-1,2],cap=2,low=-1,high=1)
        params=dict(base_ratio=.8,adjustment_ratio=.3,fill_assumption='price_taker',
                    fee_items=[dict(rate=0,basis='per_mwh',allocation='by_energy')])
        before=deepcopy(s)
        d={'body':{'contracts':[]}}
        scores=[offers._candidate(d,[s],params,x,y) for x in (0,.5,1) for y in range(4)]
        self.assertEqual(len(scores),12)
        self.assertEqual(s,before)
        for e in scores:
            self.assertLessEqual(e['total'],2)
            self.assertLessEqual(e['worst'],e['mean'])
            self.assertLessEqual(e['mean'],e['best'])
            self.assertAlmostEqual(e['total'],sum(v['quantity'] for v in e['rows'][0]['segments']))


class FlowBoundary(unittest.TestCase):
    setUp=fixture.ReviewWorkbenchTests.setUp
    tearDown=fixture.ReviewWorkbenchTests.tearDown
    get=fixture.ReviewWorkbenchTests.get
    post=fixture.ReviewWorkbenchTests.post
    seed=business.PlanBusinessTests.seed

    def test_optimization_cannot_use_foreign_draft_or_unapproved_candidate(self):
        pid,p,c,b=self.seed()
        url='/api/v1/energy/plans/'+pid+'/business/optimization'
        v=self.get(url)
        self.assertEqual(v['candidates'],[])
        self.post(url,dict(operation='search',draft_id='unbound',reason='拒绝错误版本'),expected=409)
        self.post(url,dict(operation='apply',draft_id=v['draft_id'],reason='未确认不采用',index=0),expected=409)
        self.assertEqual(self.get(url)['draft_id'],v['draft_id'])

    def test_rule_upper_limit_and_version_change(self):
        sid=self.f.sid
        history=[['2025-01-01T09:00:00+00:00',2],['2025-01-01T10:00:00+00:00',5],['2025-01-01T12:00:00+00:00',900]]
        v=dict(revision=1,active=True,parts=['thresholds'],policy={'net_gap':2},
               evidence=dict(minimum=2,series={'net_gap':history},until='2025-01-01T10:00:00+00:00',thresholds={'net_gap':{'eligible':True}}))
        rule=dict(target='net_gap',revision=2,threshold=6)
        ctx=dict(source_id=sid,cutoff='2025-01-01T12:00:00+00:00',simulation={'id':'session'})
        with opened(self.f.db,write=True) as c, patch('cecep_console.energy_simulation.get_session',return_value={}),patch.object(trial,'active',return_value=v):
            action(c,self.f.actor,trial.TRIAL,sid,v)
            self.assertEqual(trial.adaptive(c,ctx,rule)['threshold'],5)
            self.assertEqual(trial.adaptive(c,ctx,dict(rule,threshold=3))['threshold'],3)
            self.assertIsNone(trial.adaptive(c,ctx,dict(rule,revision=3)))
