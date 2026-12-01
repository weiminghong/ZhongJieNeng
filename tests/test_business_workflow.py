from tests.business_fixtures import research_parameters,research_scope
import copy
import csv
import unittest
from fastapi.testclient import TestClient
from cecep_console import business_workflow as bw, learning as ml, data_flow
from cecep_console.api import create_app
from tests import test_multitask_learning as fixtures


class BusinessWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.MultitaskLearningTests();self.f.setUp();self.s=self.f.s
        self.pred={}
        for role,task in dict(pv=bw.PV_TASK,**bw.PRICE_TASKS).items():
            if role=='spread':continue
            _,ids=self.f.train(task)
            self.pred[role]=ml.prediction(self.s,ids[0],"2024-02-26")
        data_flow.reconcile(self.s,self.f.sha)
        self.base=dict(**research_scope(),parameters=research_parameters(),energy_assumption_confirmed=True,source_key=bw.SOURCE,trading_date="2024-02-26",record_id=self.pred['pv']['id'],
                       da_record_id=self.pred['da']['id'],rt_record_id=self.pred['rt']['id'],
                       actor="测试处理人",reason="验证完整量价业务链",key="plan-first")

    def tearDown(self):self.f.tearDown()

    def test_prepare_prices_uses_existing_models_and_reuses_saved_results(self):
        pv=ml.prediction(self.s,self.pred['pv']['payload']['model_id'],'2024-02-27')
        chosen={role:self.pred[role]['payload']['model_id'] for role in ('da','rt')}
        jobs=self.s.db.execute('SELECT count(*) FROM ml_job').fetchone()[0]
        with TestClient(create_app()) as c:
            scope=dict(record_id=pv['id'],trading_date='2024-02-27')
            ready=c.get('/api/v1/business/price-preparation',params=scope)
            self.assertEqual(ready.status_code,200,ready.text)
            self.assertEqual(len(ready.json()['groups']),3)
            body=dict(**scope,models=chosen,actor='组合验收',reason='使用已有权重核验同条件价格组合，不进行训练')
            first=c.post('/api/v1/business/prepare-prices',json=body)
            self.assertEqual(first.status_code,200,first.text);self.assertTrue(first.json()['complete'])
            self.assertEqual({r['status'] for r in first.json()['results']},{'created'})
            second=c.post('/api/v1/business/prepare-prices',json=body)
            self.assertEqual({r['status'] for r in second.json()['results']},{'reused'})
            self.assertEqual([r['record_id'] for r in first.json()['results']],[r['record_id'] for r in second.json()['results']])
            invalid=c.post('/api/v1/business/prepare-prices',json={**body,'models':{'da':chosen['rt']}})
            self.assertEqual(invalid.status_code,400)
            for item in first.json()['results']:
                obj=ml.get_object(self.s,item['record_id']);self.assertEqual(obj['source_hash'],pv['source_hash']);self.assertEqual(obj['payload']['logical_cutoff'],pv['payload']['logical_cutoff'])
        self.assertEqual(self.s.db.execute('SELECT count(*) FROM ml_job').fetchone()[0],jobs)

    def test_saved_plan_comparison_rejects_mixed_forecasts_and_preserves_missing(self):
        with TestClient(create_app()) as client:
            plans=[]
            for index,ratio in enumerate((.8,.9)):
                response=client.post('/api/v1/business/commands',json={**self.base,'action':'create_plan','key':'compare-'+str(index),'parameters':research_parameters(bid_ratio=ratio)})
                self.assertEqual(response.status_code,200,response.text);plans.append(response.json()['plan'])
            query=dict(source_key=bw.SOURCE,trading_date='2024-02-26',plan_id=plans[0]['id'],comparison_id=plans[1]['id'])
            response=client.get('/api/v1/business/plan-comparison',params=query)
            self.assertEqual(response.status_code,200,response.text);result=response.json();self.assertTrue(result['comparable']);self.assertEqual(result['matched_hours'],24)
            self.assertAlmostEqual(result['delta'],plans[1]['estimated']['expected_value']-plans[0]['estimated']['expected_value'])
            report=client.get('/api/v1/business/study-report',params={k:v for k,v in query.items() if k!='comparison_id'}).json()
            self.assertEqual(report['estimated'],plans[0]['estimated']);self.assertIsNone(report['settlement']);self.assertFalse(report['qualification']['production_eligible'])
            a,b=[ml.get_object(self.s,p['id']) for p in plans]
            b=copy.deepcopy(b);b['payload']['price_records']={};self.assertFalse(bw.comparison_data(a,b)['comparable'])
            from cecep_console import knowledge_core as knowledge
            graph=knowledge.graph(self.s,knowledge.Access(),object_id=a['id']);nodes={n['id'] for n in graph['nodes']}
            self.assertIn(self.pred['da']['id'],nodes);self.assertIn(self.pred['rt']['id'],nodes)
            self.assertIn(data_flow.revision_id(self.f.sha),nodes)
            b=copy.deepcopy(a);b['id']='isolated-comparison';b['payload']['hours'][0]['expected_value']=None
            missing=bw.comparison_data(a,b);self.assertEqual(missing['matched_hours'],23);self.assertIsNone(missing['hours'][0]['delta'])
            b['payload'].pop('research_contract_version');self.assertFalse(bw.comparison_data(a,b)['comparable'])

    def test_plan_derive_settle_decomposition_and_idempotency(self):
        with TestClient(create_app()) as c:
            body=dict(self.base,action="create_plan",parameters=research_parameters(bid_ratio=.8))
            first=c.post('/api/v1/business/commands',json=body)
            self.assertEqual(first.status_code,200,first.text)
            plan=first.json()['plan'];self.assertEqual(plan['estimated']['priced_hours'],24)
            self.assertEqual(c.post('/api/v1/business/commands',json=body).json()['plan']['id'],plan['id'])
            wrong=dict(body,parameters=research_parameters(bid_ratio=.7))
            self.assertEqual(c.post('/api/v1/business/commands',json=wrong).status_code,400)
            original=ml.get_object(self.s,plan['id'])['payload']
            obs=data_flow.latest_observation(self.s,self.pred['pv']['id'])
            settlement=c.post('/api/v1/business/commands',json=dict(self.base,action='settle',plan_id=plan['id'],observation_id=obs['id'],key='settle-first'))
            self.assertEqual(settlement.status_code,200,settlement.text)
            result=settlement.json()['settlement'];comparison=result['comparison']
            self.assertEqual(result['actual']['settled_hours'],24)
            self.assertAlmostEqual(comparison['delta'],comparison['power_effect']+comparison['price_effect']+comparison['fee_effect'])
            derived=c.post('/api/v1/business/commands',json=dict(self.base,action='derive_plan',plan_id=plan['id'],parameters=research_parameters(bid_ratio=.6),key='derive-second'))
            self.assertEqual(derived.status_code,200,derived.text)
            self.assertEqual(derived.json()['plan']['parent_plan_id'],plan['id'])
            self.assertEqual(ml.get_object(self.s,plan['id'])['payload'],original)
            self.assertEqual(self.s.db.execute('PRAGMA foreign_key_check').fetchall(),[])

    def test_expected_results_do_not_read_target_day_actuals(self):
        b=bw.Command(**self.base,action='create_plan')
        before=bw.create_plan(self.s,b)[0]
        with self.f.f.csv.open(encoding='utf-8',newline='') as f:
            reader=csv.DictReader(f);fields=reader.fieldnames;rows=list(reader)
        for row in rows:
            if row['日期']=='2024-02-26':
                row['实时价格']='999999';row['日前价格']='-999999';row['光伏总加(实际)']='999999'
        with self.f.f.csv.open('w',encoding='utf-8',newline='') as f:
            writer=csv.DictWriter(f,fieldnames=fields);writer.writeheader();writer.writerows(rows)
        after=bw.create_plan(self.s,b)[0]
        self.assertEqual(before['estimated'],after['estimated'])
        self.assertEqual(before['hours'],after['hours'])
        self.assertEqual(before['risk'],after['risk'])

    def test_unpriced_plan_stays_empty_and_wrong_scope_is_rejected(self):
        args=dict(self.base);args.pop('da_record_id');args.pop('rt_record_id')
        p,sha,parent=bw.create_plan(self.s,bw.Command(**args,action='create_plan'))
        self.assertIsNone(p['estimated']['expected_value'])
        self.assertEqual(p['estimated']['priced_hours'],0)
        validation=ml.prediction(self.s,self.pred['pv']['payload']['model_id'],"2024-02-24",True)
        invalid=dict(args,record_id=validation['id'],trading_date="2024-02-24")
        with self.assertRaisesRegex(ValueError,"调参验证"):
            bw.create_plan(self.s,bw.Command(**invalid,action='create_plan'))
        with self.assertRaises(ValueError):
            bw.create_plan(self.s,bw.Command(**args,action='create_plan',parameters=bw.Parameters(**research_parameters(mode='spread_rule'))))
        bad=copy.deepcopy(p);bad['source_key']='station:lanneng:synthetic'
        with self.assertRaises(Exception):ml.add_object(self.s,'business_plan',bad,sha,parent)
        self.s.db.rollback()


    def test_unconfirmed_power_assumption_rejects_without_plan_and_partial_day_has_no_full_total(self):
        from unittest.mock import patch
        before=self.s.db.execute("SELECT count(*) FROM ml_object WHERE kind='business_plan'").fetchone()[0]
        with self.assertRaisesRegex(ValueError,'确认'):
            bw.create_plan(self.s,bw.Command(**dict(self.base,energy_assumption_confirmed=False),action='create_plan'))
        self.assertEqual(before,self.s.db.execute("SELECT count(*) FROM ml_object WHERE kind='business_plan'").fetchone()[0])
        payload,sha,parent=bw.create_plan(self.s,bw.Command(**self.base,action='create_plan'))
        oid=ml.add_object(self.s,'business_plan',payload,sha,parent);self.s.db.commit();plan=ml.get_object(self.s,oid)
        obs=data_flow.latest_observation(self.s,self.pred['pv']['id']);meta,dates,days=data_flow.source_version(self.s,obs['source_hash']);altered=copy.deepcopy(days)
        altered[self.base['trading_date']][0]['rt_price']=None
        with patch('cecep_console.data_flow.source_version',return_value=(meta,dates,altered)):
            calculated=bw.calculate_settlement(self.s,plan,obs,'测试人','缺季度时仅比较共同完整小时')
        self.assertEqual(calculated['actual']['settled_hours'],23)
        self.assertEqual(calculated['comparison']['matched_hours'],23)
        self.assertIsNone(calculated['actual']['full_day_value']);self.assertFalse(calculated['actual']['complete'])
