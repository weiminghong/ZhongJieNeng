"""Synthetic DB and explicit saved-advice UI fixture; no real model/LLM calls."""
from pathlib import Path
import json,os,sys,tempfile
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
AREA=ROOT/'runtime'/'plan-workbench-fixture'
AREA.mkdir(parents=True,exist_ok=True)
sys.path[:0]=[str(ROOT),str(ROOT/'src')]
tempfile.tempdir=str(AREA)
from tests import test_energy_workflow as fixture
from cecep_console.energy_imports import import_original
from cecep_console.energy_store import opened,encoded,action,ident,now
def synthetic_import(path,db):
    handoff=json.loads(Path(path).read_text(encoding='utf-8'))
    handoff['datasets'][0]['source_mode']='synthetic'
    Path(path).write_text(encoded(handoff),encoding='utf-8')
    return import_original(path,db)
f=fixture.EnergyFlow(methodName='runTest')
with patch.object(fixture,'import_original',side_effect=synthetic_import):f.setUp()
os.environ.update(CECEP_DB_PATH=str(f.root/'auth.sqlite3'),CECEP_AUTH_REQUIRED='1',
 CECEP_ENERGY_DB_PATH=str(f.db),CECEP_ENERGY_KNOWLEDGE_DB_PATH=str(f.root/'knowledge.sqlite3'),
 CECEP_KNOWLEDGE_ROOT=str(f.root/'originals'),CECEP_KNOWLEDGE_EMBED_BACKEND='',CECEP_KNOWLEDGE_ACCESS_JSON='',
 CECEP_LLM_SETTINGS_PATH=str(f.root/'disabled-provider.json'),CECEP_LLM_API_KEY='')
(f.root/'disabled-provider.json').write_text('{"enabled":false}',encoding='utf-8')
from cecep_console.energy_simulation import start,get_state,STATE
from cecep_console.energy_simulation_effects import BINDING
from cecep_console.energy_workflow import create_plan,plan_detail
plans={}
def failed_report(*args,**kwargs):
    return {'mode':'llm_assisted','status':'provider_failed','summary':'显式软件夹具：已达到本次研判步骤上限，结论尚未完整通过校验','recommendations':[],'risks':[],'counterview':[]}
for purpose,cutoff in [('day_ahead','2025-01-01T12:00:00Z'),('intraday','2025-01-02T13:00:00Z')]:
    from cecep_console.energy_views import context
    with opened(f.db) as c:ctx=context(c,f.sid,'2025-01-02',cutoff,'reconstruction')
    body={k:ctx[k] for k in ['source_id','day','cutoff','mode','context_key']}
    body.update(purpose=purpose,reason='显式软件夹具；数值来自合成CSV保存输出，不是实际模型或大模型结果。')
    if os.environ.get('CECEP_PLAN_OFFICE_FIXTURE')=='1':
        from tests.test_energy_plan_checks import software_report
        report=failed_report if purpose=='intraday' else software_report
        with patch('cecep_console.energy_workflow.analyze',side_effect=report):
            pid=create_plan(f.db,body,f.actor,'synthetic-'+purpose,llm=False)['plan_id']
    else:
        pid=create_plan(f.db,body,f.actor,'synthetic-'+purpose,llm=False)['plan_id']
    plans[purpose]=pid
    if os.environ.get('CECEP_PLAN_OFFICE_FIXTURE')=='1' and purpose=='intraday':
        with opened(f.db,write=True) as c:
            previous=pid
            for version in (2,3):
                row=dict(c.execute('SELECT * FROM energy_plan WHERE id=?',(previous,)).fetchone())
                analysis=json.loads(row['analysis_json']);analysis.update(software_report())
                row.update(id=ident('plan'),version=version,created_at=now(),parent_id=previous,analysis_json=encoded(analysis))
                c.execute('INSERT INTO energy_plan VALUES('+','.join('?' for _ in row)+')',tuple(row.values()))
                previous=row['id']
            plans['intraday_latest']=previous
        with patch('cecep_console.energy_workflow.analyze',side_effect=failed_report):
            plans['failed_latest']=create_plan(f.db,body,f.actor,'synthetic-failed-latest',llm=False)['plan_id']
if os.environ.get('CECEP_PLAN_GRAPH_FIXTURE')=='1':
    # 明确的软件显示边界，不是重新推理、真实经营建议或实际人工修改。
    with opened(f.db,write=True) as c:
        row=dict(c.execute('SELECT * FROM energy_plan WHERE id=?',(plans['intraday_latest'],)).fetchone())
        points=json.loads(row['points_json'])
        points[0].update(baseline_pv=0,model_pv=0,pv=0,baseline_price=0,model_price=0,price=0,manual={},price_anchor={})
        points[1].update(baseline_pv=10,model_pv=15,pv=13,baseline_price=-5,model_price=-3,price=-1,manual={'pv':{'original':15,'value':13,'delta':-2,'previous_adopted_value':15,'adopted_change':-2,'reason':'显式软件夹具：人工采用功率下调，原模型保留'},'price':{'original':-3,'value':-1,'delta':2,'previous_adopted_value':-3,'adopted_change':2,'reason':'显式软件夹具：保存负电价采用理由'}},price_anchor={})
        points[2].update(baseline_pv=10,model_pv=8,pv=8,baseline_price=10,model_price=10,price=12,manual={},price_anchor={'kind':'cleared_day_ahead','name':'软件夹具出清锚派生','business_value':12,'automatic_delta':2})
        points[3].update(baseline_pv=None,model_pv=None,pv=None,baseline_price=None,model_price=4,price=None,manual={},price_anchor={})
        points[4].update(baseline_pv=10,model_pv=10,pv=10+1e-7,baseline_price=10,model_price=10,price=10-1e-7,manual={'pv':{'original':10,'value':10+1e-7,'delta':1e-7,'previous_adopted_value':10,'adopted_change':1e-7,'reason':'显式软件夹具：保留微小非零变化'}},price_anchor={})
        points[5].update(baseline_pv=10,model_pv=11,pv=13,baseline_price=5,model_price=7,price=8,manual={},price_anchor={})
        points[6].update(baseline_price=10,model_price=12,price=15,price_anchor={'kind':'cleared_day_ahead','business_value':14,'automatic_delta':2},manual={'price':{'original':12,'value':15,'delta':3,'previous_adopted_value':14,'adopted_change':1,'reason':'显式软件夹具：自动来源与人工记录分别保存'}})
        facts=json.loads(row['evidence_json']);facts.append(dict(id='graph-hour-evidence',kind='manual',name='软件夹具所选小时依据',text='仅用于图形与意见关联验证，不是业务证据',value=13,unit='MW',start=points[1]['start']))
        analysis=json.loads(row['analysis_json']);analysis['summary']='显式图形软件夹具：验证维持、上下调、缺值及记录来源，不代表真实模型结果。'
        row.update(id=ident('plan'),family_id=ident('family'),version=1,parent_id=None,created_at=now(),reason='显式图形软件夹具，不是实际业务变更',points_json=encoded(points),evidence_json=encoded(facts),analysis_json=encoded(analysis))
        c.execute('INSERT INTO energy_plan VALUES('+','.join('?' for _ in row)+')',tuple(row.values()));plans['graph']=row['id']
session=start(f.db,{'source_id':f.sid,'step_seconds':3600},f.actor,'explicit-synthetic-simulation')['session_id']
with opened(f.db,write=True) as c:
    state=get_state(c,session)
    state.update(business_time='2025-01-02T13:00:00+00:00',revision=2,phase='intraday',state='blocked',successful_model_calls=0,prediction_complete=False)
    action(c,f.actor,STATE,session,state)
    for pid in plans.values():
        p=plan_detail(c,pid)
        action(c,f.actor,BINDING,p['bundle_id'],{'session_id':session,'cutoff':p['cutoff_at']})
from cecep_console.energy_api import create_app
from cecep_console.energy_runtime import run_one
from fastapi import Request
import uvicorn
app=create_app(f.db,start_worker=False)
old=len(app.router.routes)
@app.get('/__plan_fixture')
def selected():return {'plans':plans,'production':False,'source_mode':'synthetic','new_model_calls':0,'llm_calls':0}
@app.post('/__plan_fixture_step')
def step():return {'executed_real_worker_step':run_one(f.db),'llm_configured':False}
@app.post('/__plan_fixture_stop')
def stop():
    server.should_exit=True
    return {'stopping':True}
added=app.router.routes[old:];del app.router.routes[old:]
app.router.routes[0:0]=added
server=uvicorn.Server(uvicorn.Config(app,host='127.0.0.1',port=int(os.environ.get('CECEP_PLAN_QA_PORT','18663')),log_level='warning'))
try:server.run()
finally:f.tearDown()
