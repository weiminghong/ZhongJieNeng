"""Existing external-provider acceptance on the named isolated GB10 databases only."""
from pathlib import Path
from contextlib import closing
from uuid import uuid4
import os,json,secrets,time

ROOT=Path('/home/priv/ZhongJieNeng').resolve()
QA=Path(os.environ['CECEP_SCOPED_ACCEPTANCE_ROOT']).resolve()
assert QA.is_relative_to(ROOT/'runtime/acceptance')
assert Path(os.environ['CECEP_FOUNDATION_DB']).resolve()==QA/'foundation.sqlite3'
assert Path(os.environ['CECEP_DB_PATH']).resolve()==QA/'main.sqlite3'
assert all(os.environ.get(k)=='0' for k in ['CECEP_ML_WORKER','CECEP_AGENT_WORKER','CECEP_PREDICTION_WORKER'])

from fastapi.testclient import TestClient
from cecep_console.api import create_app
from cecep_console import foundation_engine as e,foundation_analysis as analysis,foundation_scheduler as jobs
from cecep_console.model_settings import load_settings,test_connection

report=dict(environment='isolated_server_copy',production_user_actions=False,checks=[],calls=[],configuration=dict(ready=load_settings().ready,model=load_settings().model))
def record():
 (QA/'external-llm-acceptance.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))

try:
 report['connection']=test_connection();assert report['connection']['evidence_contract_passed'];record()
 with TestClient(create_app()) as client,closing(e.connect(e.DB)) as c:
  password=secrets.token_urlsafe(32)
  r=client.post('/api/v1/auth/register',json=dict(username='llm_qa_'+uuid4().hex[:12],display_name='外部模型隔离验收',password=password,confirm_password=password));assert r.status_code==200
  def command(action,day='2025-11-29',cutoff_at='2025-11-29T12:00:00+08:00',mode='retrospective_learning',**kwargs):
   r=client.post('/api/v1/simulation/commands',json=dict(action=action,day=day,cutoff_at=cutoff_at,knowledge_mode=mode,reason='已有资料与真实外部模型隔离验收，不是正式用户确认',key=uuid4().hex,**kwargs))
   assert r.status_code==200,(action,r.status_code)
   return r.json()
  def plan(**kwargs):
   start=time.perf_counter();result=command('plan',**kwargs)
   d=client.get('/api/v1/simulation/plans/'+result['version_id']);assert d.status_code==200;d=d.json()
   agent=c.execute('SELECT x.* FROM plan_version v JOIN agent_execution x ON x.id=v.agent_id WHERE v.id=?',(result['version_id'],)).fetchone()
   request=json.loads(agent['request_json']);out=json.loads(agent['result_json'])
   row=dict(version=result['version_id'],mode=result['mode'],status=result['provider_status'],seconds=round(time.perf_counter()-start,2),rag_clauses=len(request.get('clauses',[])),experience_candidates=len(request['background_facts'].get('historical_experiences',[])),validation=out.get('validation_detail') or out.get('validation_code'))
   report['calls'].append(row);record()
   assert result['mode']=='llm_assisted' and result['provider_status']=='succeeded',row
   claims={x['key']:x for x in request['claims']}
   assert out['summary']=='\n'.join(claims[k]['text'] for k in out['summary_claim_keys'])
   for advice in out['advice']:
    assert advice['reason']==' '.join(claims[k]['text'] for k in advice['claim_keys'])
    saved=next(a for a in d['candidates'][0]['advice'] if a['point_id']==advice['point_id']);assert saved['reason']==advice['reason'] and saved['support_kind']=='selected_support'
    actual_keys={ev.get('claim_key') for ev in d['business_evidence'] if ev['id'] in saved['evidence_ids'] and ev.get('claim_key')}
    assert actual_keys==set(advice['claim_keys'])
   for summary in d['agent']['selected_claims']:
    assert summary['evidence_ids'] and all(any(ev['id']==eid for ev in d['business_evidence']) for eid in summary['evidence_ids'])
   row.update(validated_advice=len(out['advice']),validated_summary=len(out['summary_claim_keys']),selected_policy=sum(claims[k]['support']['kind']=='clause' for k in out['selected_claim_keys']),selected_case=sum(claims[k]['support']['kind']=='case' for k in out['selected_claim_keys']))
   report['checks'].append('provider_selection_and_saved_primary_evidence_exact');record();return result,d,request,out
  result,d,request,out=plan()
  assert len(request['clauses'])>0
  assert all(request['scope'].get(k) for k in ['batch_id','target_date','information_cutoff','knowledge_cutoff','knowledge_mode'])
  for p in request['predictions']:
   if p['value_origin']=='unsupported_baseline':assert p['generated_value'] is None and p['prediction']==p['baseline_value']
  assert any(ev['kind']=='rule_check' and ev['result']=='缺少输入依据' for ev in d['business_evidence'])
  assert all(ev.get('citation') for ev in d['business_evidence'] if ev['kind']=='clause')
  originals=set()
  for ev in d['business_evidence']:
   if ev['kind']!='clause':continue
   clause_id=ev['citation'].get('clause_id') or ev['citation'].get('id')
   original=client.get('/api/v1/knowledge/clauses/'+clause_id);assert original.status_code==200
   clause=original.json()['clause'];assert clause['text']==ev['text']
   if clause['version_id'] not in originals:
    artifact=client.get('/api/v1/knowledge/versions/'+clause['version_id']+'/original');assert artifact.status_code==200 and artifact.content
    originals.add(clause['version_id'])
  report['original_documents_opened']=len(originals)
  report['checks'].append('actual_rag_originals_cutoff_origins_and_missing_rules');record()
  chosen=next(a for a in d['candidates'][0]['advice'] if a['support_kind']=='selected_support')
  change=command('revise',version_id=result['version_id'],changes=[dict(point_id=chosen['point_id'],reference_value=chosen['prediction']+1,reason='隔离验收仅改一个参考值并保留模型原值')])
  archived=command('archive',version_id=change['version_id'],candidate_id=change['candidate_id']);review=command('review',archive_id=archived['archive_id'])
  case=command('confirm_review',review_id=review['review_id'],case_kind='uncertain',text='隔离对照仅检验共同样本，单点调整不能证明普遍收益或预测精度改善')
  next_args=dict(day='2025-11-30',cutoff_at='2025-11-29T09:00:00+08:00')
  command('predict',**next_args)
  while (done:=jobs.work_one(c)) is not None:assert done['state']=='succeeded',done['state']
  _,strict,strict_request,_=plan(**next_args,mode='as_known')
  assert not strict_request['background_facts']['historical_experiences'];assert all(r['disposition']=='excluded' for r in strict['experience_retrievals'])
  _,retro,retro_request,retro_out=plan(**next_args)
  assert retro_request['background_facts']['historical_experiences']
  used=[r for r in retro['experience_retrievals'] if r['disposition']=='used'];excluded=[r for r in retro['experience_retrievals'] if r['disposition']=='excluded']
  report['experience']=dict(used=len(used),excluded=len(excluded),selected_case_claims=report['calls'][-1]['selected_case'],strict_candidates=0)
  assert bool(used)==bool(report['calls'][-1]['selected_case'])
  report['checks'].append('llm_plan_manual_version_archive_review_strict_and_retrospective_case_selection')
  assert not c.execute('PRAGMA foreign_key_check').fetchall()
 report['status']='passed';record();print(json.dumps(report,ensure_ascii=False))
except BaseException as exc:
 report['status']='failed';report['failure_type']=type(exc).__name__;record();print(json.dumps(report,ensure_ascii=False));raise
