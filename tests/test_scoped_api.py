from contextlib import closing
from pathlib import Path
from datetime import datetime,timedelta
import os,json,unittest
from unittest.mock import patch
from uuid import uuid4
from fastapi.testclient import TestClient
from cecep_console import foundation_engine as e,foundation_scheduler as jobs
from cecep_console.storage import Store
from cecep_console.api import create_app
from tests import test_scoped_workflow as fixtures

class ScopedApiTests(unittest.TestCase):
 def setUp(self):
  self.f=fixtures.ScopedWorkflowTests();self.f.setUp();root=Path(self.f.tmp.name)
  self.env=patch.dict(os.environ,CECEP_DB_PATH=str(root/'main.sqlite3'),CECEP_AUTH_REQUIRED='1',CECEP_ML_WORKER='0',CECEP_AGENT_WORKER='0',CECEP_PREDICTION_WORKER='0',CECEP_LLM_SETTINGS_PATH=str(root/'unconfigured.json'),CECEP_KNOWLEDGE_EMBED_BACKEND='');self.env.start()
  self.path=patch.object(e,'DB',self.f.db);self.path.start()
  self.model=patch('cecep_console.foundation_prediction.frozen_model',side_effect=self.f.model);self.model.start()
  self.client=TestClient(create_app());self.client.__enter__()
  self.client.post('/api/v1/auth/register',json=dict(username='scoped_test',display_name='范围验收',password='Test!Password12345',confirm_password='Test!Password12345'))
 def tearDown(self):self.client.__exit__(None,None,None);self.model.stop();self.path.stop();self.env.stop();self.f.tearDown()
 def command(self,action,**kw):
  body=dict(action=action,day='2025-11-29',cutoff_at='2025-11-28T09:00:00+08:00',reason='明确的范围与证据技术验收',key=uuid4().hex);body.update(kw)
  return self.client.post('/api/v1/simulation/commands',json=body)
 def ahead(self,day='2025-11-29'):
  cutoff=(datetime.fromisoformat(day)-timedelta(days=1)).strftime('%Y-%m-%dT09:00:00+08:00')
  queued=self.command('predict',day=day,cutoff_at=cutoff);self.assertEqual(queued.status_code,200,queued.text)
  while jobs.work_one(self.f.c,self.f.model,self.f.predict):pass
  return queued.json()
 def test_full_cutoff_queues_and_returns_real_saved_points(self):
  queued=self.ahead();self.assertEqual(len(queued['tasks']),4)
  response=self.client.get('/api/v1/simulation/context',params=dict(day='2025-11-29',cutoff_at='2025-11-28T09:00+08:00'))
  self.assertEqual(response.status_code,200,response.text);data=response.json()
  self.assertEqual(data['scope']['information_cutoff'],'2025-11-28T09:00:00+08:00')
  self.assertEqual(sum(bool(t['points']) for t in data['tasks']),4)
  self.assertTrue(all(p['actual'] is None for t in data['tasks'] for p in t['points']))
 def test_plan_evidence_contains_saved_numeric_and_rule_dtos(self):
  self.ahead();p=self.command('plan');self.assertEqual(p.status_code,200,p.text)
  detail=self.client.get('/api/v1/simulation/plans/'+p.json()['version_id']).json()
  kinds={e['kind'] for e in detail['business_evidence']};self.assertTrue({'prediction','statistic','rule_check'}<=kinds)
  self.assertTrue(detail['candidates'][0]['advice'][0]['evidence_ids'])
  self.assertEqual(detail['scope']['knowledge_mode'],'as_known')
  stat=next(e for e in detail['business_evidence'] if e['kind']=='statistic' and e['references'])
  rows=self.client.get('/api/v1/simulation/plans/'+detail['version']['id']+'/evidence/'+stat['id']+'/components')
  self.assertEqual(rows.status_code,200,rows.text);self.assertTrue(rows.json()['rows'])
 def test_replay_and_exact_full_cutoff_are_enforced(self):
  self.ahead();key=uuid4().hex;a=self.command('plan',key=key);b=self.command('plan',key=key)
  self.assertEqual(a.status_code,200,a.text);self.assertEqual(a.json(),b.json())
  detail=self.client.get('/api/v1/simulation/plans/'+a.json()['version_id']).json();point=detail['candidates'][0]['advice'][0]
  bad=self.command('revise',version_id=detail['version']['id'],cutoff_at='2025-11-29T09:00+08:00',changes=[dict(point_id=point['point_id'],reference_value=10,reason='完整日期不同')])
  self.assertEqual(bad.status_code,400)
 def test_no_future_independent_replay_is_used_as_revision(self):
  self.ahead()
  response=self.client.get('/api/v1/simulation/context',params=dict(day='2025-11-29',cutoff_at='2025-11-29T12:00+08:00')).json()
  intraday=[t for t in response['tasks'] if t['intraday']]
  self.assertTrue(all(not t['points'] and t['execution_method']=='needs_revision' for t in intraday))
  self.assertTrue(all(t['baseline']['selected'] for t in intraday))
 def test_revision_diagnostics_keep_unobserved_new_points_out_of_baseline_error(self):
  self.ahead();self.command('predict',cutoff_at='2025-11-29T12:00:00+08:00')
  while jobs.work_one(self.f.c,self.f.model,self.f.predict):pass
  d=self.client.get('/api/v1/simulation/context',params=dict(day='2025-11-29',cutoff_at='2025-11-29T12:00:00+08:00')).json()
  t=next(t for t in d['tasks'] if t['id']=='pv_intraday_reference')
  self.assertEqual(t['evaluation']['fresh']['points'],1);self.assertEqual(t['evaluation']['fresh']['paired'],0);self.assertIsNone(t['evaluation']['fresh']['mae']);self.assertEqual(t['evaluation']['baseline']['paired'],44)
 def test_saved_price_comparison_and_fixed_review_evaluations(self):
  self.ahead();clock='2025-11-29T12:00:00+08:00';self.command('predict',cutoff_at=clock)
  while jobs.work_one(self.f.c,self.f.model,self.f.predict):pass
  p=self.command('plan',cutoff_at=clock).json();d=self.client.get('/api/v1/simulation/plans/'+p['version_id']).json()
  self.assertEqual(d['candidates'][0]['price_comparison']['complete_hours'],12)
  self.assertTrue(any(e['title']=='价格与价差模型对照' for e in d['business_evidence']))
  self.assertTrue(any('区域光伏日前预测' in e['title'] for e in d['business_evidence'] if e['kind']=='statistic'))
  a=self.command('archive',cutoff_at=clock,version_id=p['version_id'],candidate_id=p['candidate_id']).json();self.command('review',cutoff_at=clock,archive_id=a['archive_id'])
  reviewed=self.client.get('/api/v1/simulation/plans/'+p['version_id']).json();evaluation=reviewed['reviews'][0]['evaluations']['pv_intraday_reference']
  self.assertEqual(evaluation['fresh']['paired'],1);self.assertEqual(evaluation['baseline']['paired'],47)
  self.f.c.execute('UPDATE plant_market SET pv_actual=-999999');self.f.c.commit()
  reread=self.client.get('/api/v1/simulation/plans/'+p['version_id']).json();self.assertEqual(evaluation,reread['reviews'][0]['evaluations']['pv_intraday_reference'])
 def test_clock_only_legacy_route_cannot_modify_full_scope_objects(self):
  self.ahead();p=self.command('plan').json()
  d=self.client.get('/api/v1/simulation/plans/'+p['version_id']).json();point=d['candidates'][0]['advice'][0]
  for action,extra in [('revise',dict(changes=[dict(point_id=point['point_id'],reference_value=10,reason='旧钟点请求')])),('archive',dict(candidate_id=p['candidate_id']))]:
   bad=self.client.post('/api/v1/simulation/commands',json=dict(action=action,day='2025-11-29',until='09:00',version_id=p['version_id'],key=uuid4().hex,reason='只给钟点不能操作完整时点方案',**extra))
   self.assertEqual(bad.status_code,400,bad.text)
  self.assertEqual(self.f.c.execute('SELECT count(*) FROM human_action').fetchone()[0],0)
 def reviewed_case(self,conditions=''):
  self.ahead();p=self.command('plan').json()
  detail=self.client.get('/api/v1/simulation/plans/'+p['version_id']).json();point=detail['candidates'][0]['advice'][0]
  revised=self.command('revise',version_id=p['version_id'],changes=[dict(point_id=point['point_id'],reference_value=point['prediction']+1,reason='共同样本修改对照')]);self.assertEqual(revised.status_code,200,revised.text)
  p=revised.json();a=self.command('archive',version_id=p['version_id'],candidate_id=p['candidate_id']);self.assertEqual(a.status_code,200,a.text)
  review=self.command('review',archive_id=a.json()['archive_id']);self.assertEqual(review.status_code,200,review.text)
  confirmed=self.command('confirm_review',review_id=review.json()['review_id'],case_kind='counterexample',text='本次修改不构成改善证据',case_conditions=conditions);self.assertEqual(confirmed.status_code,200,confirmed.text)
  return p,review.json(),confirmed.json()
 def test_duplicate_confirmation_is_controlled_and_shared_samples_are_saved(self):
  p,review,case=self.reviewed_case()
  before=self.f.c.execute('SELECT count(*) FROM human_action').fetchone()[0]
  repeat=self.command('confirm_review',review_id=review['review_id'],case_kind='counterexample',text='本次修改不构成改善证据');self.assertEqual(repeat.status_code,200,repeat.text);self.assertEqual(repeat.json()['case_id'],case['case_id'])
  self.assertEqual(self.f.c.execute('SELECT count(*) FROM human_action').fetchone()[0],before)
  changed=self.command('confirm_review',review_id=review['review_id'],case_kind='supported',text='改为另一意见');self.assertEqual(changed.status_code,400)
  detail=self.client.get('/api/v1/simulation/plans/'+p['version_id']).json();tasks=detail['reviews'][0]['result']['tasks']
  self.assertEqual(sum(t['modified_paired'] for t in tasks.values()),1)
  self.assertTrue(all(t['n']==t['expected'] for t in tasks.values()))
 def test_strict_known_time_excludes_later_case_and_retrospective_marks_it(self):
  _,_,case=self.reviewed_case();self.ahead('2025-11-30')
  args=dict(day='2025-11-30',cutoff_at='2025-11-29T09:00+08:00')
  strict=self.command('plan',**args);self.assertEqual(strict.status_code,200,strict.text)
  d=self.client.get('/api/v1/simulation/plans/'+strict.json()['version_id']).json()
  self.assertTrue(d['experience_retrievals']);self.assertTrue(all(e['disposition']=='excluded' for e in d['experience_retrievals']))
  retrospective=self.command('plan',knowledge_mode='retrospective_learning',**args);self.assertEqual(retrospective.status_code,200,retrospective.text)
  d=self.client.get('/api/v1/simulation/plans/'+retrospective.json()['version_id']).json()
  self.assertTrue(any(e['disposition']=='used' for e in d['experience_retrievals']))
  self.assertEqual(d['scope']['knowledge_mode'],'retrospective_learning')
  self.assertTrue(any(e['kind']=='experience' and e['category']=='事后总结经验' for e in d['business_evidence']))
 def test_malformed_revision_rolls_back_and_does_not_lock_the_operation(self):
  self.ahead();p=self.command('plan').json();detail=self.client.get('/api/v1/simulation/plans/'+p['version_id']).json();point=detail['candidates'][0]['advice'][0]
  before=self.f.c.execute('SELECT count(*) FROM plan_version').fetchone()[0]
  bad=self.command('revise',version_id=p['version_id'],changes=[dict(point_id=point['point_id'],reference_value=None,reason='非法参考值')]);self.assertEqual(bad.status_code,400)
  self.assertEqual(self.f.c.execute('SELECT count(*) FROM plan_version').fetchone()[0],before)
 def test_automatic_target_keeps_full_cutoff(self):
  r=self.command('configure_automatic',follow_latest=True);self.assertEqual(r.status_code,200,r.text)
  row=self.f.c.execute('SELECT * FROM automation_scope ORDER BY rowid DESC LIMIT 1').fetchone();self.assertEqual(row['information_cutoff'],'2025-11-28T09:00:00+08:00');self.assertEqual(row['follow_latest'],1)
 def test_readonly_identity_can_read_but_cannot_enqueue_or_confirm(self):
  with patch.dict(os.environ,CECEP_KNOWLEDGE_ACCESS_JSON='{}'):
   response=self.client.get('/api/v1/simulation/context',params=dict(day='2025-11-29',cutoff_at='2025-11-28T09:00+08:00'))
   self.assertEqual(response.status_code,200,response.text);self.assertFalse(response.json()['capabilities']['edit'])
   self.assertEqual(self.command('predict').status_code,403)
  self.assertEqual(self.f.c.execute('SELECT count(*) FROM runtime_task').fetchone()[0],0)
 def test_business_history_has_readable_actor_and_fixed_pairing(self):
  plan,review,_=self.reviewed_case('仅核对当前归档窗口，不推广到其他场站')
  d=self.client.get('/api/v1/simulation/plans/'+plan['version_id']).json()
  self.assertEqual([h['action'] for h in d['history']],['人工另存','确认归档','确认复盘意见'])
  self.assertTrue(all(h['actor_name']=='范围验收' and h['created_at'] for h in d['history']))
  self.assertEqual(d['reviews'][0]['cases'][0]['conditions'],'仅核对当前归档窗口，不推广到其他场站')
  self.assertTrue(d['reviews'][0]['pairing']);self.assertTrue(d['reviews'][0]['cases'][0]['actor_name'])
  self.assertTrue(all(p['paired']==p['total'] for p in d['reviews'][0]['pairing']))
 def test_model_selected_assertions_persist_exact_support_and_mode(self):
  from cecep_console import foundation_analysis as analysis
  from cecep_console.model_settings import ModelSettings
  import io
  self.ahead()
  def transport(req,timeout):
   request=json.loads(json.loads(req.data)['messages'][1]['content']);claims=request['claims'];index=next(i for i,c in enumerate(claims) if c['point_id'])
   response=dict(summary_claim_indices=[index],advice=[dict(point_id=claims[index]['point_id'],action='review',claim_indices=[index])])
   return io.BytesIO(json.dumps(dict(choices=[dict(message=dict(content=json.dumps(response)))])).encode())
  with patch.object(analysis,'load_settings',return_value=ModelSettings(enabled=True,base_url='https://example.test',model='existing',api_key='test-only')),patch.object(analysis,'provider_open',side_effect=transport):
   response=self.command('plan');self.assertEqual(response.status_code,200,response.text)
  d=self.client.get('/api/v1/simulation/plans/'+response.json()['version_id']).json()
  self.assertEqual(d['agent']['mode'],'llm_assisted');self.assertEqual(d['agent']['protocol'],analysis.PROTOCOL)
  self.assertEqual(len(d['agent']['selected_claims']),1)
  claim=d['agent']['selected_claims'][0];self.assertTrue(claim['evidence_ids'])
  chosen=[p for p in d['candidates'][0]['advice'] if p['support_kind']=='selected_support'];self.assertEqual(len(chosen),1)
  self.assertEqual(chosen[0]['reason'],claim['text'])
  self.assertTrue(set(claim['evidence_ids'])<=set(chosen[0]['evidence_ids']))
  for p in d['candidates'][0]['advice']:
   if p['point_id']!=chosen[0]['point_id']:self.assertFalse(set(claim['evidence_ids'])&set(p['evidence_ids']))
 def test_input_lineage_reconstructs_saved_value_and_refuses_changed_components(self):
  self.ahead();context=self.client.get('/api/v1/simulation/context',params=dict(day='2025-11-29',cutoff_at='2025-11-28T09:00+08:00')).json()
  task=next(t for t in context['tasks'] if t['id']=='pv_day_ahead_reference')
  args=dict(day='2025-11-29',cutoff_at='2025-11-28T09:00+08:00',task_id=task['id'],run_id=task['run_id'],slot=48,position=1)
  r=self.client.get('/api/v1/simulation/input-lineage',params=args);self.assertEqual(r.status_code,200,r.text);data=r.json();self.assertTrue(data['verified']);self.assertEqual(data['input_value'],2648);self.assertEqual(data['rows'][0]['value'],'2648')
  self.assertEqual(data['components'][0]['day'],'2025-11-27');self.assertEqual(data['components'][0]['value'],2648)
  mean=self.client.get('/api/v1/simulation/input-lineage',params=dict(args,position=4)).json()
  self.assertEqual(len(mean['components']),96);self.assertAlmostEqual(mean['input_value'],sum(p['value'] for p in mean['components'])/96)
  with self.f.c:self.f.c.execute("UPDATE plant_market SET pv_actual=999999 WHERE interval_id=(SELECT id FROM standard_interval WHERE trading_date='2025-11-27' AND slot=48)")
  changed=self.client.get('/api/v1/simulation/input-lineage',params=args).json();self.assertFalse(changed['verified']);self.assertFalse(changed['rows'])
 def test_later_revision_does_not_replace_earlier_cutoff_or_calendar(self):
  self.ahead()
  for clock in ('12:00','13:00'):
   result=self.command('predict',cutoff_at='2025-11-29T'+clock+'+08:00',task_ids=['pv_intraday_reference']);self.assertEqual(result.status_code,200,result.text)
   while jobs.work_one(self.f.c,self.f.model,self.f.predict):pass
  args=dict(day='2025-11-29',cutoff_at='2025-11-29T12:00+08:00')
  current=self.client.get('/api/v1/simulation/context',params=args).json();task=next(t for t in current['tasks'] if t['id']=='pv_intraday_reference')
  self.assertTrue(task['points']);self.assertTrue(all(p['logical_cutoff']=='2025-11-29T12:00:00+08:00' for p in task['points']))
  cal=self.client.get('/api/v1/simulation/calendar',params=dict(args,month='2025-11',task_id=task['id'])).json();day=next(d for d in cal['days'] if d['day']=='2025-11-29')
  self.assertEqual(day['mae'],task['mae']);self.assertEqual(day['paired'],task['paired'])
