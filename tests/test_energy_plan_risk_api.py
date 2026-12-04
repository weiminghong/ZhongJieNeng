"""Authenticated risk handling in disposable software databases only."""
import os
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from cecep_console import energy_api
from cecep_console.energy_store import opened
from cecep_console.knowledge_core import Access
from tests import test_energy_workflow as fixtures


class PlanRiskAPITests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.EnergyFlow();self.f.setUp();self.pid=self.f.plan()
        p=self.f.details(self.pid);report=p['analysis']['adopted_risk'];warning=report['warnings'][0]
        self.payload={k:self.f.body[k] for k in ('source_id','day','cutoff','mode')}
        self.payload.update(risk_key=warning['key'],risk_digest=report['reference_digest'],
            state='needs_review',reason='显式软件场景待业务复核',confirmed=True)
        self.env=patch.dict(os.environ,{'CECEP_DB_PATH':str(self.f.root/'auth.sqlite3'),
            'CECEP_AUTH_REQUIRED':'1','CECEP_ENERGY_DB_PATH':str(self.f.db),
            'CECEP_ENERGY_KNOWLEDGE_DB_PATH':str(self.f.root/'knowledge.sqlite3'),'CECEP_KNOWLEDGE_ACCESS_JSON':''})
        self.env.start();self.client=TestClient(energy_api.create_app(self.f.db,start_worker=False));self.client.__enter__()

    def tearDown(self):
        self.client.__exit__(None,None,None);self.env.stop();self.f.tearDown()

    def login(self):
        response=self.client.post('/api/v1/auth/register',json={'username':'risk_fixture',
            'display_name':'隔离风险核对','password':'software-only-risk-pass-42','confirm_password':'software-only-risk-pass-42'})
        self.assertEqual(response.status_code,200)

    def post(self,payload=None,**kwargs):
        return self.client.post('/api/v1/energy/plans/'+self.pid+'/risk-actions',
            json={'key':'software-risk-handling','payload':payload or self.payload},**kwargs)

    def test_authenticated_idempotent_handling_preserves_trigger_and_snapshot(self):
        self.assertIn(self.post().status_code,(401,403));self.login()
        before=self.f.details(self.pid)
        self.assertEqual(self.post().status_code,200)
        self.assertEqual(self.post().status_code,200)
        self.assertEqual(self.f.details(self.pid)['analysis'],before['analysis'])
        response=self.client.get('/api/v1/energy/plans/'+self.pid+'/risk-actions')
        self.assertEqual(response.status_code,200);self.assertEqual(response.json()['total'],1)
        self.assertEqual(response.json()['items'][0]['state_name'],'待复核')
        self.assertNotIn('risk_key',response.json()['items'][0])
        with opened(self.f.db) as c:
            actor=c.execute("SELECT actor FROM energy_action WHERE kind='adopted_plan_risk_handled_v1'").fetchone()[0]
            self.assertTrue(actor.startswith('local:'))

    def test_bad_scope_nested_states_and_manual_resolution_are_rejected(self):
        self.login()
        for changed in ({'source_id':'foreign'},{'risk_digest':'wrong'},{'risk_key':'foreign'},
                        {'state':[]},{'state':'resolved'},{'confirmed':False},{'actor':'forged'}):
            response=self.post({**self.payload,**changed})
            self.assertEqual(response.status_code,422,response.text)
        with opened(self.f.db) as c:
            self.assertEqual(c.execute("SELECT count(*) FROM energy_action WHERE kind='adopted_plan_risk_handled_v1'").fetchone()[0],0)

    def test_origin_and_reader_cannot_record_human_actions(self):
        self.login()
        self.assertEqual(self.post(headers={'Origin':'https://foreign.invalid'}).status_code,403)
        with patch.object(energy_api,'access_from_request',return_value=Access(principal='reader',roles=('reader',))):
            self.assertEqual(self.post().status_code,403)


if __name__=='__main__':unittest.main()
