"""Server-only acceptance against the named isolated two-database clone; never production."""
import urllib.request,http.cookiejar,json,secrets,sqlite3
from uuid import uuid4
from pathlib import Path
root=Path.cwd();qa=root/'runtime/acceptance/simulation-product-20261202'
assert (qa/'foundation.sqlite3').is_file() and (qa/'acceptance.sqlite3').is_file(), 'An isolated two-database acceptance copy is required'
jar=http.cookiejar.CookieJar();op=urllib.request.build_opener(urllib.request.ProxyHandler({}),urllib.request.HTTPCookieProcessor(jar))
def api(path,body=None):
 req=urllib.request.Request('http://127.0.0.1:18503'+path,data=json.dumps(body).encode() if body is not None else None,headers={'Content-Type':'application/json'})
 try:
  with op.open(req,timeout=180) as r:return json.load(r)
 except urllib.error.HTTPError as e:raise RuntimeError(str(e.code)+' '+e.read().decode()[:600]) from None
pwd=secrets.token_urlsafe(24);name='simulation_qa_'+uuid4().hex[:10]
api('/api/v1/auth/register',dict(username=name,display_name='模拟电厂流程验收',password=pwd,confirm_password=pwd))
def command(action,day='2025-11-29',**extra):return api('/api/v1/simulation/commands',dict(action=action,day=day,until='12:00',reason='隔离副本技术验收，不是用户正式业务确认',key=uuid4().hex,**extra))
checks=[]
c=api('/api/v1/simulation/context?day=2025-11-29&until=12:00');assert len(c['tasks'])==6;checks.append('foundation_context_six_tasks')
assert all(p['logical_cutoff']<='2025-11-29T12:00:00+08:00' for t in c['tasks'] for p in t['points']);checks.append('prediction_cutoff')
r=command('plan');v=api('/api/v1/simulation/plans/'+r['version_id']);assert v['candidates'][0]['advice'];checks.append('plan_existing_data')
p=v['candidates'][0]['advice'][0];new=command('revise',version_id=r['version_id'],changes=[dict(point_id=p['point_id'],reference_value=p['prediction']+1,reason='隔离验收人工参考差值')]);v2=api('/api/v1/simulation/plans/'+new['version_id']);changed=next(x for x in v2['candidates'][0]['advice'] if x['point_id']==p['point_id']);assert changed['prediction']==p['prediction'] and changed['delta']==1;checks.append('human_version_delta')
a=command('archive',version_id=new['version_id'],candidate_id=new['candidate_id']);review=command('review',archive_id=a['archive_id']);case=command('confirm_review',review_id=review['review_id'],case_kind='uncertain',text='隔离验收意见：本次对照尚不足以证明策略改善');checks.append('archive_actual_review_experience')
command('predict',day='2025-11-30');nextplan=command('plan',day='2025-11-30');np=api('/api/v1/simulation/plans/'+nextplan['version_id']);assert any(e['experience_id']==case['case_id'] for e in np['evidence']);checks.append('next_day_reuses_experience')
raw=dict(action='archive',day='2025-11-30',until='12:00',reason='验证幂等操作',key=uuid4().hex,version_id=nextplan['version_id'],candidate_id=nextplan['candidate_id']);a1=api('/api/v1/simulation/commands',raw);a2=api('/api/v1/simulation/commands',raw);assert a1==a2;checks.append('idempotent_replay')
db=sqlite3.connect(qa/'foundation.sqlite3');assert not db.execute('pragma foreign_key_check').fetchall();assert all(x[0].startswith('local:') for x in db.execute('select actor from human_action'));checks.append('authenticated_actor_and_foreign_keys');db.close()
report=dict(status='passed',checks=checks,scope='isolated_clone_only',user=name)
(qa/'flow-acceptance.json').write_text(json.dumps(report,ensure_ascii=False,indent=2));print(json.dumps(report,ensure_ascii=False))
