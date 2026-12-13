"""Authenticated synthetic contracts for scope, reservations, pricing and closeout."""
from copy import deepcopy
import unittest
from unittest.mock import patch
from tests import test_energy_plan_business as base
from tests import test_energy_review_workbench as auth
from cecep_console.energy_store import opened
from cecep_console.energy_business_calculation import PROGRAM


class NumericClosureTests(unittest.TestCase):
    def test_report_retry_only_rewrites_invalid_items_and_preserves_verified_text(self):
        import json
        from types import SimpleNamespace
        from unittest.mock import Mock
        from cecep_console.energy_report_generation import _batch
        from cecep_console.energy_report_judgement import assess
        items=[{'id':x,'title':'原实例','facts':[],'evidence':['fact'],'fields':{},'judgement':assess({'count':2,'before_mae':0,'after_mae':0})} for x in ('one','two')]
        fields={'conclusion':'当前样本误差均为零，没有进一步改善空间','cause':'原因未确认','action':'核对原生样本','condition':'仅限当前共同样本','verification':'积累独立样本后复核'}
        good=lambda oid:{'id':oid,'title':'零误差范围核对','fields':dict(fields),'evidence':['fact']}
        first={'summary':'当前样本需核对适用边界','instances':[good('one'),{**good('two'),'fields':{**fields,'conclusion':'修正无效，需排查模型故障'}}]}
        second={'summary':'当前样本需核对适用边界','instances':[good('two')]}
        responses=[]
        for body in (first,second):
            context=Mock();context.__enter__=Mock(return_value=context);context.__exit__=Mock(return_value=False)
            context.read.return_value=json.dumps({'choices':[{'message':{'content':json.dumps(body,ensure_ascii=False)}}]}).encode();responses.append(context)
        settings=SimpleNamespace(ready=True,model='software-fixture',max_output_tokens=2400,base_url='https://fixture.invalid/v1',api_key='synthetic-not-a-key',timeout_seconds=1)
        with patch('cecep_console.energy_report_generation.provider_open',side_effect=responses) as opened_provider,patch('cecep_console.energy_report_generation.validate_endpoint',side_effect=lambda x:x):
            result=_batch([{'id':'fact'}],{'scope':{},'instances':items},settings)
        self.assertEqual(result['status'],'succeeded');self.assertEqual(result['instances'][0]['fields'],fields)
        retry=json.loads(opened_provider.call_args_list[1].args[0].data)['messages'][-1]['content']
        self.assertIn('"id": "two"',retry);self.assertNotIn('"id": "one"',retry)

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
        self.post('/api/v1/energy/business-records',{'source_id':self.f.sid,'object_name':record['object_name'],'kind':'contract','start':record['start'],'end':record['end'],'origin':'research','basis':record['basis'],'values':{**record['values'],'quantity':None},'contract_details':record['contract_details'],'replaces':c,'reason':'空值不能绕过占用余额'},expected=409)
        self.post('/api/v1/energy/business-records',{'source_id':self.f.sid,'object_name':record['object_name'],'kind':'contract','start':record['start'],'end':record['end'],'origin':'research','basis':record['basis'],'values':{**record['values'],'quantity':60},'contract_details':record['contract_details'],'replaces':c,'reason':'修订总量不得小于占用'},expected=409)
        portfolio=self.get('/api/v1/energy/plans/'+pid+'/business')['contract_portfolio']['contracts'][0]
        self.assertEqual((portfolio['reserved'],portfolio['remaining']),(70,30))
        amended=self.post('/api/v1/energy/business-records',{'source_id':self.f.sid,'object_name':record['object_name'],'kind':'contract','start':record['start'],'end':'2025-01-03T00:00:00Z','origin':'research','basis':record['basis'],'values':record['values'],'contract_details':record['contract_details'],'replaces':c,'reason':'延长隔离合同有效期，保留同一总量'})['id']
        next_pid=self.f.plan(body=self.f.scope('2025-01-02'),key='next-day-contract-consumer');next_plan=self.get('/api/v1/energy/plans/'+next_pid)
        body={**b,'contract_id':amended,'rows':[{'start':next_plan['points'][12]['start'],'quantity':40,'price':0,'contract_quantity':40,'reason':'隔离次日分配'}]}
        self.post('/api/v1/energy/plans/'+next_pid+'/business',body,expected=409)
        body['rows'][0].update(quantity=30,contract_quantity=30)
        self.post('/api/v1/energy/plans/'+next_pid+'/business',body)
        portfolio=self.get('/api/v1/energy/plans/'+pid+'/business')['contract_portfolio']['contracts'][0]
        self.assertEqual((portfolio['reserved'],portfolio['remaining']),(100,0))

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

    def test_new_contract_write_routes_require_editor_and_source_authority(self):
        import sqlite3,os,json
        pid,p,c,b=self.seed()
        with sqlite3.connect(self.f.root/'auth.sqlite3') as db:who='local:'+db.execute('SELECT user_id FROM auth_account').fetchone()[0]
        self.client.headers['x-knowledge-token']='isolated-closure-policy'
        for scopes,roles in (([self.f.sid],['reader']),(['different-source'],['reader','editor'])):
            access={'principal':who,'roles':roles,'scopes':scopes,'visibilities':['public','internal'],'environments':['research','synthetic']}
            with patch.dict(os.environ,{'CECEP_KNOWLEDGE_ACCESS_JSON':json.dumps({'isolated-closure-policy':access})}):
                self.post('/api/v1/energy/plans/'+pid+'/business/allocations',{'action':'release','confirmed':True,'reason':'隔离权限守卫'},expected=403)
                self.post('/api/v1/energy/business-records/'+c+'/pricing?source_id='+self.f.sid,{'kind':'fixed_difference','confirmed':True},expected=403)
                self.post('/api/v1/energy/business-records/'+c+'/lifecycle?source_id='+self.f.sid,{'state':'terminated','confirmed':True},expected=403)

    def test_native_document_allocation_preserves_each_hours_original_price(self):
        pid,p,c,b=self.seed();self.archive(pid,p)
        points=p['points'][12:14]
        lines=[dict(start=x['start'],end=x['end'],values=dict(quantity=1,price=price,currency='USD',stage='day_ahead')) for x,price in zip(points,[-3,7])]
        record=self.post('/api/v1/energy/business-records',dict(source_id=self.f.sid,object_name=b['object_name'],kind='clearing',
            start=points[0]['start'],end=points[-1]['end'],origin='research',basis='隔离两时段不同原价',
            values=dict(quantity=2,price=2,currency='USD',stage='day_ahead'),intervals=lines))['id']
        route='/api/v1/energy/plans/'+pid+'/business'
        self.post(route+'/execution-lines',dict(record_id=record,rows=[dict(start=x['start'],end=x['end'],quantity=1,amount=None) for x in points],reason='按原始时段分配'))
        execution=self.get(route)['executions'][0]['record']['intervals']
        self.assertEqual([x['values']['price'] for x in execution],[-3,7])
        bad=[dict(start=points[0]['start'],end=points[0]['end'],quantity=1.5,amount=None)]
        self.post(route+'/execution-lines',dict(record_id=record,rows=bad,reason='不能挪用另一时段余额'),expected=409)

    def test_correction_recalculation_review_closes_and_marks_contract_fulfilled(self):
        pid,p,c,b=self.seed();route='/api/v1/energy/plans/'+pid+'/business'
        rows=[{'start':x['start'],'quantity':0,'price':0,'contract_quantity':1,'reason':'隔离全天合同分解量'} for x in p['points']]
        self.post(route,{**b,'expected_revision':1,'rows':rows,'reason':'隔离全范围业务草案'})
        d=self.archive(pid,p)
        def record(kind,values,parts,**extra):
            return self.post('/api/v1/energy/business-records',{'source_id':self.f.sid,'object_name':b['object_name'],'kind':kind,'start':p['points'][0]['start'],'end':p['points'][-1]['end'],'origin':'research','basis':'隔离全天执行原件，非企业资料','values':values,'intervals':[{'start':x['start'],'end':x['end'],'values':v} for x,v in zip(p['points'],parts)],**extra})['id']
        def link(rid):self.post(route+'/executions',{'record_id':rid,'business_draft_id':d['id']})
        values={'quantity':1,'price':0,'currency':'USD','status':'accepted'}
        submission=record('submission',values,[{**values,'quantity':1 if i==0 else 0} for i in range(24)]);link(submission)
        for stage in ('day_ahead','real_time'):
            v={'quantity':0,'price':0,'currency':'USD','stage':stage};link(record('clearing',v,[v]*24))
        link(record('metering',{'quantity':0},[{'quantity':0}]*24))
        v={'amount':-3,'currency':'USD','amount_basis':'net'};bill=record('settlement',{**v,'amount':-72},[v]*24);link(bill)
        calc={'business_draft_id':d['id'],'phase':'execution','program':PROGRAM,'observed_until':p['coverage_end'],'reason':'隔离固定费用逐区间分配','fee_items':[{'name':'固定处理费','basis':'fixed','rate':24,'allocation':'equal_intervals','currency':'USD','evidence':'显式隔离研究费用'}]}
        first_calc=self.post(route+'/calculations',calc)
        self.assertEqual(first_calc['totals']['net_reference'],-72)
        self.assertTrue(all(x['bill_comparison']['difference']==0 for x in first_calc['rows']))
        review={'action':'evaluate','expected_revision':0,'observed_until':p['coverage_end'],'reason':'隔离对账原件和金额'}
        r=self.post(route+'/reconciliation',review);self.assertGreater(r['open_count'],0)
        self.post(route+'/reconciliation',{'action':'close','expected_revision':r['revision'],'reason':'缺差异说明不得销项','evidence':'隔离测试核对','confirmed':True},expected=409)
        corrected=record('submission',{**values,'quantity':0},[{**values,'quantity':0}]*24,replaces=submission,reason='补正隔离分时申报原件');link(corrected)
        self.post(route+'/reconciliation',{'action':'close','expected_revision':r['revision'],'reason':'原件变化后不得复用旧结果','evidence':'隔离核对依据','confirmed':True},expected=409)
        self.post(route+'/calculations',calc)
        r=self.post(route+'/reconciliation',{**review,'expected_revision':r['revision']})
        self.assertEqual(r['open_count'],0);self.assertGreater(len(r['resolved_history']),0)
        closed=self.post(route+'/reconciliation',{'action':'close','expected_revision':r['revision'],'reason':'逐时重算与原件核对通过','evidence':'隔离补正原件及核算回执','confirmed':True},key='closure-final-review')
        self.assertEqual(closed['status'],'closed')
        portfolio=self.get(route)['contract_portfolio']['contracts'][0]
        self.assertEqual((portfolio['fulfilled'],portfolio['remaining']),(24,76))
        self.post(route+'/calculations',{**calc,'intent':'candidate','reason':'独立比较候选不得替换已核对业务回执'})
        candidate_state=self.get(route);self.assertFalse(candidate_state['reconciliation']['stale']);self.assertEqual(candidate_state['contract_portfolio']['contracts'][0]['fulfilled'],24)
        from cecep_console.energy_plan_business import capture,verify_capture
        report_scope={'source_id':self.f.sid,'mode':p['mode'],'period_start':p['day']+'T00:00:00+00:00','period_end':'2025-01-03T00:00:00+00:00','observed_until':p['coverage_end']}
        from datetime import datetime,timedelta
        report_scope['period_end']=(datetime.fromisoformat(p['day'])+timedelta(days=1)).isoformat()+'+00:00'
        with opened(self.f.db) as conn:
            frozen=capture(conn,report_scope);verify_capture(conn,frozen)
            item=next(x for x in frozen if x['plan_id']==pid)
            self.assertFalse(item['reconciliation_stale']);self.assertTrue(all(x.get('intent','current')=='current' for x in item['calculations']))
            self.assertEqual(len([x for x in item['calculations'] if x['phase']=='execution']),1)
        self.post(route+'/calculations',{**calc,'reason':'重新选择费用回执后必须重新复核'})
        revised_state=self.get(route);self.assertTrue(revised_state['reconciliation']['stale'])
        self.assertEqual(revised_state['contract_portfolio']['contracts'][0]['fulfilled'],0)
        with opened(self.f.db) as conn:
            verify_capture(conn,frozen)
            changed=capture(conn,report_scope);self.assertTrue(next(x for x in changed if x['plan_id']==pid)['reconciliation_stale'])
        old=self.get('/api/v1/energy/business-records/'+submission,{'source_id':self.f.sid});self.assertEqual(old['values']['quantity'],1)
