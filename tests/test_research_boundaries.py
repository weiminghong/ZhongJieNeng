"""Financial boundaries tested on isolated synthetic fixtures only."""
import copy,unittest
from pydantic import ValidationError
from fastapi.testclient import TestClient
from cecep_console.api import create_app
from cecep_console import business_workflow as bw,learning as ml
from tests import test_business_workflow as workflow_fixtures
from tests.business_fixtures import research_parameters,research_scope

class ResearchBoundaryTests(unittest.TestCase):
 def setUp(self):
  self.f=workflow_fixtures.BusinessWorkflowTests();self.f.setUp();self.s=self.f.s
 def tearDown(self):self.f.tearDown()
 def test_defaults_and_agents_cannot_create_implicit_amounts(self):
  with self.assertRaises(ValidationError):bw.Parameters()
  with TestClient(create_app()) as c:
   body=dict(self.f.base,action='create_plan');body.pop('usage');body.pop('research_confirmed');body.pop('assumption_basis')
   before=self.s.db.execute("SELECT count(*) FROM ml_object WHERE kind='business_plan'").fetchone()[0]
   self.assertEqual(c.post('/api/v1/business/commands',json=body).status_code,400)
   agent=dict(action='create',task_type='research_workflow',source_key=bw.SOURCE,date='2024-02-26',actor='测试人',reason='隔离测试',key='blocked-agent',energy_assumption_confirmed=True,parameters=research_parameters())
   self.assertEqual(c.post('/api/v1/agent/task-commands',json=agent).status_code,400)
   self.assertEqual(c.get('/api/v1/workspace/scenario',params=dict(source_key=bw.SOURCE,trading_date='2024-02-26')).status_code,400)
   self.assertEqual(c.post('/api/v1/public-data/scenario',json=dict(date='2024-02-26')).status_code,400)
   self.assertEqual(self.s.db.execute("SELECT count(*) FROM ml_object WHERE kind='business_plan'").fetchone()[0],before)
 def test_missing_numeric_values_are_not_zero_and_explicit_zero_is_research(self):
  with TestClient(create_app()) as c:
   body=dict(self.f.base,action='create_plan');body['parameters']=research_parameters();body['parameters'].pop('fee_yuan_mwh')
   self.assertEqual(c.post('/api/v1/business/commands',json=body).status_code,422)
   body['parameters']=research_parameters();body['parameters'].pop('negative_power_handling')
   self.assertEqual(c.post('/api/v1/business/commands',json=body).status_code,422)
   body['parameters']=research_parameters(fee_yuan_mwh=0)
   result=c.post('/api/v1/business/commands',json=body);self.assertEqual(result.status_code,200,result.text)
   p=result.json()['plan'];self.assertFalse(p['usage_assessment']['production_eligible']);self.assertEqual(p['parameters']['fee_yuan_mwh'],0)
   self.assertEqual(self.s.db.execute('SELECT count(*) FROM business_usage_assessment WHERE object_id=?',(p['id'],)).fetchone()[0],1)
 def test_history_is_qualified_without_rewriting_and_excluded_from_default_catalog(self):
  payload,sha,parent=bw.create_plan(self.s,bw.Command(**self.f.base,action='create_plan'))
  payload.pop('research_contract_version');payload.pop('assumption_basis');oid=ml.add_object(self.s,'business_plan',payload,sha,parent);self.s.db.commit();before=copy.deepcopy(ml.get_object(self.s,oid)['payload'])
  with TestClient(create_app()) as c:
   query=dict(source_key=bw.SOURCE,trading_date='2024-02-26')
   default=c.get('/api/v1/business/catalog',params=query).json();self.assertEqual(default['plans'],[]);self.assertTrue(default['blocked'])
   study=c.get('/api/v1/business/catalog',params={**query,'usage':'research'}).json();self.assertTrue(study['plans'][0]['usage_assessment']['legacy_affected'])
   shown=c.get('/api/v1/business/plans/'+oid,params=query).json()['plan'];self.assertFalse(shown['usage_assessment']['production_eligible']);self.assertEqual(shown['estimated'],before['estimated'])
  self.assertEqual(ml.get_object(self.s,oid)['payload'],before)
 def test_explicit_parameters_and_basis_are_required_when_reusing_history(self):
  body=bw.Command(**{**self.f.base,'parameters':None},action='create_plan')
  with self.assertRaisesRegex(ValueError,'逐项'):bw.create_plan(self.s,body)
  body=bw.Command(**{**self.f.base,'assumption_basis':''},action='create_plan')
  with self.assertRaisesRegex(ValueError,'来源'):bw.create_plan(self.s,body)

 def test_legacy_plan_cannot_be_reclassified_by_settlement_confirmation(self):
  payload,sha,parent=bw.create_plan(self.s,bw.Command(**self.f.base,action='create_plan'))
  payload.pop('research_contract_version');oid=ml.add_object(self.s,'business_plan',payload,sha,parent);self.s.db.commit()
  body={**self.f.base,'action':'settle','plan_id':oid,'observation_id':'missing','key':'legacy-settle'}
  with TestClient(create_app()) as c:
   result=c.post('/api/v1/business/commands',json=body)
   self.assertEqual(result.status_code,400);self.assertIn('派生',result.json()['error'])
  self.assertNotIn('research_contract_version',ml.get_object(self.s,oid)['payload'])

if __name__=='__main__':unittest.main()
