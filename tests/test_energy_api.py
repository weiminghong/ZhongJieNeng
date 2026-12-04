import hashlib,json,os,unittest
from unittest.mock import patch
from fastapi.testclient import TestClient
from tests import test_energy_workflow as fixtures
from cecep_console.energy_api import create_app
from cecep_console.energy_store import opened
from cecep_console.energy_runtime import run_one
from cecep_console.energy_knowledge import import_project_documents,retrieve


class EnergyAPITests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.EnergyFlow();self.f.setUp();root=self.f.root
        self.env=patch.dict(os.environ,{'CECEP_DB_PATH':str(root/'auth.sqlite3'),'CECEP_AUTH_REQUIRED':'1','CECEP_ENERGY_DB_PATH':str(self.f.db),'CECEP_ENERGY_KNOWLEDGE_DB_PATH':str(root/'knowledge.sqlite3'),'CECEP_KNOWLEDGE_ROOT':str(root/'originals'),'CECEP_KNOWLEDGE_EMBED_BACKEND':'','CECEP_KNOWLEDGE_ACCESS_JSON':''});self.env.start()
        self.client=TestClient(create_app(self.f.db,start_worker=False));self.client.__enter__()
    def tearDown(self):self.client.__exit__(None,None,None);self.env.stop();self.f.tearDown()
    def login(self):
        result=self.client.post('/api/v1/auth/register',json={'username':'qa_scope','display_name':'隔离测试','password':'unit-test-only-password','confirm_password':'unit-test-only-password'})
        self.assertEqual(result.status_code,200)

    def test_new_profile_auth_and_retired_routes(self):
        self.assertEqual(self.client.get('/api/health').json()['profile'],'caiso_np15')
        self.assertEqual(self.client.get('/api/v1/energy/catalog').status_code,401)
        self.login();self.assertEqual(self.client.get('/api/v1/research/summary').status_code,410)
        catalog=self.client.get('/api/v1/energy/catalog').json();self.assertEqual(len(catalog['sources']),1)

    def test_persistent_report_uses_authenticated_actor(self):
        self.login();body={**self.f.body,'analysis':'tools_only'}
        response=self.client.post('/api/v1/energy/plans',json={'key':'api-create-report','payload':body});self.assertEqual(response.status_code,200)
        jid=response.json()['job_id'];self.assertEqual(response.json()['state'],'pending')
        with opened(self.f.db) as c:
            self.assertTrue(c.execute('select actor from energy_job').fetchone()[0].startswith('local:'))
        self.assertTrue(run_one(self.f.db));result=self.client.get('/api/v1/energy/tasks/'+jid).json();self.assertEqual(result['state'],'succeeded')
        pid=result['plan_id'];p=self.client.get('/api/v1/energy/plans/'+pid).json();self.assertEqual(p['analysis']['status'],'explicit_tools_only')
        bad=self.client.post('/api/v1/energy/plans',json={'key':'forged-user-test','payload':{**body,'actor':'someone-else'}});self.assertEqual(bad.status_code,409)

    def test_bad_time_and_missing_context_are_business_errors(self):
        self.login()
        r=self.client.get('/api/v1/energy/context',params={'source_id':self.f.sid,'day':'bad-date','cutoff':'not-a-time'})
        self.assertEqual(r.status_code,409);self.assertNotIn('isoformat',r.text)
        r=self.client.post('/api/v1/energy/plans',json={'key':'missing-fields','payload':{'reason':'测试缺项请求','purpose':'intraday'}})
        self.assertEqual(r.status_code,409);self.assertIn('完整',r.json()['error'])

    def test_project_material_rag_is_scoped_and_historical(self):
        self.login();root=self.f.root
        raw='光伏功率预测与日前电价预测配对，用于量价研究方案。人工核对后另存版本。';p=root/'given.txt';p.write_text(raw,encoding='utf-8');sha=hashlib.sha256(p.read_bytes()).hexdigest()
        manifest=root/'project_manifest.json';manifest.write_text(json.dumps([{'name':'用户提供项目要求.txt','path':str(p),'sha256':sha,'bytes':p.stat().st_size,'text_file':str(p),'text_sha256':sha,'official_market_rule':False}]),encoding='utf-8')
        import_project_documents(manifest,self.f.db,root/'knowledge.sqlite3')
        r=retrieve(self.f.db,self.f.sid,'光伏功率预测',mode='reconstruction',cutoff=self.f.body['cutoff']);self.assertTrue(r['facts']);self.assertTrue(all(not x['official_market_rule'] for x in r['facts']))
        strict=retrieve(self.f.db,self.f.sid,'光伏功率预测',mode='strict',cutoff=self.f.body['cutoff']);self.assertEqual(strict['facts'],[])
        original=self.client.get('/api/v1/energy/documents/'+r['documents'][0]['id']+'/original');self.assertEqual(original.content,p.read_bytes())

    def test_agent_queue_and_owner_permissions(self):
        from cecep_console.model_settings import ModelSettings
        self.login();body={k:self.f.body[k] for k in ('source_id','day','cutoff','mode','context_key','purpose')};body.update(skill='data_check',question='核对当前已有资料缺项与模型可调用性')
        r=self.client.post('/api/v1/energy/agent/tasks',json={'key':'api-agent-job','payload':body});self.assertEqual(r.status_code,200);rid=r.json()['agent_run_id']
        with patch('cecep_console.energy_agent.load_settings',return_value=ModelSettings()):self.assertTrue(run_one(self.f.db))
        view=self.client.get('/api/v1/energy/agent/runs/'+rid);self.assertEqual(view.status_code,200);self.assertEqual(view.json()['status'],'tools_only');self.assertGreaterEqual(len(view.json()['steps']),3)
        self.client.post('/api/v1/auth/logout',json={});self.client.post('/api/v1/auth/register',json={'username':'other_reader','display_name':'另一位隔离用户','password':'test-only-other-password','confirm_password':'test-only-other-password'})
        self.assertEqual(self.client.get('/api/v1/energy/agent/runs/'+rid).status_code,403)


if __name__=='__main__':unittest.main()
