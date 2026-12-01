"""Automatic inference uses isolated fixtures and does not train or unseal."""
import unittest
import csv
from datetime import date,timedelta
from cecep_console import public_data
from cecep_console import automatic_prediction as auto,learning as ml
from tests import test_learning as fixtures
class AutomaticPredictionTests(unittest.TestCase):
 def setUp(self):
  self.f=fixtures.LearningTests();self.f.setUp();self.s=self.f.store
 def tearDown(self):self.f.tearDown()
 def test_empty_models_report_all_tasks_and_do_not_train(self):
  r=auto.tick(self.s);self.assertEqual(len(r['tasks']),6);self.assertTrue(all(t['state']=='blocked' for t in r['tasks']));self.assertEqual(self.s.db.execute('SELECT count(*) FROM ml_job').fetchone()[0],0)
 def test_existing_weights_execute_once_and_reuse_without_training(self):
  _,ids=self.f.trained();model=ml.get_object(self.s,ids[0]);jobs=self.s.db.execute('SELECT count(*) FROM ml_job').fetchone()[0]
  # The fixture ends inside a sealed window: automatic work must initially block.
  blocked=auto.tick(self.s);self.assertTrue(all(t['state']=='blocked' for t in blocked['tasks']))
  with self.f.csv.open(encoding='utf-8',newline='') as stream:
   reader=csv.DictReader(stream);columns=reader.fieldnames;rows=list(reader)
  last=max(row['日期'] for row in rows);next_day=(date.fromisoformat(last)+timedelta(days=1)).isoformat()
  added=[{**row,'日期':next_day} for row in rows if row['日期']==last]
  with self.f.csv.open('w',encoding='utf-8',newline='') as stream:
   writer=csv.DictWriter(stream,fieldnames=columns);writer.writeheader();writer.writerows(rows+added)
  public_data._load.cache_clear()
  first=auto.tick(self.s);ready=[t for t in first['tasks'] if t['state']=='ready'];self.assertTrue(ready,first)
  count=self.s.db.execute("SELECT count(*) FROM ml_object WHERE kind='prediction'").fetchone()[0]
  second=auto.tick(self.s);self.assertEqual(self.s.db.execute("SELECT count(*) FROM ml_object WHERE kind='prediction'").fetchone()[0],count)
  self.assertEqual(self.s.db.execute('SELECT count(*) FROM ml_job').fetchone()[0],jobs)
  self.assertTrue(all(t['action']=='reused' for t in second['tasks'] if t['state']=='ready'))
  for t in ready:self.assertEqual(len(ml.get_object(self.s,t['record_id'])['payload']['points']),t['expected_points'])
