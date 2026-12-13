import os
import json
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from cecep_console.energy_api import create_app
from cecep_console.energy_store import opened
from tests import test_energy_lifecycle as fixtures


class LifecycleAPITests(unittest.TestCase):
    def setUp(self):
        self.fixture=fixtures.ExperienceLifecycleTests(methodName="runTest");self.fixture.setUp();self.f=self.fixture.f
        self.env=patch.dict(os.environ,{"CECEP_DB_PATH":str(self.f.root/'auth.sqlite3'),"CECEP_AUTH_REQUIRED":"1","CECEP_ENERGY_DB_PATH":str(self.f.db),"CECEP_KNOWLEDGE_ACCESS_JSON":""});self.env.start()
        self.client=TestClient(create_app(self.f.db,start_worker=False));self.client.__enter__()

    def tearDown(self):
        self.client.__exit__(None,None,None);self.env.stop();self.fixture.tearDown()

    def login(self):
        r=self.client.post('/api/v1/auth/register',json={'username':'isolated_lifecycle_qa','display_name':'隔离生命周期验证','password':'unit-only-lifecycle-password','confirm_password':'unit-only-lifecycle-password'})
        self.assertEqual(r.status_code,200)

    def test_revoke_requires_login_and_explicit_confirm_then_excludes_new_plan(self):
        path='/api/v1/energy/experiences/'+self.fixture.case_id+'/events'
        payload={'source_id':self.f.sid,'action':'withdraw','reason':'隔离验证撤回旧经验','confirmed':True}
        self.assertEqual(self.client.post(path,json={'key':'no-login-event','payload':payload}).status_code,401)
        self.login()
        bad=self.client.post(path,json={'key':'no-confirm-event','payload':{**payload,'confirmed':False}});self.assertEqual(bad.status_code,409)
        r=self.client.post(path,json={'key':'confirmed-case-event','payload':payload});self.assertEqual(r.status_code,200)
        after=self.f.plan(self.fixture.scope,'api-withdraw-next-plan')
        self.assertEqual(self.f.details(after)['experience_uses'][0]['decision'],'excluded')
        read=self.client.get('/api/v1/energy/experiences',params={'source_id':self.f.sid})
        self.assertEqual(read.status_code,200);self.assertEqual(read.json()['items'][0]['lifecycle']['name'],'已撤回')

    def test_case_list_detail_and_withdraw_require_the_actual_source_scope(self):
        self.login();path='/api/v1/energy/experiences';oid=self.fixture.case_id
        policy={'isolated-case-token':dict(principal='restricted-case',roles=['reader','editor'],scopes=['another-source'],visibilities=['public','internal'])}
        with patch.dict(os.environ,{'CECEP_KNOWLEDGE_ACCESS_JSON':json.dumps(policy)}):
            headers={'x-knowledge-token':'isolated-case-token'}
            self.assertEqual(self.client.get(path,params={'source_id':self.f.sid},headers=headers).status_code,403)
            self.assertEqual(self.client.get(path+'/'+oid,headers=headers).status_code,403)
            self.assertEqual(self.client.post(path+'/'+oid+'/events',headers=headers,json=dict(key='cross-source-case-withdraw',payload=dict(source_id=self.f.sid,action='withdraw',confirmed=True,reason='不得跨来源撤回'))).status_code,403)
        self.assertEqual(self.client.get(path+'/'+oid).json()['lifecycle']['state'],'active')

    def test_rejected_payload_does_not_partially_write(self):
        self.login();path='/api/v1/energy/improvements'
        body={'source_id':self.f.sid,'category':{},'title':'类型不合法的输入','description':'不能写入一半的记录'}
        r=self.client.post(path,json={'key':'bad-item-type','payload':body});self.assertEqual(r.status_code,409)
        with opened(self.f.db) as c:self.assertEqual(c.execute('SELECT count(*) FROM energy_improvement').fetchone()[0],0)
        r=self.client.post(path,json={'key':'forged-item-actor','payload':{**body,'category':'workflow','actor':'someone-else'}});self.assertEqual(r.status_code,409)

    def test_plan_filter_and_source_permissions_cover_list_detail_and_writes(self):
        self.login();path='/api/v1/energy/improvements'
        details={'problem':'隔离核对当前方案问题','recommendation':'保留原值并核对输入资料','verification':'以后续同点实绩比较','hypothesis':'','evidence_note':'','evidence_ids':[]}
        body={'source_id':self.f.sid,'plan_id':self.fixture.pid,'category':'data','title':'当前方案改进意见','details':details}
        response=self.client.post(path,json={'key':'scoped-opinion-create','payload':body});self.assertEqual(response.status_code,200)
        oid=response.json()['improvement_id'];query={'source_id':self.f.sid,'plan_id':self.fixture.pid}
        saved=self.client.get(path,params=query);self.assertEqual(saved.status_code,200);self.assertEqual(saved.json()['items'][0]['details'],details)
        self.assertEqual(self.client.get(path,params={**query,'plan_id':'missing'}).status_code,409)
        policy={'isolated-scope-token':{'principal':'isolated-scope','scopes':['unrelated-source'],'roles':['reader','editor'],'visibilities':['public','internal']}}
        with patch.dict(os.environ,{'CECEP_KNOWLEDGE_ACCESS_JSON':json.dumps(policy)}):
            headers={'x-knowledge-token':'isolated-scope-token'}
            self.assertEqual(self.client.get(path,params=query,headers=headers).status_code,403)
            self.assertEqual(self.client.get(path+'/'+oid,headers=headers).status_code,403)
            self.assertEqual(self.client.post(path,json={'key':'scoped-opinion-forbidden','payload':body},headers=headers).status_code,403)
            self.assertEqual(self.client.post(path+'/'+oid+'/events',json={'key':'scoped-state-forbidden','payload':{'source_id':self.f.sid,'state':'active','reason':'不能跨授权来源操作','confirmed':True}},headers=headers).status_code,403)
        self.assertEqual(self.client.get(path,params=query).json()['total'],1)


if __name__=='__main__':unittest.main()
