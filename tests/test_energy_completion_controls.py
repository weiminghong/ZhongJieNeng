"""Business rules over existing intervals and explicitly selected assumptions."""
import unittest
from copy import deepcopy
from cecep_console.energy_capacity import validate,upper
from cecep_console.energy_amount_policy import policy,amounts,bill_groups
from cecep_console.energy_business_costs import fees,allocate
from cecep_console.energy_trading_qualification import view,require


class CompletionControls(unittest.TestCase):
    def setUp(self):
        self.p=dict(mode='reconstruction',purpose='day_ahead',cutoff_at='2025-12-30T12:00:00+00:00',
                    coverage_start='2025-12-31T00:00:00+00:00',points=[
            dict(start=f'2025-12-31T{h:02d}:00:00+00:00',end=f'2025-12-31T{h+1:02d}:00:00+00:00') for h in (11,12,13)])
        self.d=dict(body=dict(components={},rows=[dict(start=x['start']) for x in self.p['points']]))

    def test_one_hour_capacity_does_not_limit_other_hours(self):
        row=dict(start=self.p['points'][1]['start'],available_capacity=20,dispatch_limit=15,basis='隔离设备一小时降额')
        vals=dict(available_capacity=50,dispatch_limit=60,capacity_periods=[row])
        result=validate(vals,self.p,self.d)
        b=dict(components={'generation':{'values':{**vals,'capacity_periods':result}}})
        self.assertEqual([upper(b,x['start']) for x in self.p['points']],[50,15,50])
        vals['capacity_periods'].append(row)
        with self.assertRaises(ValueError):validate(vals,self.p,self.d)

    def test_capacity_grounding_reaches_agent_as_power_constraints(self):
        from cecep_console.energy_plan_business import grounding
        self.d.update(contract=None,revision=1)
        for row in self.d['body']['rows']:row['reason']='隔离时段依据'
        self.d['body'].update(object_name='隔离对象',contract_id=None,quote_currency='USD',average_power_assumption=True,contracts=[],commitments=[])
        self.d['body']['components']['generation']=dict(kind='generation',name='发电参考计划',missing=[],values=dict(
            capacity_periods=[dict(start=self.p['points'][0]['start'],available_capacity=20,dispatch_limit=15,basis='隔离时段指令')]))
        text=grounding(self.d)
        self.assertIn('调度上限 15 MW',text)
        self.assertIn('隔离时段指令',text)

    def test_zero_limit_and_ended_period_are_protected(self):
        row=dict(start=self.p['points'][0]['start'],available_capacity=0,dispatch_limit=0,basis='停机原件待提供')
        values=dict(capacity_periods=[row])
        self.d['body']['components']['generation']={'values':values}
        self.p['simulation']={'current_business_time':self.p['points'][1]['start']}
        self.assertEqual(validate(values,self.p,self.d),[row])
        with self.assertRaises(ValueError):validate(dict(capacity_periods=[]),self.p,self.d)
        with self.assertRaises(ValueError):validate(dict(capacity_periods=[dict(row,dispatch_limit=3)]),self.p,self.d)

    def test_late_research_not_declaration_qualified(self):
        self.p['simulation']={'current_business_time':self.p['points'][0]['start']}
        self.assertEqual(view(self.p,self.d)['state'],'research_only')
        require(self.p,self.d)
        self.p['mode']='strict'
        with self.assertRaises(ValueError):require(self.p,self.d)
        self.d['body']['components']['quotation']={'values':{'deadline':'2025-12-31T12:00:00+00:00'}}
        self.assertEqual(require(self.p,self.d)['state'],'before_declared_deadline')

    def test_rounding_level_and_negative_half_cases(self):
        rows=[dict(start=x,outputs=dict(gross=.005,cost=0,net_reference=.005)) for x in ('2025-12-30T00:00','2025-12-30T01:00','2025-12-31T00:00')]
        spec=dict(decimals=2,mode='half_up',scope='row',basis='明确本次测试舍入')
        self.assertEqual(amounts(rows,policy(spec))['totals']['net_reference'],'0.03')
        self.assertEqual(amounts(rows,policy(dict(spec,scope='period')))['totals']['net_reference'],'0.02')
        self.assertEqual(amounts(rows,policy(dict(spec,scope='day')))['totals']['net_reference'],'0.02')
        rows[0]['outputs']['net_reference']=-.005
        self.assertEqual(amounts(rows[:1],policy(spec))['totals']['net_reference'],'-0.01')
        self.assertEqual(amounts(rows[:1],policy(dict(spec,mode='half_even')))['totals']['net_reference'],'0.00')
        self.assertIsNone(amounts(rows,None))

    def test_explicit_tax_and_included_fees_do_not_double_count(self):
        row=dict(name='输配费用',basis='per_mwh',rate=10,allocation='by_energy',currency='USD',evidence='隔离明确收费依据')
        selected=fees(dict(fee_items=[dict(row,inclusion='included'),dict(row,tax_mode='tax_excluded',tax_rate=.06)]),'USD')
        self.assertEqual(allocate(selected,[1,2]),[10.6,21.2])
        with self.assertRaises(ValueError):fees(dict(fee_items=[dict(row,tax_mode='tax_excluded')]),'USD')
        with self.assertRaises(ValueError):policy(dict(decimals=2,mode='half_up',scope='row',basis=''))

    def test_bill_comparison_uses_declared_group_rounding_and_currency(self):
        rows=[dict(start='2025-12-30T'+h,outputs=dict(gross=.005,cost=0,net_reference=.005),bill_comparison={}) for h in ('00:00','01:00')]
        documents={r['start']:dict(original_bill_amount=.005,bill_basis='gross',bill_currency='USD') for r in rows}
        spec=dict(decimals=2,mode='half_up',scope='day',basis='隔离每日汇总后舍入')
        result=bill_groups(rows,amounts(rows,spec),documents,'USD')
        self.assertEqual(result[0]['reference'],'0.01')
        self.assertEqual(result[0]['difference'],0)
        result=bill_groups(rows,amounts(rows,dict(spec,scope='row')),documents,'USD')
        self.assertEqual([r['difference'] for r in result],[-.005,-.005])
        documents[rows[1]['start']]['bill_currency']='CNY'
        self.assertIsNone(bill_groups(rows,amounts(rows,spec),documents,'USD')[0]['difference'])

    def test_process_validation_requires_same_business_plan_and_reduces_open_work(self):
        from cecep_console.energy_business_validation import evaluate
        start='2025-12-30T00:00:00+00:00';end='2025-12-30T01:00:00+00:00'
        def report(complete):
            point=dict(start=start,end=end,model_pv=10,model_price=30)
            row=dict(start=start,planned_quantity=10,planned_quote=30)
            if complete:row.update(submitted_quantity=10,day_ahead_cleared_quantity=10,metered_quantity=10,original_bill_amount=300)
            item=dict(plan_id='fixed-plan',archive=dict(draft=dict(content_hash='fixed-draft',body=dict(object_name='隔离对象'))),
                      comparisons=[row],points=[point],adopted_starts=[start],reconciliation=dict(issues=[]) if complete else None)
            return dict(id='after' if complete else 'before',content_hash=str(complete),observed_until=end,body=dict(business_plans=[item]))
        original,candidate=report(False),report(True)
        result=evaluate(original,candidate,'execution_integrity')
        self.assertEqual((result['before_mae'],result['after_mae']),(5,0))
        self.assertEqual(result['validation_protocol'],'same_business_point_v1')
        candidate['body']['business_plans'][0]['comparisons'][0]['planned_quantity']=11
        with self.assertRaises(ValueError):evaluate(original,candidate,'execution_integrity')

    def test_execution_negation_is_allowed_but_later_affirmation_still_rejected(self):
        from cecep_console.energy_guidance import validate_report
        fact=dict(id='scope',kind='scope',name='隔离范围')
        def report(text):
            item=dict(title='核对执行依据',text=text,evidence=['scope'])
            return dict(summary='执行状态尚未确认',recommendations=[item],risks=[item],counterview=[item])
        validate_report(report('研究参考不代表已成交或已结算。'),{'scope'},[fact])
        validate_report(report('不能把草案动作视为已适用、已成交或已结算。'),{'scope'},[fact])
        validate_report(report('后续动作不能视为已申报或已成交。'),{'scope'},[fact])
        with self.assertRaises(ValueError):validate_report(report('研究参考不代表已成交；当前方案已成交。'),{'scope'},[fact])

    def test_native_document_allocations_cannot_borrow_another_hours_balance(self):
        from cecep_console.energy_execution_lines import check_native_balances
        native={'a':dict(values=dict(quantity=1,amount=-10)),'b':dict(values=dict(quantity=10,amount=100))}
        good=[dict(start='a',values=dict(quantity=.4,amount=-4)),dict(start='a',values=dict(quantity=.6,amount=-6))]
        check_native_balances(native,good)
        with self.assertRaises(ValueError):check_native_balances(native,good+[dict(start='a',values=dict(quantity=.1,amount=0))])
        with self.assertRaises(ValueError):check_native_balances(native,[dict(start='a',values=dict(quantity=0,amount=1))])

    def test_saved_rolling_power_equals_preview_constraint_without_replacing_model(self):
        from cecep_console.energy_rolling_business import constrained_points
        from cecep_console.energy_adoption_effects import reference,changed
        point=dict(start='a',pv=120,model_pv=120,manual={})
        receipt=dict(business_hash='fixed',rows=[dict(start='a',after=dict(power=70))])
        result=constrained_points([point],receipt)[0]
        self.assertEqual((result['pv'],result['model_pv'],point['pv']),(70,120,120))
        self.assertEqual(reference(result,'pv'),70)
        self.assertFalse(changed(result,'pv'))
        result['pv']=65;result['manual']['pv']=dict(value=65)
        self.assertTrue(changed(result,'pv'))

    def test_selection_has_no_implicit_first_group(self):
        from cecep_console.energy_feedback_trial import ranked,enabled_parts
        def group(identity):
            return dict(identity=identity,params='same',object_name='隔离单元',
                        replay=dict(hash=identity,count=2,applied_index=0,values=[
                            dict(index=i,mode=i,scale=1,name=str(i),net=2*i,rows=[dict(start=str(j),net=i) for j in range(2)]) for i in range(2)]))
        result=ranked([group('a'),group('b')],2)
        self.assertFalse(result['eligible'])
        self.assertEqual(len(result['groups']),2)
        self.assertIn('strategy',enabled_parts(dict(strategy=result,thresholds={},model=None)))
