"""Synthetic software checks for concurrent rules and immutable rollovers."""
from copy import deepcopy
import unittest

from tests import test_energy_review_workbench as auth
from cecep_console import energy_monitor_policy as monitor
from cecep_console.energy_rolling_business import _flow, _narrow, _eligible
from cecep_console.energy_store import opened


class RollingMonitor(unittest.TestCase):
    setUp=auth.ReviewWorkbenchTests.setUp
    tearDown=auth.ReviewWorkbenchTests.tearDown
    get=auth.ReviewWorkbenchTests.get
    post=auth.ReviewWorkbenchTests.post

    def test_independent_cooldown_and_versioned_partial_change(self):
        url='/api/v1/energy/monitor-policy?source_id='+self.f.sid
        rules=[dict(target=k,enabled=True,threshold=1,cooldown_seconds=c)
               for k,c in [('pv_day',7200),('price_day',0)]]
        body=dict(expected_revision=0,reason='隔离独立冷却验证',rules=rules)
        first=self.post(url,body,key='rolling-policy-retry')
        self.assertEqual(first,self.post(url,body,key='rolling-policy-retry'))
        self.post(url,body,expected=409)
        ctx=dict(source_id=self.f.sid,simulation={'id':'trial'},cutoff='2025-01-01T12:00:00+00:00',
                 points=[dict(start='2025-01-01T11:00:00+00:00',end='2025-01-01T12:00:00+00:00',
                 actual_visible=True,values={'solar_actual_mw':1,'dam_lmp':-2},
                 predictions={'pv_day':{'value':3},'price_day':{'value':0}})])
        with opened(self.f.db,write=True) as c:
            v=monitor.evaluate(c,ctx,self.f.actor)
            self.assertEqual([x['state'] for x in v['events']],['triggered','triggered'])
            self.assertEqual(v,monitor.evaluate(c,ctx,self.f.actor))
            ctx['cutoff']='2025-01-01T13:00:00+00:00'
            ctx['points'][0].update(start='2025-01-01T12:00:00+00:00',end=ctx['cutoff'])
            self.assertEqual([x['state'] for x in monitor.evaluate(c,ctx,self.f.actor)['events']],['cooldown','triggered'])
            self.assertEqual(len(monitor.events_for(c,self.f.sid)),4)
            scope=dict(source_id=self.f.sid,period_start='2025-01-01',observed_until=ctx['cutoff'],simulation_id='trial')
            self.assertEqual(len(monitor.capture(c,scope)['groups']),2)
        updated=self.post(url,{**rules[1],'expected_revision':1,'reason':'单独停用价格条件','enabled':False})
        self.assertEqual([(r['enabled'],r['revision']) for r in updated['rules']],[(True,1),(False,2)])

    def test_duplicate_missing_rate_and_unchanged_batch(self):
        url='/api/v1/energy/monitor-policy?source_id='+self.f.sid
        rule=dict(target='cloud_step',enabled=True,threshold=0,cooldown_seconds=0)
        body=dict(expected_revision=0,reason='明确零阈值',rules=[rule])
        self.post(url,dict(body,rules=[rule,rule]),expected=409)
        self.post(url,dict(body,rules=[dict(rule,threshold=None)]),expected=409)
        self.post(url,body)
        self.post(url,dict(body,expected_revision=1),expected=409)


class Impact(unittest.TestCase):
    def test_approved_points_only_and_scope_narrowing(self):
        start='2025-01-01T11:00:00+00:00';end='2025-01-01T12:00:00+00:00'
        last='2025-01-01T13:00:00+00:00'
        rows=[dict(start=start,quantity=2),dict(start=end,quantity=1)]
        commitments=[dict(record=dict(id=key,start=a,end=b)) for key,a,b in [('1',start,end),('2',end,last)]]
        d={'body':dict(rows=rows,commitments=commitments,commitment_ids=['1','2'],
                       components={'green':dict(values={'allocated_mwh':3,'green_rows':rows})})}
        old=deepcopy(d)
        starts=_eligible(dict(id='p',archive=True),d,{start:{'plan_id':'newer'},end:{'plan_id':'p'}})
        self.assertEqual(starts,{end})
        body=_narrow(d,starts)
        self.assertEqual(body['commitment_ids'],['2'])
        self.assertEqual(body['components']['green']['values']['allocated_mwh'],1)
        self.assertEqual(d,old)

    def test_holding_not_replaced_by_plan_limit_or_green_quantity(self):
        t=dict(start='2025-01-01T11:00:00+00:00',end='2025-01-01T12:00:00+00:00')
        committed=dict(id='one',**t,values=dict(quantity=100,price=0,currency='USD'))
        body=dict(quote_currency='USD',average_power_assumption=True,commitments=[dict(record=committed)],
            components={'generation':dict(values=dict(available_capacity=80,dispatch_limit=70)),
                        'intraday':dict(values=dict(quantity_limit=12)),
                        'green':dict(values=dict(green_rows=[dict(start=t['start'],quantity=75)]))})
        row=dict(quantity=110,price=0,entitled_quantity=200)
        point=dict(**t,pv=120,price=-2,spread=-2)
        v=_flow(dict(body=body),row,point)
        self.assertEqual((v['power'],v['position'],v['gap'],v['uncovered'],v['green_short'],v['price']),(70,100,-30,18,5,-2))
        self.assertEqual((point['pv'],row['quantity'],committed['values']['quantity']),(120,110,100))
        self.assertIsNone(_flow(dict(body=dict(body,average_power_assumption=False)),row,point)['gap'])
        self.assertIsNone(_flow(dict(body=dict(body,commitments=[])),row,point)['gap'])
