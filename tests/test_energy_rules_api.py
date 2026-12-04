"""The rules extension must work behind the real login and origin guards."""
import os
import unittest
from unittest.mock import patch
from fastapi.testclient import TestClient

from tests import test_energy_workflow as fixtures
from cecep_console import energy_api
from cecep_console.energy_rules_api import attach
from cecep_console.energy_store import opened
from cecep_console.knowledge_core import Access


class RulesAPITests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.EnergyFlow();self.f.setUp()
        self.env=patch.dict(os.environ,{'CECEP_DB_PATH':str(self.f.root/'auth.sqlite3'),'CECEP_AUTH_REQUIRED':'1','CECEP_ENERGY_DB_PATH':str(self.f.db),'CECEP_ENERGY_KNOWLEDGE_DB_PATH':str(self.f.root/'knowledge.sqlite3'),'CECEP_KNOWLEDGE_ACCESS_JSON':''});self.env.start()
        app=energy_api.create_app(self.f.db,start_worker=False)
        attach(app,self.f.db,lambda request:energy_api.report_access(request),lambda request:energy_api.actor(request))
        self.client=TestClient(app);self.client.__enter__()
        self.scope={k:self.f.body[k] for k in ('source_id','day','cutoff','mode','context_key')}
    def tearDown(self):self.client.__exit__(None,None,None);self.env.stop();self.f.tearDown()
    def login(self):
        r=self.client.post('/api/v1/auth/register',json={'username':'rules_qa','display_name':'规则隔离验核','password':'test-only-rules-strong-pass','confirm_password':'test-only-rules-strong-pass'});self.assertEqual(r.status_code,200)
    def post(self,url,payload,key='rules-api-execute'):
        return self.client.post('/api/v1/energy/rules/'+url,json={'key':key,'payload':payload})

    def test_late_attach_auth_and_actual_actor(self):
        self.assertEqual(self.client.get('/api/v1/energy/rules',params={'source_id':self.f.sid}).status_code,401)
        self.login();listing=self.client.get('/api/v1/energy/rules',params={'source_id':self.f.sid,'query':'核对','page':999});self.assertEqual(listing.status_code,200);self.assertEqual(listing.json()['page'],0)
        result=self.post('execute',self.scope);self.assertEqual(result.status_code,200)
        rid=result.json()['receipt_id']
        with opened(self.f.db) as c:self.assertTrue(c.execute('SELECT actor FROM energy_rule_receipt WHERE id=?',(rid,)).fetchone()[0].startswith('local:'))
        fetched=self.client.get('/api/v1/energy/rules/receipts/'+rid);self.assertEqual(fetched.status_code,200)
        self.assertFalse(fetched.json()['report']['formal_money']['available'])

    def test_invalid_fields_have_chinese_422_without_technical_exception(self):
        self.login()
        for body in ({'program':'power_to_energy'},{**self.scope,'actor':'forged'},{**self.scope,'program':'unknown'},{**self.scope,'selected_start':'bad-time'}):
            response=self.post('execute',body);self.assertEqual(response.status_code,422);self.assertNotIn('KeyError',response.text);self.assertNotIn('isoformat',response.text)

    def test_nested_wrong_types_are_rejected_before_dictionary_or_sql_use(self):
        self.login()
        for field,value in (('program',[]),('program',{}),('rule_id',[]),('plan_id',{}),('selected_start',[]),('subject',{'document_id':[]})):
            response=self.post('preview',{**self.scope,field:value},key='nested-wrong-'+field)
            self.assertEqual(response.status_code,422,(field,response.text))
            self.assertNotIn('TypeError',response.text)
        response=self.post('search',{**self.scope,'question':'软件核验','roles':[{}]})
        self.assertEqual(response.status_code,422);self.assertNotIn('TypeError',response.text)

    def test_origin_and_reader_cannot_write(self):
        self.login()
        evil=self.client.post('/api/v1/energy/rules/execute',json={'key':'hostile-origin-test','payload':self.scope},headers={'Origin':'https://not-this-app.example'})
        self.assertEqual(evil.status_code,403)
        with opened(self.f.db) as c:self.assertEqual(c.execute('SELECT count(*) FROM energy_rule_receipt').fetchone()[0],0)
        with patch.object(energy_api,'access_from_request',return_value=Access(principal='forged-reader',roles=('reader',))):
            self.assertEqual(self.post('execute',self.scope).status_code,403)


if __name__=='__main__':unittest.main()
