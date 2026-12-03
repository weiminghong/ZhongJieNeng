"""The input page joins the original business contracts, without a second UI flow."""
from contextlib import closing
import json
from uuid import uuid4
from unittest.mock import patch
from tests.test_replay_api import ReplayApiTests
from cecep_console import replay_runtime as replay,foundation_engine as e


class ReplayWorkbenchTests(ReplayApiTests):
 def url(self,sid,path):return '/api/v1/replay/sessions/'+sid+'/workbench/'+path
 def read(self,sid,path,at='2025-11-28T09:00:00+08:00',**extra):
  return self.client.get(self.url(sid,path),params=dict(dict(day='2025-11-29',cutoff_at=at),**extra))
 def business(self,sid,action,at='2025-11-28T09:00:00+08:00',**extra):
  return self.client.post(self.url(sid,'commands'),json=dict(action=action,day='2025-11-29',cutoff_at=at,key=uuid4().hex,reason='同一业务流程的模拟输入核对',**extra))
 def test_primary_contracts_read_only_current_session_and_arrived_inputs(self):
  sid=self.create()
  catalog=self.client.get(self.url(sid,'catalog')).json();self.assertEqual(catalog['dates'],['2025-11-29'])
  result=self.read(sid,'context');self.assertEqual(result.status_code,200,result.text)
  data=result.json();self.assertEqual(len([t for t in data['tasks'] if not t['intraday'] and len(t['points'])==t['expected']]),4)
  self.assertTrue(all(p['actual'] is None for t in data['tasks'] for p in t['points']))
  source=self.read(sid,'source');self.assertEqual(source.status_code,200,source.text)
  self.assertEqual(source.json()['visible_rows'],0);self.assertEqual(len(source.json()['rows']),96)
  pv=next(t for t in data['tasks'] if t['id']=='pv_day_ahead_reference')
  p=self.read(sid,'point',task_id=pv['id'],slot=48,run_id=pv['run_id']);self.assertEqual(p.status_code,200,p.text)
  self.assertTrue(all(v['actual'] is None for v in p.json()['fields']))
  self.assertEqual(self.read(sid,'context',at='2025-11-29T12:00:00+08:00').status_code,400)
  self.assertEqual(self.read(sid,'context',day='2025-11-30').status_code,400)
  self.assertEqual(self.read(sid,'context',batch_id='another-source').status_code,400)
  # No raw/model/business rows were added to the ordinary foundation.
  self.assertEqual(self.c.execute('SELECT count(*) FROM forecast_run').fetchone()[0],0)
 def test_injected_value_and_saved_lineage_survive_later_same_time_input(self):
  sid=self.create();at='2025-11-29T12:00:00+08:00'
  self.command(sid,'advance',minutes=1440);self.command(sid,'advance',minutes=180)
  self.assertEqual(self.command(sid,'inject',day='2025-11-29',slot=43,field='pv_actual',value=0,arrival=at,reason='模拟零值').status_code,200)
  ctx=self.read(sid,'context',at).json();task=next(t for t in ctx['tasks'] if t['id']=='pv_intraday_reference');rid=task['run_id']
  source=self.read(sid,'source',at).json();row=source['rows'][43]
  self.assertEqual(row['values']['pv_actual'],0);self.assertNotEqual(row['original_values']['pv_actual'],0);self.assertIsNone(row['source_line']);self.assertEqual(row['source_mode'],'synthetic')
  point=self.read(sid,'point',at,task_id=task['id'],slot=48,run_id=rid).json()
  feature=next(f for f in point['inputs']['features'] if f['group']=='近期可见观测')
  before=self.read(sid,'input-lineage',at,task_id=task['id'],slot=48,run_id=rid,position=feature['position']);self.assertEqual(before.status_code,200,before.text);self.assertTrue(before.json()['verified'])
  self.assertTrue(any(r['value']==0 and r['source_line'] is None for r in before.json()['rows']))
  self.command(sid,'inject',day='2025-11-29',slot=43,field='pv_actual',value=55,arrival=at,reason='后续模拟值')
  after=self.read(sid,'input-lineage',at,task_id=task['id'],slot=48,run_id=rid,position=feature['position'])
  self.assertEqual(before.json(),after.json())
  updated=self.read(sid,'context',at).json();self.assertNotEqual(next(t for t in updated['tasks'] if t['id']==task['id'])['run_id'],rid)
  self.assertEqual(self.read(sid,'point',at,task_id=task['id'],slot=43,run_id=rid).json()['point']['actual'],55)
  # A request for post-observation display still cannot disclose unreleased data.
  historical=self.read(sid,'context',at,view_mode='historical').json()
  self.assertTrue(all(p['actual'] is None for t in historical['tasks'] for p in t['points'] if p['slot']>=44))
 def test_original_plan_revision_archive_review_contract_uses_private_objects(self):
  sid=self.create()
  with patch.object(e,'llm_analysis',return_value=('deterministic_tools_only',{},dict(status='not_configured',summary='工具核对',advice=[]))):
   created=self.business(sid,'plan');self.assertEqual(created.status_code,200,created.text)
  vid=created.json()['version_id'];detail=self.client.get(self.url(sid,'plans/'+vid));self.assertEqual(detail.status_code,200,detail.text)
  d=detail.json();point=d['candidates'][0]['advice'][0]
  changed=self.business(sid,'revise',version_id=vid,changes=[dict(point_id=point['point_id'],reference_value=0,reason='模拟人工参考')]);self.assertEqual(changed.status_code,200,changed.text)
  changed=changed.json();archived=self.business(sid,'archive',version_id=changed['version_id'],candidate_id=changed['candidate_id']);self.assertEqual(archived.status_code,200,archived.text)
  self.assertEqual(self.business(sid,'revise',version_id=changed['version_id'],changes=[dict(point_id=point['point_id'],reference_value=2,reason='归档后禁止改')]).status_code,400)
  self.command(sid,'advance',minutes=1440);self.command(sid,'advance',minutes=1440)
  reviewed=self.business(sid,'review',archive_id=archived.json()['archive_id']);self.assertEqual(reviewed.status_code,200,reviewed.text)
  confirmed=self.business(sid,'confirm_review',review_id=reviewed.json()['review_id'],text='仅本次共同样本，不能推断普遍效果',case_kind='uncertain',case_conditions='同来源与同窗口');self.assertEqual(confirmed.status_code,200,confirmed.text)
  d=self.client.get(self.url(sid,'plans/'+changed['version_id'])).json();self.assertTrue(d['reviews'][0]['cases']);self.assertTrue(d['reviews'][0]['points'])
  self.assertEqual(self.c.execute('SELECT count(*) FROM human_action').fetchone()[0],0)
  self.assertEqual(self.c.execute('SELECT count(*) FROM analysis_plan').fetchone()[0],0)
  other=self.create();self.assertEqual(self.client.get(self.url(other,'plans/'+vid)).status_code,400)
  self.assertEqual(self.client.get('/api/v1/simulation/plans/'+vid).status_code,400)
 def test_primary_commands_obey_owner_paused_clock_and_source(self):
  sid=self.create();self.command(sid,'play')
  self.assertEqual(self.business(sid,'plan').status_code,400);self.command(sid,'pause')
  self.assertEqual(self.business(sid,'configure_automatic').status_code,400)
  self.assertEqual(self.business(sid,'plan',at='2025-11-28T08:00:00+08:00').status_code,400)
  self.assertEqual(self.business(sid,'plan',batch_id='another').status_code,400)
  self.client.cookies.clear();self.assertEqual(self.read(sid,'context').status_code,401)
  self.client.post('/api/v1/auth/register',json=dict(username='unrelated_owner',display_name='另一身份',password='Test!Password12345',confirm_password='Test!Password12345'))
  self.assertEqual(self.read(sid,'context').status_code,403)
