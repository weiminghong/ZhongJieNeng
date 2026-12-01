import unittest
from fastapi.testclient import TestClient
from cecep_console.api import create_app
from cecep_console import learning as ml
from tests import test_learning as fixtures
class InputFactorTests(unittest.TestCase):
 def setUp(self):
  self.f=fixtures.LearningTests();self.f.setUp();self.s=self.f.store;_,ids=self.f.trained();self.model=ids[0];self.pred=ml.prediction(self.s,self.model,'2024-02-26')
 def tearDown(self):self.f.tearDown()
 def test_saved_input_verified_and_weather_is_not_invented(self):
  with TestClient(create_app()) as client:
   q=dict(model_id=self.model,record_id=self.pred['id'],trading_date='2024-02-26')
   r=client.get('/api/v1/workspace/model-input-contract',params=q);self.assertEqual(r.status_code,200,r.text);d=r.json()
   self.assertTrue(d['saved_input_verified']);self.assertFalse(d['weather']['available']);self.assertFalse(d['weather']['used_by_model']);self.assertEqual(sum(g['count'] for g in d['factor_groups']),d['feature_count'])
   self.assertEqual(client.get('/api/v1/workspace/model-input-contract',params={**q,'trading_date':'2024-02-27'}).status_code,400)
