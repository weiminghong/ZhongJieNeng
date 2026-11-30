"""Isolated local account tests; no production credentials or accounts."""
import json,os,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
from cecep_console.api import create_app
from cecep_console.storage import Store

class AuthTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.path=Path(self.tmp.name)/'db.sqlite3'
        self.env=patch.dict(os.environ,CECEP_DB_PATH=str(self.path),CECEP_AUTH_REQUIRED='1',CECEP_KNOWLEDGE_ACCESS_JSON='',CECEP_ML_WORKER='0',CECEP_AGENT_WORKER='0');self.env.start();self.store=Store();self.store.initialize()
        self.body=dict(username='isolated_test',display_name='隔离测试账号',password='IsolatedOnly!012345',confirm_password='IsolatedOnly!012345')
    def tearDown(self):self.store.close();self.env.stop();self.tmp.cleanup()
    def test_registration_session_logout_and_enterprise_identity_remain_separate(self):
        with TestClient(create_app()) as c:
            self.assertEqual(c.get('/api/v1/operations/catalog').status_code,401)
            r=c.post('/api/v1/auth/register',json=self.body);self.assertEqual(r.status_code,200,r.text);self.assertNotIn(self.body['password'],r.text)
            self.assertFalse(r.json()['user']['enterprise_verified']);self.assertIn('HttpOnly',r.headers['set-cookie']);self.assertIn('SameSite=strict',r.headers['set-cookie'])
            self.assertTrue(c.get('/api/v1/auth/session').json()['authenticated'])
            self.assertFalse(c.get('/api/v1/operations/catalog').json()['capabilities']['identity_verified'])
            row=self.store.db.execute('SELECT password_hash FROM auth_account').fetchone();self.assertNotEqual(row[0],self.body['password']);self.assertTrue(row[0].startswith('scrypt$'))
            token=c.cookies.get('cecep_session');self.assertNotEqual(self.store.db.execute('SELECT token_hash FROM auth_session').fetchone()[0],token)
            self.assertEqual(c.post('/api/v1/auth/logout',json={}).status_code,200);self.assertFalse(c.get('/api/v1/auth/session').json()['authenticated'])
            self.assertEqual(c.get('/api/v1/operations/catalog',headers={'cookie':'cecep_session='+token}).status_code,401)
            r=c.post('/api/v1/auth/login',json={k:self.body[k] for k in ['username','password']});self.assertEqual(r.status_code,200,r.text)
    def test_bad_credentials_rate_limit_and_origin(self):
        with TestClient(create_app()) as c:
            self.assertEqual(c.post('/api/v1/auth/register',json=self.body,headers={'origin':'https://other.example'}).status_code,403)
            self.assertEqual(c.post('/api/v1/auth/register',json=self.body).status_code,200)
            self.assertEqual(c.post('/api/v1/auth/register',json=self.body).status_code,409)
            for _ in range(10):
                r=c.post('/api/v1/auth/login',json=dict(username=self.body['username'],password='wrong-unit-test-only'));self.assertEqual(r.status_code,401);self.assertNotIn('wrong-unit-test-only',r.text)
            self.assertEqual(c.post('/api/v1/auth/login',json=dict(username=self.body['username'],password='wrong')).status_code,429)
    def test_validation_does_not_echo_password_or_accept_role(self):
        with TestClient(create_app()) as c:
            r=c.post('/api/v1/auth/register',json=dict(self.body,confirm_password='different-unit-test-password',role='publisher'));self.assertEqual(r.status_code,422);self.assertNotIn(self.body['password'],r.text);self.assertNotIn('different-unit-test-password',r.text)
            self.assertEqual(self.store.db.execute('SELECT count(*) FROM auth_account').fetchone()[0],0)
    def test_existing_server_token_auth_is_preserved_without_enterprise_grants_to_registration(self):
        with patch.dict(os.environ,CECEP_KNOWLEDGE_ACCESS_JSON=json.dumps({'isolated-only-token':dict(principal='configured-service',roles=['reader'],scopes=['*'],visibilities=['internal'],environments=['research'])})),TestClient(create_app()) as c:
            self.assertEqual(c.get('/api/v1/operations/catalog',headers={'x-knowledge-token':'isolated-only-token'}).status_code,200)
            c.post('/api/v1/auth/register',json=self.body)
            self.assertEqual(c.get('/api/v1/operations/catalog').status_code,403)
