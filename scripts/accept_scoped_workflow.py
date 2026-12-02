"""Real existing-weight acceptance; requires a named isolated server-side DB pair.

Creates technical acceptance actions only in that copy. Never authenticates to or
writes human actions in the production service; no training or source downloads.
"""
from pathlib import Path
from datetime import datetime,timedelta
from contextlib import closing
from uuid import uuid4
import os,json,sqlite3,hashlib
import numpy as np

ROOT=Path('/home/priv/ZhongJieNeng').resolve()
QA=Path(os.environ['CECEP_SCOPED_ACCEPTANCE_ROOT']).resolve()
assert QA.is_relative_to(ROOT/'runtime/acceptance') and QA!=ROOT
assert Path(os.environ['CECEP_FOUNDATION_DB']).resolve()==QA/'foundation.sqlite3'
assert Path(os.environ['CECEP_DB_PATH']).resolve()==QA/'main.sqlite3'
assert all(os.environ.get(key)=='0' for key in ['CECEP_PREDICTION_WORKER','CECEP_ML_WORKER','CECEP_AGENT_WORKER'])

from fastapi.testclient import TestClient
from cecep_console.api import create_app
from cecep_console import foundation_engine as e,foundation_scope as scopes,foundation_prediction as pred,foundation_scheduler as jobs,task_catalog as tc
from cecep_console.learning import predict_payload
checks=[];models=[]
with TestClient(create_app()) as client,closing(e.connect(e.DB)) as c:
    # This account and every manual confirmation stay in the isolated copy.
    import secrets
    password=secrets.token_urlsafe(32)
    reg=client.post('/api/v1/auth/register',json=dict(username='scoped_qa_'+uuid4().hex[:12],display_name='隔离副本技术验收',password=password,confirm_password=password))
    assert reg.status_code==200,reg.status_code
    def command(action,day='2025-11-29',clock='2025-11-29T12:00:00+08:00',**extra):
        response=client.post('/api/v1/simulation/commands',json=dict(action=action,day=day,cutoff_at=clock,key=uuid4().hex,reason='隔离副本技术验收，不代表生产用户确认',**extra))
        assert response.status_code==200,(action,response.status_code,response.text[:500])
        return response.json()
    def detail(vid):
        response=client.get('/api/v1/simulation/plans/'+vid)
        assert response.status_code==200,response.text[:500]
        return response.json()
    queued=command('predict',clock='2025-11-28T09:00:00+08:00')
    assert len(queued['tasks'])==4
    while (done:=jobs.work_one(c)) is not None:assert done['state']=='succeeded',done
    command('predict')
    while (done:=jobs.work_one(c)) is not None:assert done['state']=='succeeded',done
    scope=scopes.BusinessScope('2025-11-29','2025-11-29T12:00:00+08:00')
    bid=c.execute('SELECT id FROM processing_batch ORDER BY rowid DESC LIMIT 1').fetchone()[0]
    sid=scopes.ensure(scope,c,bid);c.commit()
    # Execute all six actual registered weight callers and compare the saved
    # finite-window result, even when the queue reused a valid numeric cache.
    for task,spec in tc.TASKS.items():
        prepared=pred.prepare(c,sid,task);c.commit()
        indices=prepared['allowed'];grid=tc.slots(task)
        assert indices,(task,'no supported input window')
        direct=predict_payload(prepared['model']['payload'],{k:v[indices] for k,v in prepared['data'].items()})
        result=pred.execute(c,prepared)
        saved={r['slot']:r['prediction'] for r in c.execute('SELECT slot,prediction FROM forecast_point WHERE run_id=?',(result['run_id'],))}
        assert all(saved[grid[i]]==float(v) for i,v in zip(indices,direct)),task
        if spec['intraday']:
            from cecep_console.research_workflow import cutoff_inputs
            days=e.days_from_l1(c,bid,'2025-11-01','2025-11-29')
            before=prepared['data']['x'].copy()
            # Remove every unavailable record in memory. Immutable source DB is untouched.
            for day,rows in list(days.items()):
                for slot,row in list(rows.items()):
                    end=datetime.fromisoformat(day).replace(tzinfo=e.TZ)+timedelta(minutes=(slot+1)*15)
                    if end>datetime.fromisoformat(scope.observed_until):
                        for key,value in tuple(row.items()):
                            if key not in {'source_line','slot','holiday_flag','weekend_rest_flag'} and isinstance(value,(int,float,type(None))):row[key]=None
            future_free,_,_=cutoff_inputs(days,scope.day,task,prepared['model']['payload']['policy'],scope.cutoff_at)
            assert np.array_equal(before,future_free['x'],equal_nan=True),task
        models.append(dict(task=task,model=prepared['model']['id'],features=len(prepared['snapshot']['features']),adopted_points=len(grid),actual_model_points=len(indices),reused=result['reused']))
    checks.append('six_existing_weights_exact_saved_outputs_and_cutoff_invariance')
    context=client.get('/api/v1/simulation/context',params=dict(day=scope.day,cutoff_at=scope.cutoff_at)).json()
    assert len(context['tasks'])==6
    for task in context['tasks']:
        assert len(task['points'])==len(tc.slots(task['id'])),task['id']
        assert all(p['actual'] is None for p in task['points'] if p['target_end']>scope.observed_until)
    checks.append('six_task_native_grids_and_actual_visibility')
    plan=command('plan');data=detail(plan['version_id'])
    assert {'prediction','statistic','rule_check'}<={row['kind'] for row in data['business_evidence']}
    point=data['candidates'][0]['advice'][0]
    changed=command('revise',version_id=plan['version_id'],changes=[dict(point_id=point['point_id'],reference_value=point['prediction']+1,reason='仅副本验证固定时段人工差量')])
    new=detail(changed['version_id']);advice=next(p for p in new['candidates'][0]['advice'] if p['point_id']==point['point_id'])
    assert advice['prediction']==point['prediction'] and advice['delta']==1
    assert detail(plan['version_id'])['candidates'][0]['advice'][0]['reference_value']==point['reference_value']
    archive=command('archive',version_id=changed['version_id'],candidate_id=changed['candidate_id'])
    review=command('review',archive_id=archive['archive_id'])
    case=command('confirm_review',review_id=review['review_id'],case_kind='uncertain',text='副本验收意见，单日修改不能证明策略改善')
    repeated=command('confirm_review',review_id=review['review_id'],case_kind='uncertain',text='副本验收意见，单日修改不能证明策略改善')
    assert repeated['case_id']==case['case_id']
    result=detail(changed['version_id'])['reviews'][0]['result']
    assert sum(row['modified_paired'] for row in result['tasks'].values())==1
    checks.append('versioned_edit_archive_common_sample_review_repeat_safe_confirmation')
    nextday='2025-11-30';clock='2025-11-29T09:00:00+08:00'
    command('predict',day=nextday,clock=clock)
    while (done:=jobs.work_one(c)) is not None:assert done['state']=='succeeded',done
    strict=detail(command('plan',day=nextday,clock=clock)['version_id'])
    assert any(r['disposition']=='excluded' for r in strict['experience_retrievals'])
    retrospective=detail(command('plan',day=nextday,clock=clock,knowledge_mode='retrospective_learning')['version_id'])
    assert any(r['disposition']=='used' for r in retrospective['experience_retrievals'])
    assert any(r['kind']=='experience' and r['category']=='事后总结经验' for r in retrospective['business_evidence'])
    checks.append('strict_excludes_later_case_retrospective_actually_reuses_it')
    command('configure_automatic',automatic_enabled=True,follow_latest=False)
    jobs.tick(source_sync=False)
    before=c.execute('SELECT count(*) FROM forecast_run').fetchone()[0]
    first=jobs.tick(source_sync=False)
    after=c.execute('SELECT count(*) FROM forecast_run').fetchone()[0]
    assert after==before and first['input_state']=='input_unchanged'
    checks.append('persistent_automatic_controller_static_input_no_repeat_inference')
    assert not c.execute('PRAGMA foreign_key_check').fetchall()
    assert c.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
    checks.append('database_integrity')
report=dict(status='passed',environment='isolated_server_copy',production_user_actions=False,models=models,checks=checks,provider_mode=data['agent']['mode'],actual_browser_acceptance='pending_production_sign_in')
(QA/'scoped-acceptance.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
print(json.dumps(report,ensure_ascii=False))
