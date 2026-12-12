"""Matched-input, attribution, monitoring and operating-round regressions."""
import json
import sqlite3
import unittest
from cecep_console import energy_market_diagnostics as market
from cecep_console import energy_joint_assessment as joint
from cecep_console import energy_decision_scope as scope
from cecep_console import energy_improvement_validation as validation
from cecep_console.energy_store import digest


class BookClosure(unittest.TestCase):
    def test_same_day_is_not_same_round(self):
        c=sqlite3.connect(':memory:')
        self.addCleanup(c.close)
        c.executescript("""create table energy_plan(id,bundle_id);
           create table energy_action(object_id,kind,detail);
           insert into energy_plan values ('a',1),('b',2),('c',3),('d',4);""")
        for i,s in enumerate(('first','second','second'),1):
            c.execute('insert into energy_action values (?,?,?)',(i,'simulation_bundle_bound',json.dumps({'session_id':s})))
        scope.same_round(c,'b','c')
        for pid in ('a','d','unknown'):
            with self.assertRaises(ValueError):scope.same_round(c,'b',pid)

    def test_unavailable_and_corrected_lines_do_not_enter_later_calculations(self):
        from cecep_console.energy_business_evidence import eligible_execution, CHECK
        from cecep_console.energy_business_records import ACTION
        c=sqlite3.connect(':memory:')
        self.addCleanup(c.close)
        c.row_factory=sqlite3.Row
        c.execute('create table energy_action(id integer primary key,object_id,kind,at,detail)')
        links=[dict(at='01',record=dict(id='a',origin='document',available_at='02'))]
        self.assertFalse(eligible_execution(c,links,'01','strict'))
        c.execute('insert into energy_action values (1,?,?,?,?)',('b',ACTION,'03',json.dumps(dict(replaces='a',available_at='04'))))
        self.assertEqual(eligible_execution(c,links,'03','strict'),links)
        with self.assertRaisesRegex(ValueError,'补正'):
            eligible_execution(c,links,'04','strict',require_all=True)
        c.execute('insert into energy_action values (2,?,?,?,?)',('a',CHECK,'04',json.dumps(dict(state='void'))))
        self.assertFalse(eligible_execution(c,links,'03','reconstruction'))
        self.assertEqual(eligible_execution(c,links,'03','reconstruction',1),links)

    def test_forecast_and_weather_roles_cannot_be_assumed_from_field_name(self):
        v=dict(cloud_cover=45,solar_da_forecast_mw=23)
        spec=dict(key='cloud_cover',role='reanalysis',unit='%')
        result=market.qualified_values({'fields':[spec]},v,{})
        self.assertEqual(result['cloud_cover'],45)
        self.assertIsNone(result['solar_da_forecast_mw'])
        self.assertIsNone(market.qualified_values({'fields':[spec,spec]},v,{})['cloud_cover'])

    def test_negative_prices_and_supply_balance_use_source_not_adopted_power(self):
        values=dict(solar_actual_mw=2,solar_da_forecast_mw=5,wind_actual_mw=10,
                    wind_da_forecast_mw=9,load_actual_mw=101,load_da_forecast_mw=100,
                    rt_minus_da_lmp=-4,dam_lmp=-3,rt_lmp=-7,rt_minus_da_lmp_energy=-5,
                    rt_minus_da_lmp_congestion=0,rt_minus_da_lmp_loss=.75)
        out=market.observations(values)
        self.assertEqual((out['renewable_gap'],out['net_gap']),(-2,3))
        self.assertEqual(out['price_parts']['unallocated'],.25)
        self.assertNotIn('price_parts',market.observations(dict(values,rt_lmp=7)))
        self.assertNotIn('net_gap',market.observations(dict(values,load_actual_mw=None)))

    def test_weather_does_not_cross_a_missing_interval_or_use_a_late_value(self):
        def p(start,cloud,solar):
            return dict(start=start,end=start+1,actual_visible=True,
                        values=dict(cloud_cover=cloud,shortwave_radiation=solar,direct_radiation=0,diffuse_radiation=solar))
        points=[p(1,10,1),p(2,0,0),p(4,22,5),p(5,100,201)]
        self.assertEqual([r['signed_change'] for r in market.monitor_points(points,5,'cloud_step')],[-10])
        self.assertEqual([r['signed_change'] for r in market.monitor_points(points,5,'solar_step')],[-1])
        self.assertFalse(market.valid_radiation(dict(points[3]['values'],direct_radiation=10)))
        self.assertIsNone(market.valid_radiation({}))

    def test_weather_mae_excludes_negative_power_not_negative_price(self):
        points=[dict(start=i,end=i+1,market_context=dict(cloud=i,solar=i,radiation_ok=True),
                     raw_pv_actual=a,updated_pv=1,baseline_pv=3,
                     baseline_price=-2,updated_price=-1,rt_price_actual=-2) for i,a in enumerate((0,-1,1,2))]
        result=market.summarize(points,3)
        power,price=result['weather_effects']
        self.assertEqual((power['count'],power['reduction'],price['count'],price['reduction']),(1,1,2,None))

    def test_receipt_missing_cannot_disappear_from_denominator(self):
        keys=('submitted_quantity','day_ahead_cleared_quantity','day_ahead_cleared_price','real_time_cleared_price','metered_quantity','original_bill_amount')
        rule=dict(basis='exercise',rule_version=1,applicability={'state':'applicable'},
                  execution=dict(state='succeeded',formula='test',points=[dict(start=1,end=2,state='available',value=0)]))
        receipt=dict(rule_id='r',hash=digest(rule),report=rule)
        item=dict(plan_id='p',points=[dict(start=i,end=i+1) for i in range(1,5)],adopted_starts=[1,2,4],
                  comparisons=[dict(start=1,record_ids=['line'],**dict.fromkeys(keys,0))],
                  archive=dict(draft=dict(body=dict(rule_receipts=[receipt]))),
                  reconciliation=dict(status='closed',calculation_id='calc'),
                  calculations=[dict(phase='execution',id='calc',program='p',formula='f',
                                rows=[dict(start=1,end=2,outputs={'net_reference':0})])])
        result=market.evidence_coverage([item],4)
        self.assertEqual((result['count'],result['complete']),(2,1))
        self.assertEqual(market.evidence_coverage([dict(item,reconciliation_stale=True)],4)['complete'],0)
        rule['basis']='modified'
        self.assertEqual(market.evidence_coverage([item],4)['rule'],0)

    def test_prose_cannot_invert_hit_counts_or_claim_prices_fell(self):
        from cecep_console.energy_report_judgement import validate,direction_statement,weather_statement
        case={'id':'direction-1','facts':[dict(label='方向命中',text='3 / 4 段，中性排除 0 段')]}
        with self.assertRaisesRegex(ValueError,'同向命中过半'):
            validate(case,{'conclusion':'预测实时高于日前，实绩出现低于日前段，方向呈反向分布。'})
        validate(case,{'conclusion':direction_statement(dict(count=4,matches=3,positive=4,negative=0,zero_count=0))})
        self.assertIn('未过半',direction_statement(dict(count=4,matches=1,positive=4,negative=0,zero_count=2)))
        with self.assertRaisesRegex(ValueError,'平均绝对误差'):
            validate(dict(id='market-weather'),dict(conclusion='云量持平段功率与实时价均大幅下降，日内修正效果待验证。'))
        validate(dict(id='market-weather'),dict(conclusion=weather_statement([dict(before=8,after=4)])))

    def test_smaller_mae_does_not_justify_direction_reversal(self):
        rows=[dict(before=10,after=-.1,actual=1),dict(before=0,after=1,actual=.5)]
        cfg={'evaluation_policy':{'neutral_band':1}}
        d=validation.direction_change(rows,[cfg,cfg])
        self.assertEqual((d['before'],d['after'],d['neutral']),(1,0,1))
        with self.assertRaisesRegex(ValueError,'方向命中减少'):
            validation.check_direction(dict(target='predeclaration_spread',direction_change=d),1)
        with self.assertRaisesRegex(ValueError,'口径不一致'):validation.direction_change(rows,[cfg,{}])
        with self.assertRaisesRegex(ValueError,'样本不足'):validation.check_direction(dict(target='spread',direction_change=d),2)
        with self.assertRaisesRegex(ValueError,'持平'):validation.check_direction(dict(target='spread',direction_change=dict(d,change=0)),1,direction_required=True)

    def test_only_past_joint_errors_can_expand_intervals(self):
        rows=[dict(start=i,end=i+1,origin=i-1,power=[0,2],power_actual=3,price=[-2,2],price_actual=-2)
              for i in range(10)]
        rows[-1]['power_actual']=1e9
        advice=joint.joint_padding(rows,cutoff=9,target=.85,minimum=8)
        self.assertEqual((advice['count'],advice['factor']),(9,.5))
        point=dict(rows[-1],origin=9)
        self.assertEqual(joint.expand(point,advice),dict(power=[0,3],price=[-4,4]))
        self.assertIsNone(joint.expand(dict(point,power=[0,0]),advice))
        with self.assertRaises(ValueError):joint.expand(rows[-1],advice)
        with self.assertRaises(ValueError):joint.joint_padding(rows+rows,cutoff=9,target=.85,minimum=8)
        self.assertIsNone(joint.joint_padding(rows,cutoff=3,target=.85,minimum=3)['factor'])
