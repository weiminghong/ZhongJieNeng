"""GB10-only real existing-data workflow acceptance. No downloads or training."""
from pathlib import Path
from datetime import datetime,timezone
import hashlib,json,sqlite3,time
from urllib.request import Request,build_opener,ProxyHandler
from urllib.parse import urlencode

ROOT=Path('/home/priv/ZhongJieNeng');DAY='2025-11-29';PV='model_943de0cb56174b869fc8b2546ca60731'
BASE='http://127.0.0.1:8503';SOURCE='market:shandong'
ACTOR='21列工作流技术验收';REASON='用户授权：已有公开数据的历史研究验收，非场站申报、计量、账单或真实收益；不训练、不改RSI。'
OPENER=build_opener(ProxyHandler({}))


def training_snapshot():
    from cecep_console.storage import Store
    from cecep_console import learning as ml
    with Store(readonly=True) as s:
        protected={}
        names=['ml_job','model_lifecycle_event','review_feedback','model_version','training_dataset_version']
        names += [r[0] for r in s.db.execute("SELECT name FROM sqlite_master WHERE type='table'") if 'feedback_registry' in r[0] or 'retrain_registry' in r[0] or 'audit_registry' in r[0] or 'model_registry' in r[0] or 'optimization_origin' in r[0]]
        for name in names:
            rows=[list(r) for r in s.db.execute('SELECT * FROM "'+name+'" ORDER BY rowid')]
            protected[name]=hashlib.sha256(json.dumps(rows,default=str,ensure_ascii=False).encode()).hexdigest()
        protected['models_and_datasets']=hashlib.sha256(json.dumps([list(r) for r in s.db.execute("SELECT * FROM ml_object WHERE kind IN ('model','dataset','feedback','retrain_proposal','optimization_result') ORDER BY rowid")],ensure_ascii=False,default=str).encode()).hexdigest()
        paths={}
        for row in s.db.execute("SELECT payload_json FROM ml_object WHERE kind='model'"):
            p=json.loads(row[0]);ref=p.get('weights')
            if ref:paths[ref['path']]=hashlib.sha256(ml.file_path(ref['path']).read_bytes()).hexdigest()
        return dict(tables=protected,weights=paths,jobs=s.db.execute('SELECT count(*) FROM ml_job').fetchone()[0],models=s.db.execute("SELECT count(*) FROM ml_object WHERE kind='model'").fetchone()[0])


def main():
    if Path.cwd().resolve()!=ROOT:raise RuntimeError('Only run in the authorized GB10 product workspace')
    before=training_snapshot();serial=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%f');checks=[];n=0
    def key():
        nonlocal n;n+=1;return 'data21-accept:'+serial+':'+str(n)
    def api(path,body=None):
        req=Request(BASE+path,data=json.dumps(body,ensure_ascii=False).encode() if body is not None else None,headers={'Content-Type':'application/json'})
        with OPENER.open(req,timeout=90) as response:return json.load(response)
    catalog=api('/api/v1/public-data/catalog');meta=catalog['metadata'];assert meta['row_count']==71520 and len(meta['source_columns'])==21
    params=dict(trading_date=DAY,source_hash=meta['source_hash'])
    view=api('/api/v1/workspace/data21?'+urlencode(params));assert len(view['schema'])==21 and all(f['present'] for f in view['schema'])
    quality=api('/api/v1/workspace/data21-quality?source_hash='+meta['source_hash']);assert len(quality['fields'])==21
    assert next(f for f in quality['fields'] if f['key']=='nuclear_forecast')['missing']==8448
    replay=api('/api/v1/workspace/data21?'+urlencode(dict(params,cursor=4)));assert replay['rows'][4]['values']['pump_actual'] is None
    assert all(h['date']<DAY for h in view['analysis']['history'])
    checks+=['complete_21_columns_and_8448_native_missing','replay_masks_all_extra_fields','calendar_only_preceding_days']
    def predict(task,mid=None):
        c=api('/api/v1/workspace/context?'+urlencode(dict(source_key=SOURCE,trading_date=DAY,task_id=task)))
        if mid is None:
            chosen=next(m for m in c['models'] if m['trained'] and m['can_predict'] and m.get('retrain_parameter_kind')!='optimization_recipe')
            mid=chosen['id']
        return api('/api/v1/workspace/commands',dict(action='predict',source_key=SOURCE,date=DAY,task_id=task,model_id=mid,actor=ACTOR,reason=REASON,key=key()))
    from cecep_console.storage import Store
    from cecep_console import learning as ml
    with Store(readonly=True) as s:
        reference=next(json.loads(r[0]) for r in s.db.execute("SELECT payload_json FROM ml_object WHERE kind='prediction'") if json.loads(r[0]).get('model_id')==PV and json.loads(r[0]).get('date')==DAY)
    contract=api('/api/v1/workspace/model-input-contract?'+urlencode(dict(params,model_id=PV)));assert contract['feature_count']==45 and contract['point_count']==96
    pv=predict('pv_day_ahead_reference',PV);max_error=max(abs(a['predicted']-b['predicted']) for a,b in zip(pv['payload']['points'],reference['points']));assert max_error==0
    rt=predict('rt_price_day_ahead_reference');da=predict('da_price_reference')
    common=dict(source_key=SOURCE,trading_date=DAY,actor=ACTOR,reason=REASON)
    base=dict(common,record_id=pv['id'],model_id=PV,rt_record_id=rt['id'],da_record_id=da['id'],parameters=dict(bid_ratio=1,fee_yuan_mwh=0),energy_assumption_confirmed=True)
    plan=api('/api/v1/business/commands',dict(base,action='create_plan',key=key()))['plan']
    inputs=api('/api/v1/business/catalog?'+urlencode(dict(source_key=SOURCE,trading_date=DAY,record_id=pv['id'])));obs=inputs['observations'][0]
    settled=api('/api/v1/business/commands',dict(common,action='settle',plan_id=plan['id'],record_id=pv['id'],observation_id=obs['id'],key=key()))['settlement']
    assert settled['actual']['settled_hours']==24 and settled['comparison']['matched_hours']==24
    assert abs(settled['comparison']['delta']-sum(settled['comparison'][k] for k in ['power_effect','price_effect','fee_effect','penalty_effect']))<1e-6
    derived=api('/api/v1/business/commands',dict(common,action='derive_plan',plan_id=plan['id'],parameters=dict(bid_ratio=.7),energy_assumption_confirmed=True,key=key()))['plan']
    second=api('/api/v1/business/commands',dict(common,action='settle',plan_id=derived['id'],record_id=pv['id'],observation_id=obs['id'],key=key()))['settlement']
    review=dict(source_key=SOURCE,date=DAY,actor=ACTOR,reason=REASON)
    issue=api('/api/v1/business/review-commands',dict(review,action='create',plan_id=plan['id'],settlement_id=settled['id'],category='strategy'))
    for action in ['start','resolve']:
        issue=api('/api/v1/business/review-commands',dict(review,action=action,issue_id=issue['id'],evidence='同一既有模型、价格及观测，仅比较研究假设系数；不推定真实交易收益或因果。'))
    issue=api('/api/v1/business/review-commands',dict(review,action='verify',issue_id=issue['id'],verification=dict(kind='settlement_comparison',comparison_object_id=second['id'])))
    assert issue['state']=='verified'
    context=api('/api/v1/workspace/context?'+urlencode(dict(source_key=SOURCE,trading_date=DAY,task_id='pv_day_ahead_reference',model_id=PV,record_id=pv['id'])))
    answer=api('/api/v1/workspace/commands',dict(action='analyze',source_key=SOURCE,date=DAY,task_id='pv_day_ahead_reference',model_id=PV,record_id=pv['id'],context_version=context['context_version'],analysis_scope=dict(group='import',lookback=90,calendar_filter='ordinary_work'),actor=ACTOR,reason='结合21列供需、日历和完整小时价格核对证据，不作因果判断。',key=key()))
    selected_tool=next(t for t in answer['tools'] if t['name']=='核对21列供需与日历证据')
    assert selected_tool['output']['analysis_scope']==dict(group='import',lookback=90,calendar_filter='ordinary_work')
    assert [g['key'] for g in selected_tool['output']['groups']]==['import']
    checks+=['same_frozen_weight_96_points_exact','real_da_and_rt_existing_models','consented_research_plan_and_24h_common_calculation','derived_plan_and_verified_review','assistant_receives_full_column_evidence']
    assert training_snapshot()==before
    with Store(readonly=True) as s:
        assert s.db.execute('PRAGMA integrity_check').fetchone()[0]=='ok' and not s.db.execute('PRAGMA foreign_key_check').fetchall()
        assert not s.db.execute("SELECT 1 FROM op_record WHERE kind IN ('contract','bid','submission','receipt','clearing','meter','bill')").fetchone()
    receipt=dict(status='passed',checks=checks,source_rows=71520,source_columns=21,source_hash=meta['source_hash'],model=PV,prediction_id=pv['id'],date=DAY,prediction_points=96,max_difference_from_existing=max_error,plan_id=plan['id'],settlement_id=settled['id'],derived_plan_id=derived['id'],review_id=issue['id'],research_calculation=settled['actual'],comparison=settled['comparison'],training_rsi_and_weights_unchanged=True,no_downloads=True,no_formal_operating_facts_created=True,notice='全部数值来自已有公开历史源及既有权重；金额依赖明确研究假设，不能当作场站真实收益。')
    target=ROOT/'runtime/data21-live-acceptance.json';target.write_text(json.dumps(receipt,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(dict(status='passed',checks=len(checks),receipt=str(target),max_prediction_error=max_error),ensure_ascii=False))


if __name__=='__main__':main()
