"""Business wiring checks; provider and tiny native files are explicit fixtures.

No training or original CAISO inference is claimed by these tests.
"""
import json
import os
import unittest
from unittest.mock import patch
from cecep_console import energy_agent as agent,energy_business_agent as business
from cecep_console import energy_model_services as service,energy_runtime as runtime
from cecep_console.energy_store import opened
from cecep_console.knowledge_core import Access
from cecep_console.model_settings import ModelSettings
from tests import test_energy_model_services as model_fixtures


class BusinessAgentTests(unittest.TestCase):
    def setUp(self):
        self.fixture=model_fixtures.ModelServiceTests(methodName='runTest');self.fixture.setUp()
        self.db=self.fixture.f.db;self.actor=self.fixture.actor;self.access=self.fixture.access
        self.knowledge=patch.dict(os.environ,{'CECEP_ENERGY_KNOWLEDGE_DB_PATH':str(self.fixture.f.root/'business-knowledge.sqlite3'),'CECEP_KNOWLEDGE_EMBED_BACKEND':''});self.knowledge.start()
    def tearDown(self):self.knowledge.stop();self.fixture.tearDown()
    def body(self,module,callable=False):
        body=self.fixture.frozen(module)
        with opened(self.db) as c:
            mid=c.execute('SELECT id FROM energy_model WHERE module=? ORDER BY rowid LIMIT 1',(module,)).fetchone()[0]
        if callable:mid,_=self.fixture.admitted_fixture(module)
        return {**body,'model_id':mid}

    def test_four_business_tasks_dispatch_existing_frozen_model_services(self):
        for module in ('pv_day','price_day','pv_update','price_update'):
            with self.subTest(module=module):
                body=self.body(module,True)
                original_artifact=service._artifact
                def admitted(c,s,m):
                    if m['id']==body['model_id']:return {'ready':True,'reason':'显式软件路由夹具，不证明真实资产准入','checks':[],'artifact_hash':m['manifest']['native_artifact']['sha256']}
                    return original_artifact(c,s,m)
                # Routing fixture: admission and the native estimator are mocked.
                # Real asset rejection is exercised separately without this patch.
                with patch.object(agent,'load_settings',return_value=ModelSettings()),patch.object(service,'_environment',return_value=True),patch.object(service,'_artifact',side_effect=admitted),patch.object(runtime,'native_predict',side_effect=lambda m,r,x:[1.0]*len(x)) as native:
                    queued=business.enqueue_prediction(self.db,body,self.actor,'business-'+module,self.access)
                    self.assertEqual(queued['agent_run_id'],business.enqueue_prediction(self.db,body,self.actor,'business-'+module,self.access)['agent_run_id'])
                    self.assertTrue(runtime.run_one(self.db));self.assertEqual(native.call_count,0)
                    before=business.prediction_result(self.db,queued['agent_run_id'],self.actor,self.access)
                    self.assertEqual(before['model_receipt']['state'],'pending');self.assertFalse(before['model_receipt']['executed'])
                    self.assertTrue(runtime.run_one(self.db));self.assertEqual(native.call_count,1)
                    after=business.prediction_result(self.db,queued['agent_run_id'],self.actor,self.access)
                    self.assertEqual(after['model_receipt']['state'],'succeeded');self.assertTrue(after['model_receipt']['executed'])
                    self.assertEqual(after['model_receipt']['delegation']['request']['model_id'],body['model_id'])
                    self.assertEqual(after['model_receipt']['delegation']['request']['module'],module)
                    self.assertTrue(runtime.run_one(self.db));self.assertEqual(native.call_count,1)
                    diagnosis=business.prediction_result(self.db,queued['agent_run_id'],self.actor,self.access)
                    self.assertEqual(diagnosis['result_analysis_state'],'tools_only')

    def test_missing_weights_records_a_real_block_without_fake_inference(self):
        body=self.body('pv_day')
        with opened(self.db) as c:before=c.execute('SELECT count(*) FROM energy_run').fetchone()[0]
        with patch.object(agent,'load_settings',return_value=ModelSettings()),patch.object(runtime,'native_predict',side_effect=AssertionError('no native call without qualified weights')):
            q=business.enqueue_prediction(self.db,body,self.actor,'missing-original-weights',self.access);runtime.run_one(self.db)
        r=business.prediction_result(self.db,q['agent_run_id'],self.actor,self.access)
        self.assertEqual(r['model_receipt']['state'],'blocked');self.assertFalse(r['model_receipt']['executed'])
        with opened(self.db) as c:self.assertEqual(c.execute('SELECT count(*) FROM energy_run').fetchone()[0],before)

    def test_result_diagnosis_uses_an_actual_output_hour_inside_requested_window(self):
        body=self.body('price_day',True)
        body.update(selected_start=self.fixture.f.times[2],window_start=self.fixture.f.times[0],window_end=self.fixture.f.times[1],operation='reconstruction')
        original=service._artifact
        def admitted(c,s,m):
            if m['id']==body['model_id']:return {'ready':True,'reason':'显式软件路由夹具','checks':[],'artifact_hash':m['manifest']['native_artifact']['sha256']}
            return original(c,s,m)
        with patch.object(agent,'load_settings',return_value=ModelSettings()),patch.object(service,'_environment',return_value=True),patch.object(service,'_artifact',side_effect=admitted),patch.object(runtime,'native_predict',side_effect=lambda m,r,x:[1.0]*len(x)):
            q=business.enqueue_prediction(self.db,body,self.actor,'exact-diagnosis-output-window',self.access)
            runtime.run_one(self.db);runtime.run_one(self.db);runtime.run_one(self.db)
        result=business.prediction_result(self.db,q['agent_run_id'],self.actor,self.access)
        self.assertEqual(result['result_analysis_scope']['selected_start'],self.fixture.f.times[0])
        self.assertNotEqual(result['result_analysis_scope']['selected_start'],body['selected_start'])

    def test_native_tool_calls_reach_real_model_services_and_keep_blocked_receipt(self):
        body=self.body('price_day');requests=[]
        def provider(request,timeout):
            data=json.loads(request.data);requests.append(data)
            names=['inspect_context','source_quality','check_rules','search_documents','inspect_prediction','prepare_prediction_inputs','execute_prediction','read_prediction_receipt']
            completed=[m['name'] for m in data['messages'] if m['role']=='tool']
            if len(completed)<len(names):
                name=names[len(completed)]
                message={'role':'assistant','content':None,'tool_calls':[{'id':'fixture-'+str(len(completed)),'type':'function','function':{'name':name,'arguments':json.dumps({'question':'核对当前预测任务的适用规则及模型工具边界'}) if name=='search_documents' else '{}'}}]}
            else:
                facts=[f for m in data['messages'] if m['role']=='tool' for f in json.loads(m['content']).get('facts',[])]
                ref=next(f['id'] for f in facts if f['kind']=='model_execution')
                item={'title':'核对执行缺项','text':'冻结权重条件不足，原保存结果保持可读，未完成新推理。','evidence':[ref]}
                message={'role':'assistant','content':json.dumps({'summary':'当前专业预测业务受权重条件限制，已保留执行回执。','recommendations':[item,item],'risks':[item],'counterview':[item]},ensure_ascii=False)}
            class Response:
                def __enter__(self):return self
                def __exit__(self,*args):pass
                def read(self,*args):return json.dumps({'choices':[{'message':message,'finish_reason':'tool_calls' if message.get('tool_calls') else 'stop'}]}).encode()
            return Response()
        settings=ModelSettings(enabled=True,base_url='https://example.invalid/v1',api_key='explicit-test-key',model='qwen-test')
        with patch.object(agent,'load_settings',return_value=settings),patch.object(agent,'provider_open',side_effect=provider):
            q=business.enqueue_prediction(self.db,body,self.actor,'native-business-model-tools',self.access);runtime.run_one(self.db)
        r=business.prediction_result(self.db,q['agent_run_id'],self.actor,self.access)
        self.assertEqual(r['state'],'succeeded');self.assertEqual(r['model_receipt']['state'],'blocked');self.assertEqual(len(requests),9)
        out=agent.get_result(self.db,q['agent_run_id'],self.actor,self.access)['result']['agent']
        self.assertEqual(out['native_tool_calls'],8);self.assertFalse(out['new_small_model_inference']);self.assertFalse(out['prediction_job_requested'])
        self.assertTrue(out['prediction_request_recorded'])

    def test_authenticated_http_business_entry_and_review_hook(self):
        import os,secrets
        from fastapi.testclient import TestClient
        from cecep_console.energy_api import create_app
        root=self.fixture.f.root
        with patch.dict(os.environ,{'CECEP_AUTH_REQUIRED':'1','CECEP_DB_PATH':str(root/'http-auth.sqlite3'),'CECEP_ENERGY_KNOWLEDGE_DB_PATH':str(root/'http-knowledge.sqlite3'),'CECEP_KNOWLEDGE_EMBED_BACKEND':'','CECEP_KNOWLEDGE_ACCESS_JSON':''}):
            with TestClient(create_app(self.db,start_worker=False)) as client:
                denied=client.post('/api/v1/energy/prediction-workflows',json={'key':'anonymous-execution','payload':self.body('price_day')})
                self.assertEqual(denied.status_code,401)
                password=secrets.token_urlsafe(24)
                signed=client.post('/api/v1/auth/register',json={'username':'business_fixture','display_name':'软件业务验证','password':password,'confirm_password':password})
                self.assertEqual(signed.status_code,200)
                accepted=client.post('/api/v1/energy/prediction-workflows',json={'key':'http-business-execution','payload':self.body('price_day')})
                self.assertEqual(accepted.status_code,200,accepted.text)
                self.assertEqual(client.get('/api/v1/energy/prediction-workflows/'+accepted.json()['agent_run_id']).status_code,200)
                invalid=client.post('/api/v1/energy/prediction-workflows',json={'key':'bad-business-execution','payload':{**self.body('price_day'),'model_id':'wrong-model'}})
                self.assertEqual(invalid.status_code,422)
                body=self.fixture.scope();body.pop('module');body.update(purpose='intraday',reason='显式软件HTTP复盘验证',analysis='tools_only')
                planned=client.post('/api/v1/energy/plans',json={'key':'http-review-plan','payload':body})
                self.assertEqual(planned.status_code,200,planned.text)
                with patch.object(agent,'load_settings',return_value=ModelSettings()):
                    for _ in range(3):
                        task=client.get('/api/v1/energy/tasks/'+planned.json()['job_id']).json()
                        if task['state']=='succeeded':break
                        self.assertTrue(runtime.run_one(self.db))
                task=client.get('/api/v1/energy/tasks/'+planned.json()['job_id']).json();self.assertEqual(task['state'],'succeeded',task)
                pid=task['plan_id'];body.pop('analysis')
                archived=client.post('/api/v1/energy/plans/'+pid+'/archive',json={'key':'http-review-archive','payload':{**body,'confirmed':True}})
                self.assertEqual(archived.status_code,200,archived.text)
                reviewed=client.post('/api/v1/energy/plans/'+pid+'/review',json={'key':'http-review-snapshot','payload':{**body,'observed_until':self.fixture.f.cutoff}})
                self.assertEqual(reviewed.status_code,200,reviewed.text);self.assertIn('analysis_task',reviewed.json())
                with patch.object(agent,'load_settings',return_value=ModelSettings()):self.assertTrue(runtime.run_one(self.db))
                diagnosis=client.get('/api/v1/energy/reviews/'+reviewed.json()['review_id']+'/analysis')
                self.assertEqual(diagnosis.status_code,200,diagnosis.text);self.assertEqual(diagnosis.json()['state'],'tools_only')
                self.assertTrue(diagnosis.json()['evidence'])


    def test_business_scope_and_privileges_cannot_be_expanded_by_model_text(self):
        body=self.body('price_day')
        with self.assertRaises(PermissionError):business.enqueue_prediction(self.db,body,self.actor,'reader-cannot-execute',Access(principal=self.actor,roles=('reader',)))
        with self.assertRaises(ValueError):business.enqueue_prediction(self.db,{**body,'path':'/private/model'},self.actor,'cannot-read-arbitrary-file',self.access)
        with self.assertRaises(ValueError):business.enqueue_prediction(self.db,{**body,'module':'pv_day'},self.actor,'wrong-model-task',self.access)
        with self.assertRaises(ValueError):business.enqueue_prediction(self.db,{k:v for k,v in body.items() if k!='bundle_id'},self.actor,'missing-fixed-selection',self.access)
        with opened(self.db) as c:ctx=__import__('cecep_console.energy_context',fromlist=['bundle_context']).bundle_context(c,body['bundle_id'])
        scope={k:ctx[k] for k in ('source_id','day','cutoff','mode','context_key','bundle_id')}
        with self.assertRaises(PermissionError):agent.start(self.db,{**scope,'purpose':'day_ahead','skill':'plan_research','question':'不允许在分析中夹带模型执行','prediction_request':body},self.actor,'analysis-must-remain-readonly',self.access)

    def test_editor_permission_is_rechecked_before_each_prediction_tool(self):
        from cecep_console.energy_agent_tools import Tools
        body=self.body('price_day');q=business.enqueue_prediction(self.db,body,self.actor,'permission-changes-mid-task',self.access)
        with opened(self.db) as c:scope=json.loads(c.execute('SELECT context_json FROM energy_agent_run WHERE id=?',(q['agent_run_id'],)).fetchone()[0])
        tools=Tools(self.db,scope,self.access);tools.execution_key=q['agent_run_id']
        policy={'test-policy':{'principal':self.actor,'roles':['reader'],'visibilities':['internal'],'scopes':['energy_project'],'environments':['research']}}
        with patch.dict(os.environ,{'CECEP_KNOWLEDGE_ACCESS_JSON':json.dumps(policy)}):
            with self.assertRaises(PermissionError):business.prediction_tool(tools,'execute_prediction')
        with opened(self.db) as c:self.assertEqual(c.execute("SELECT count(*) FROM energy_job WHERE json_extract(payload_json,'$.kind')='bound_model_inference'").fetchone()[0],0)

    def test_receipt_supported_program_block_is_not_unverified_market_causality(self):
        fact={'id':'model-receipt','name':'专业模型执行委托','kind':'model_execution','value':None,'unit':'','start':None,
              'execution_state':'blocked','weight_registration_missing':True}
        item={'title':'缺权重导致无法形成新预测','text':'当前固定模型未产生新推理。','evidence':[fact['id']]}
        report={'summary':'本轮执行条件缺项。','recommendations':[item],'risks':[dict(item)],'counterview':[dict(item)]}
        self.assertEqual(agent.validate_answer(report,[fact],{})['risks'][0]['title'],item['title'])
        curve={**report,'risks':[{**item,'title':'缺权重导致无法形成新修正曲线'}]}
        self.assertEqual(agent.validate_answer(curve,[{**fact,'kind':'model_execution_receipt'}],{})['risks'][0]['title'],'缺权重导致无法形成新修正曲线')
        with self.assertRaises(ValueError):agent.validate_answer(report,[{**fact,'weight_registration_missing':False}],{})
        with self.assertRaises(ValueError):agent.validate_answer(report,[{**fact,'execution_state':'pending'}],{})
        for title in ('缺权重导致电价下跌','云量导致出力下降','保证收益增加'):
            bad={**report,'recommendations':[{**item,'title':title}]}
            with self.assertRaises(ValueError):agent.validate_answer(bad,[fact],{})

    def test_review_action_pins_snapshot_and_queues_existing_review_skill(self):
        from cecep_console.energy_workflow import create_plan,mutate,plan_detail
        body=self.fixture.scope();body.pop('module');body.update(purpose='intraday',reason='显式软件业务复盘夹具')
        p=create_plan(self.db,body,self.actor,'business-review-plan',llm=False,access=self.access)['plan_id']
        mutate(self.db,'archive',p,{**body,'confirmed':True},self.actor,'business-review-archive')
        r=mutate(self.db,'review',p,{**body,'observed_until':self.fixture.f.cutoff},self.actor,'business-review-numbers')
        q=business.enqueue_review(self.db,r['review_id'],self.actor,self.access)
        self.assertEqual(q['agent_run_id'],business.enqueue_review(self.db,r['review_id'],self.actor,self.access)['agent_run_id'])
        with patch.object(agent,'load_settings',return_value=ModelSettings()):runtime.run_one(self.db)
        result=business.review_result(self.db,r['review_id'],self.actor,self.access)
        self.assertEqual(result['state'],'tools_only')
        with opened(self.db) as c:
            saved=plan_detail(c,p);self.assertEqual(len(saved['reviews']),1)
            scope=json.loads(c.execute('SELECT context_json FROM energy_agent_run WHERE id=?',(q['agent_run_id'],)).fetchone()[0]);self.assertEqual(scope['review_id'],r['review_id']);self.assertEqual(scope['plan_id'],p)
            self.assertEqual(c.execute('SELECT count(*) FROM energy_experience').fetchone()[0],0)

if __name__=='__main__':unittest.main()
