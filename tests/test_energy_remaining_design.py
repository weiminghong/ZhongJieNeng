"""Explicit isolated software evidence for remaining design contracts."""
from copy import deepcopy
import unittest
from unittest.mock import patch
from tests import test_energy_plan_business as base
from tests import test_energy_review_workbench as auth

class RemainingDesignTests(unittest.TestCase):
    setUp=auth.ReviewWorkbenchTests.setUp
    tearDown=auth.ReviewWorkbenchTests.tearDown
    get=auth.ReviewWorkbenchTests.get
    post=auth.ReviewWorkbenchTests.post
    seed=base.PlanBusinessTests.seed

    def test_execution_uses_declared_currency_without_relabeling_public_predictions(self):
        from cecep_console.energy_business_calculation import PROGRAM
        pid=self.f.plan();p=self.get('/api/v1/energy/plans/'+pid);route='/api/v1/energy/plans/'+pid+'/business';point=p['points'][12]
        self.post(route,{'expected_revision':0,'object_name':'隔离人民币执行对象','quote_currency':'CNY','average_power_assumption':False,'rows':[{'start':point['start'],'quantity':1,'price':2,'reason':'隔离原件数值声明'}],'reason':'按人民币原件核对执行，公开美元预测不混入'})
        d=self.get(route)['draft'];self.post('/api/v1/energy/plans/'+pid+'/archive',{'source_id':p['source_id'],'day':p['day'],'cutoff':p['cutoff_at'],'mode':p['mode'],'confirmed':True,'reason':'隔离执行版本归档','business_draft_id':d['id'],'business_confirmed':True})
        for kind,values in [('clearing',{'quantity':1,'price':2,'currency':'CNY','stage':'day_ahead'}),('clearing',{'quantity':0,'price':0,'currency':'CNY','stage':'real_time'}),('metering',{'quantity':0})]:
            r=self.post('/api/v1/energy/business-records',{'source_id':self.f.sid,'object_name':'隔离人民币执行对象','kind':kind,'start':point['start'],'end':point['end'],'origin':'research','basis':'隔离币种检查原件声明','values':values})
            self.post(route+'/executions',{'record_id':r['id'],'business_draft_id':d['id']})
        body={'business_draft_id':d['id'],'phase':'execution','observed_until':p['coverage_end'],'program':PROGRAM,'reason':'仅使用人民币执行量价，不自动换汇'}
        result=self.post(route+'/calculations',body);self.assertEqual(result['currency'],'CNY');self.assertEqual(result['rows'][12]['outputs']['gross'],2)
        self.post(route+'/calculations',{**body,'phase':'expected'},expected=409)

    def test_green_amount_uses_explicit_hourly_rights_and_real_zero_price(self):
        from cecep_console.energy_business_calculation import PROGRAM
        from cecep_console.energy_business_profiles import COMMON
        for price in (0,5):
            pid=self.f.plan(key='green-cash-'+str(price));p=self.get('/api/v1/energy/plans/'+pid);route='/api/v1/energy/plans/'+pid+'/business';point=p['points'][12]
            contract=self.post('/api/v1/energy/business-records',{'source_id':self.f.sid,'object_name':'隔离属性核算对象','kind':'contract','start':point['start'],'end':point['end'],'origin':'research','basis':'隔离属性合同声明','values':{'quantity':1,'price':0,'currency':'USD'},'contract_details':{'name':'隔离属性合同','counterparty':'隔离主体','price_mode':'fixed','rights_holder':'隔离主体'}})
            self.post(route,{'expected_revision':0,'object_name':'隔离属性核算对象','contract_id':contract['id'],'quote_currency':'USD','average_power_assumption':False,'rows':[{'start':point['start'],'quantity':1,'price':2,'contract_quantity':0,'reason':'隔离明确小时量'}],'reason':'隔离属性量价分项验证'})
            d=self.get(route)['draft'];values={k:'隔离'+name for k,name,_ in COMMON}
            values.update(attribute_batch='isolated-'+str(price),rights_owner='隔离主体',entitled_mwh=1,allocated_mwh=1,attribute_price=price,ownership_basis='隔离合成权益，非正式属性核销',green_rows=[{'start':point['start'],'quantity':1}])
            self.post(route+'/profile',{'kind':'green','business_draft_id':d['id'],'values':values,'reason':'明确批次和分时属性电量'})
            d=self.get(route)['draft'];self.post('/api/v1/energy/plans/'+pid+'/archive',{'source_id':p['source_id'],'day':p['day'],'cutoff':p['cutoff_at'],'mode':p['mode'],'confirmed':True,'reason':'隔离属性版本采用','business_draft_id':d['id'],'business_confirmed':True})
            for kind,values in [('clearing',{'quantity':1,'price':2,'currency':'USD','stage':'day_ahead'}),('clearing',{'quantity':1,'price':0,'currency':'USD','stage':'real_time'}),('metering',{'quantity':1})]:
                r=self.post('/api/v1/energy/business-records',{'source_id':self.f.sid,'object_name':'隔离属性核算对象','kind':kind,'start':point['start'],'end':point['end'],'origin':'research','basis':'明确隔离属性核算原件','values':values})
                self.post(route+'/executions',{'record_id':r['id'],'business_draft_id':d['id']})
            result=self.post(route+'/calculations',{'business_draft_id':d['id'],'phase':'execution','observed_until':p['coverage_end'],'program':PROGRAM,'reason':'分别核对真实零属性价格和明确非零属性价格'})
            row=next(x for x in result['rows'] if x['start']==point['start'])
            self.assertEqual(row['outputs']['green_attribute'],price);self.assertEqual(row['outputs']['gross'],2+price)
            self.assertIsNone(row['outputs']['net_reference'])

    def test_monitor_latest_interval_dedup_cooldown_and_feedback(self):
        from cecep_console.energy_store import opened
        from cecep_console.energy_monitor_policy import evaluate
        route='/api/v1/energy/monitor-policy?source_id='+self.f.sid
        body={'expected_revision':0,'enabled':True,'target':'pv_day','threshold':1,'cooldown_seconds':7200,'reason':'显式隔离监测阈值'}
        self.post(route,body)
        ctx={'source_id':self.f.sid,'cutoff':'2025-01-01T12:00:00+00:00','bundle_id':'fixture','simulation':{'id':'fixture'},'points':[{'start':'2025-01-01T11:00:00+00:00','end':'2025-01-01T12:00:00+00:00','actual_visible':True,'values':{'solar_actual_mw':2},'predictions':{'pv_day':{'value':0}}}]}
        with opened(self.f.db,write=True) as c:
            first=evaluate(c,ctx,'test:fixture');self.assertTrue(first['triggered']);self.assertEqual(evaluate(c,ctx,'test:fixture')['id'],first['id'])
            second=evaluate(c,{**ctx,'cutoff':'2025-01-01T13:00:00+00:00','bundle_id':'next'},'test:fixture');self.assertEqual(second['state'],'cooldown')
        self.post('/api/v1/energy/monitor-policy/feedback?source_id='+self.f.sid,{'event_id':first['id'],'expected_revision':0,'result':'confirmed','reason':'隔离真实条件触发核对','confirmed':True})
        data=self.get('/api/v1/energy/monitor-policy',{'source_id':self.f.sid});self.assertEqual(data['feedback_counts']['confirmed'],1)

    def test_quote_curve_quantity_conservation_and_stale_draft_guard(self):
        pid,p,c,b=self.seed();route='/api/v1/energy/plans/'+pid+'/business'
        self.post(route,{**b,'expected_revision':1,'rows':[{**b['rows'][0],'quantity':2}],'reason':'隔离报价总量明确为二'})
        d=self.get(route)['draft'];body={'business_draft_id':d['id'],'curves':[{'start':b['rows'][0]['start'],'segments':[{'quantity':1,'price':-3},{'quantity':1,'price':0}]}],'reason':'隔离分段卖出研究报价'}
        self.post(route+'/quotation',body)
        bad=deepcopy(body);bad['business_draft_id']=self.get(route)['draft']['id'];bad['curves'][0]['segments'][0]['quantity']=2
        self.post(route+'/quotation',bad,expected=409)
        current=self.get(route)['draft'];self.post(route,{**b,'expected_revision':current['revision'],'rows':[{**b['rows'][0],'quantity':3}],'reason':'更改报量后旧报价应过期'})
        self.assertTrue(self.get(route)['draft']['body']['quote_curve_stale'])

    def test_seven_task_schemas_and_version_bound_profile(self):
        pid,p,c,b=self.seed();route='/api/v1/energy/plans/'+pid+'/business'
        data=self.get(route+'/profile');self.assertEqual(len(data['schemas']),7)
        d=self.get(route)['draft'];body={'kind':'quotation','business_draft_id':d['id'],'values':{'quantity_basis':'隔离研究报量依据','quote_floor':-5,'quote_cap':0},'reason':'明确缺项及报价边界'}
        r=self.post(route+'/profile',body,key='remaining-profile-retry');self.assertEqual(r,self.post(route+'/profile',body,key='remaining-profile-retry'))
        self.assertIn('交易主体',r['profile']['missing']);self.assertTrue(r['requires_reassessment'])
        self.post(route+'/profile',body,expected=409)
        latest=self.get(route);self.assertNotEqual(d['content_hash'],latest['draft']['content_hash']);self.assertFalse(latest['analysis_current'])
        self.assertEqual(self.get(route,{'draft_id':d['id']})['draft'],{k:v for k,v in d.items() if k not in ('event_id','at')})
        self.assertEqual(self.get('/api/v1/energy/plans/'+pid)['points'],p['points'])

    def test_green_batch_cannot_be_allocated_twice(self):
        pid,p,c,b=self.seed();second=self.f.plan(key='remaining-second-green-plan')
        self.post('/api/v1/energy/plans/'+second+'/business',b)
        values={'attribute_batch':'隔离属性批次','rights_owner':'隔离主体','entitled_mwh':10,'allocated_mwh':6,'attribute_price':0,'ownership_basis':'合成资料用于软件验证'}
        def body(plan):return {'kind':'green','business_draft_id':self.get('/api/v1/energy/plans/'+plan+'/business')['draft']['id'],'values':values,'reason':'隔离绿电权益防重复分配'}
        self.post('/api/v1/energy/plans/'+pid+'/business/profile',body(pid))
        self.post('/api/v1/energy/plans/'+second+'/business/profile',body(second),expected=409)
        values['allocated_mwh']=4;self.post('/api/v1/energy/plans/'+second+'/business/profile',body(second))

    def test_candidate_acceptance_requires_a_verified_acceptance_result(self):
        from cecep_console.energy_store import opened,action
        item=self.post('/api/v1/energy/improvements',{'source_id':self.f.sid,'category':'workflow','title':'隔离候选版本验证','description':'明确保存样本与候选接收范围'})['improvement_id']
        with opened(self.f.db,write=True) as c:
            record={'id':'synthetic-validation','decision':'observe','candidate_report_id':'synthetic-report','candidate_versions':[],'scope_hash':'synthetic-scope'}
            action(c,'test:fixture','improvement_matched_validation_v1',item,record)
        body={'expected_revision':0,'validation_id':record['id'],'decision':'accept','target_version':'隔离流程候选版本','reason':'观察结果不能直接接收','confirmed':True}
        self.post('/api/v1/energy/improvements/'+item+'/acceptance',body,expected=409)
        observed=self.post('/api/v1/energy/improvements/'+item+'/acceptance',{**body,'decision':'observe'})
        self.assertEqual(observed['activation_state'],'not_activated')
        self.assertFalse(observed['training_started'])

    def test_source_and_reader_permissions_cover_new_business_routes(self):
        import sqlite3,os,json
        pid,p,c,b=self.seed()
        with sqlite3.connect(self.f.root/'auth.sqlite3') as conn:who='local:'+conn.execute('SELECT user_id FROM auth_account').fetchone()[0]
        self.client.headers['x-knowledge-token']='remaining-scope'
        for scopes,roles in (([self.f.sid],['reader']),(['different-source'],['reader','editor'])):
            policy={'principal':who,'roles':roles,'scopes':scopes,'visibilities':['public','internal'],'environments':['research','synthetic']}
            with patch.dict(os.environ,{'CECEP_KNOWLEDGE_ACCESS_JSON':json.dumps({'remaining-scope':policy})}):
                for operation in ('profile','quotation','comparisons','rules'):
                    self.post('/api/v1/energy/plans/'+pid+'/business/'+operation,{},expected=403)
                self.post('/api/v1/energy/input-contracts?source_id='+self.f.sid,{},expected=403)

    def test_editor_cannot_bypass_review_or_rule_publish_authority(self):
        import sqlite3,os,json
        pid,p,c,b=self.seed()
        with sqlite3.connect(self.f.root/'auth.sqlite3') as conn:who='local:'+conn.execute('SELECT user_id FROM auth_account').fetchone()[0]
        self.client.headers['x-knowledge-token']='remaining-editor'
        policy={'principal':who,'roles':['reader','editor'],'scopes':[self.f.sid],'visibilities':['public','internal'],'environments':['research','synthetic']}
        with patch.dict(os.environ,{'CECEP_KNOWLEDGE_ACCESS_JSON':json.dumps({'remaining-editor':policy})}):
            self.get('/api/v1/energy/plans/'+pid+'/business')
            for suffix in ('archive','checks','business/reconciliation'):
                self.post('/api/v1/energy/plans/'+pid+'/'+suffix,{},expected=403)
            self.post('/api/v1/energy/rules/register',{},expected=403)

class ComparisonTests(unittest.TestCase):
    def test_value_comparison_checks_green_attribution_and_decision_time(self):
        from cecep_console.energy_business_comparison import compare
        a={'id':'a','source_id':'s','source_hash':'h','program':'v4','phase':'observed','observed_until':'day-end','currency':'USD','purpose':'intraday','decision_cutoff':'cutoff','business_object':'one',
           'rows':[{'start':'one','end':'two','inputs':{'target_quantity':1,'day_price':0,'rt_price':0},'outputs':{'day_ahead':0,'real_time_difference':0,'contract_difference':0,'green_attribute':0,'cost':0,'net_reference':0}}]}
        b=deepcopy(a);b['id']='b';b['rows'][0]['outputs'].update(green_attribute=3,net_reference=3)
        r=compare(a,b);self.assertEqual(r['attribution']['green_attribute'],3)
        b['decision_cutoff']='later'
        with self.assertRaises(ValueError):compare(a,b)

    def test_future_provider_samples_keep_unknown_time_and_reject_future_actuals(self):
        from cecep_console.energy_input_contracts import inspect
        row={'object':'隔离对象','field':'功率','value':0,'unit':'MW','start':'2025-01-01T10:00:00Z','end':'2025-01-01T11:00:00Z','issued_at':None,'available_at':None,'role':'actual','quality':'原值'}
        data,issues=inspect('equipment',[row]);self.assertIsNone(data[0]['available_at']);self.assertEqual(len(issues),1)
        with self.assertRaises(ValueError):inspect('equipment',[{**row,'available_at':'2025-01-01T10:30:00Z'}])
        with self.assertRaises(ValueError):inspect('equipment',[row,row])
        clearing={**row,'field':'日前成交量','role':'market_result','issued_at':'2024-12-31T12:00:00Z','available_at':'2024-12-31T12:30:00Z'}
        self.assertFalse(inspect('market',[clearing])[1])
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
