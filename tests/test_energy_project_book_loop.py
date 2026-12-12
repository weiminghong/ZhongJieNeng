"""Isolated regressions for source-bound decisions and matched report scores."""
import unittest
from tests import test_energy_period_report as fixture
from cecep_console import energy_period_report as reports
from cecep_console.energy_store import action, opened
from cecep_console.energy_workflow import mutate


class BookFlow(unittest.TestCase):
    setUp=fixture.PeriodReportTests.setUp
    tearDown=fixture.PeriodReportTests.tearDown
    generate=fixture.PeriodReportTests.generate

    def test_release_cannot_be_reassigned_before_withdrawal(self):
        from cecep_console import energy_change_release as release,energy_candidate_acceptance as acceptance
        from cecep_console.energy_store import digest
        import json
        oid='test-release'
        with opened(self.f.db,write=True) as c:
            m=c.execute('SELECT id,manifest FROM energy_model LIMIT 1').fetchone()
            action(c,self.f.actor,'improvement_matched_validation_v1',oid,
                {'decision':'accept_for_scope','id':'v1','validation_protocol':'same_target_point_v2','scope_hash':'s1',
                 'candidate_report_id':'fixture','candidate_versions':[{'id':m['id'],'manifest_hash':digest(json.loads(m['manifest']))}]})
        base=dict(confirmed=True,reason='隔离软件测试候选作用范围',expected_revision=0)
        candidate=dict(base,decision='accept',validation_id='v1',target_version='候选甲')
        acceptance.save(self.f.db,oid,candidate,self.f.actor,'qa-accept')
        release.save(self.f.db,oid,dict(base,action='approve_trial'),self.f.actor,'qa-trial')
        withdraw=dict(candidate,expected_revision=1,decision='withdraw')
        with self.assertRaisesRegex(ValueError,'试运行'):acceptance.save(self.f.db,oid,withdraw,self.f.actor,'qa-early')
        release.save(self.f.db,oid,dict(base,expected_revision=1,action='withdraw'),self.f.actor,'qa-withdraw')
        with self.assertRaisesRegex(ValueError,'原验证'):acceptance.save(self.f.db,oid,dict(withdraw,target_version='候选乙'),self.f.actor,'qa-bad')
        self.assertEqual(acceptance.save(self.f.db,oid,withdraw,self.f.actor,'qa-exit')['decision'],'withdraw')

    def test_one_request_freezes_approved_hours_before_a_second_archive(self):
        job=reports.enqueue(self.f.db,self.body,self.f.actor,'frozen-review',self.access)
        second=self.f.plan(key='late-archive')
        mutate(self.f.db,'archive',second,{**self.f.body,'confirmed':True,'reason':'排队期间另存版本'},self.f.actor,'another-archive')
        self.assertEqual(job,reports.enqueue(self.f.db,self.body,self.f.actor,'frozen-review',self.access))
        current=self.generate('frozen-review')
        self.assertEqual(current['body']['adoption_hours'],24)
        self.assertEqual({r['plan_id'] for r in current['body']['input_refs']},{self.pid})
        self.assertEqual(current['body']['metrics']['power_manual']['count'],0)
        self.assertEqual(self.generate('later')['body']['adoption_hours'],0)

    def test_comparison_does_not_leak_between_sessions_modes_and_dates(self):
        from cecep_console.energy_strategy import KIND,REPLAY,capture
        from cecep_console.energy_store import digest
        with opened(self.f.db,write=True) as c:
            scope=reports.normalize(c,self.body)
            bid=c.execute('SELECT bundle_id FROM energy_plan WHERE id=?',(self.pid,)).fetchone()[0]
            action(c,self.f.actor,'simulation_bundle_bound',bid,{'session_id':'fixture-a'})
            frozen={'id':'same','baseline_plan_id':self.pid}
            frozen['content_hash']=digest(frozen)
            action(c,self.f.actor,KIND,self.pid,frozen)
            action(c,self.f.actor,REPLAY,self.pid,{'id':'one','strategy_id':'same','strategy_hash':frozen['content_hash'],'observed_until':scope['observed_until']})
            action(c,self.f.actor,REPLAY,self.pid,{'id':'orphan','strategy_id':'lost','observed_until':scope['observed_until']})
            active=dict(scope,simulation_id='fixture-a')
            self.assertEqual([r['id'] for r in capture(c,active)],['one'])
            for other in (scope,dict(active,simulation_id='fixture-b'),dict(active,mode='strict'),
                          dict(active,observed_until='2025-01-01T21:00:00+00:00')):
                self.assertFalse(capture(c,other))

    def test_monitor_two_phases_one_opportunity_and_non_event(self):
        from cecep_console.energy_monitor_policy import save,evaluate,feedback,capture
        save(self.f.db,self.f.sid,dict(enabled=True,target='pv_day',threshold=2,cooldown_seconds=0,
             expected_revision=0,reason='仅用于明确监测区间测试'),self.f.actor,'policy')
        with opened(self.f.db,write=True) as c:
            scope=reports.normalize(c,self.body)
            point=dict(start=scope['period_start'],end='2025-01-01T01:00:00+00:00',actual_visible=True,
                       values={'solar_actual_mw':1},predictions={'pv_day':{'value':0}})
            ctx=dict(source_id=self.f.sid,simulation={'id':'sim-a'},cutoff=point['end'],points=[point])
            first=evaluate(c,dict(ctx,bundle_id='pre'),self.f.actor)
            self.assertEqual(first['id'],evaluate(c,dict(ctx,bundle_id='post'),self.f.actor)['id'])
            self.assertNotEqual(first['id'],evaluate(c,dict(ctx,simulation={'id':'sim-b'}),self.f.actor)['id'])
        feedback(self.f.db,self.f.sid,dict(event_id=first['id'],confirmed=True,expected_revision=0,
                 result='correct_negative',reason='隔离样本未发生异常'),self.f.actor,'check')
        with opened(self.f.db) as c:
            group=capture(c,dict(scope,simulation_id='sim-a'))['groups'][0]
            self.assertEqual((group['reviewed'],group['accuracy'],group['recall']),(1,1,None))


class BookMeasures(unittest.TestCase):
    def test_previous_lesson_is_not_a_new_confirmation(self):
        from cecep_console.energy_agent import validate_action_claims
        fact=dict(kind='experience',experience_decision='eligible',report_experience_id='fixture')
        validate_action_claims('已确认经验提示价差方向仍需核对',[fact])
        for text,facts in [('已确认经验提示价差方向仍需核对',[]),
                           ('已确认经验提示价差方向仍需核对',[dict(fact,experience_decision='excluded')]),
                           ('我已确认经验提示中的建议',[fact]),('已确认经验提示谨慎核对，我已确认经验',[fact])]:
            with self.assertRaises(ValueError):validate_action_claims(text,facts)

    def test_single_direction_risk_uses_only_predeclaration_outputs(self):
        from tests.test_energy_simulation_risk import fixture
        from cecep_console.energy_simulation_risk import report
        ctx=fixture()
        ctx['simulation']['pre_declaration_spread']={'qualified':True,'state':'succeeded','forecast_count':3}
        warnings=lambda:[w for w in report(ctx,'day_ahead')['warnings'] if w['rule']=='one_sided_predeclaration']
        self.assertEqual(len(warnings()),1)
        ctx['points'][-1]['predictions']['price_update']['correction']=-1
        self.assertFalse(warnings())
        ctx['points'][-1]['predictions']['price_update']=None
        self.assertFalse(warnings())
        p=report(fixture(),'intraday')['metrics']['current_points'][0]
        self.assertEqual((p['model_price'],p['price']),(25,35))

    def test_direction_is_not_an_acceptance_claim(self):
        from cecep_console.energy_report_judgement import validate
        for item,text in [('direction-0','方向准确率达标'),('direction-1','方向命中未达预期'),('joint-coverage','日内样本达标')]:
            with self.assertRaises(ValueError):validate({'id':item},{'conclusion':text})
        validate({'id':'direction-0'},{'conclusion':'预测集中在负向，多数时段实际为正向'})

    def test_largest_error_can_fall_even_when_one_hour_degrades(self):
        from cecep_console.energy_improvement_validation import evaluate
        from unittest.mock import patch,Mock
        def report(key,values):
            points=[{'start':str(i+1),'end':str(i+2),'day_price_actual':0,'baseline_price':v,
                     'prediction_refs':{'price_day':key}} for i,v in enumerate(values)]
            run={'id':key,'model_id':key+'-model','module':'price_day','cutoff_at':'0'}
            return {'id':key,'source_id':'fixture','period_start':'1','period_end':'3','observed_until':'3',
                    'mode':'reconstruction','content_hash':key,'body':{'forecast_snapshot':{'runs':[run],'points':points}}}
        conn=Mock();conn.execute.return_value.fetchone.return_value={'id':'new-model','name':'候选','manifest':'{}','status':'test'}
        with patch('cecep_console.energy_period_report.report_evidence',return_value={'status':'verified'}):
            result=evaluate(conn,report('old',[10,0]),report('new',[0,4]),'baseline_price')
        self.assertEqual(result['result'],'improved')
        self.assertEqual(result['max_point_increase'],4)
        self.assertEqual([r['id'] for r in result['candidate_versions']],['new-model'])

    def test_automatic_price_change_is_not_a_manual_decision(self):
        from cecep_console.energy_adoption_effects import comparisons,price_parts
        p=dict(baseline_price=30,spread=2,model_price=32,price=39,rt_price_actual=40,price_actual=40,
               price_anchor=dict(kind='cleared_day_ahead',business_value=39),manual={})
        v=dict(dam_lmp=37,rt_minus_da_lmp=3)
        self.assertEqual(price_parts(p,v)['manual'],0)
        changed=dict(p,price=32,manual={'price':{'value':32,'original':32}})
        parts=price_parts(changed,v)
        self.assertEqual((parts['automatic'],parts['manual'],sum(parts.values())),(7,-7,-8))
        stats=comparisons([p,changed],reports._stats)
        self.assertEqual((stats['price_anchor']['count'],stats['price_manual']['count'],stats['price_manual']['change']),(2,1,7))

    def test_conditional_deviation_cost_has_signed_trigger_and_zero_branch(self):
        from cecep_console.energy_strategy import deviation_cost
        terms={'tolerance':.30,'multiplier':1.05}
        self.assertIsNone(deviation_cost(0,1,2,3,None))
        self.assertEqual(deviation_cost(0,1,-2,0,terms),2.1)
        self.assertEqual(deviation_cost(10,7,0,-2,terms),0)
        self.assertEqual(deviation_cost(10,5,0,-2,terms),4.2)
        self.assertEqual(deviation_cost(10,5,-2,0,terms),0)
        self.assertEqual(deviation_cost(1,1,-2,0,terms),0)

    def test_neutral_boundary_and_coverage_target_require_enough_samples(self):
        from cecep_console.energy_evaluation_policy import score
        points=[dict(predeclaration_spread=x,spread_actual=x) for x in (0,-2,2)]
        rows=[dict(start='t',actual=0,absolute_error=0,interval=dict(available=True,q10=0,q90=1))]
        groups=[dict(module=m,dimension='all',rows=rows) for m in ('pv_day','price_day')]
        policy=dict(minimum_samples=4,neutral_band=2,power_denominator='actual_energy',target_joint_coverage=.85)
        scores=score(dict(points=points),policy,groups)
        self.assertEqual(scores['direction'][0]['matches'],2)
        self.assertFalse(scores['direction'][0]['minimum_met'])
        self.assertIsNone(scores['joint'][0]['target_met'])
        scores=score(dict(points=points),dict(policy,minimum_samples=1,neutral_band=0),groups)
        self.assertTrue(scores['joint'][0]['target_met'])
        self.assertEqual(scores['direction'][0]['accuracy'],2/3)

    def test_market_events_no_ramp_through_missing_point_or_partial_forecasts(self):
        from cecep_console.energy_event_scores import diagnostic_events
        rows=[dict(start=t,end=t+1,run_id='a',prediction=f,actual=a,absolute_error=abs(f-a))
              for t,f,a in [(0,12,9),(1,-1,-2),(3,1,13)]]
        result=diagnostic_events({'points':[]},[dict(dimension='all',module='price_day',rows=rows)],
                                 {'price_thresholds':dict(high=10,low=0,ramp=5),'minimum_samples':3})
        high,low,ramp=result['price_events']
        self.assertEqual((high['missed'],high['false_alarm'],high['hit']),(1,1,0))
        self.assertEqual((low['hit'],ramp['count'],ramp['hit']),(1,1,1))
        self.assertEqual(result['risk_events'][0]['count'],0)
