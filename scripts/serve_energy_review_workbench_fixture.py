"""Actual product routes against disposable, explicitly synthetic records."""
from pathlib import Path
import json,os,sys,tempfile
from datetime import datetime,timedelta
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1];AREA=ROOT/'runtime/review-workbench-fixture';AREA.mkdir(parents=True,exist_ok=True)
sys.path[:0]=[str(ROOT),str(ROOT/'src')];tempfile.tempdir=str(AREA)
from tests import test_energy_workflow as fixtures
from cecep_console.energy_imports import import_original
from cecep_console.energy_store import opened,encoded,ident

def synthetic(path,db):
    p=Path(path);data=json.loads(p.read_text());data['datasets'][0]['source_mode']='synthetic';p.write_text(encoded(data));return import_original(path,db)
f=fixtures.EnergyFlow(methodName='runTest')
with patch.object(fixtures,'import_original',side_effect=synthetic):f.setUp()
with opened(f.db,write=True) as c:
    for raw in c.execute("SELECT * FROM energy_interval WHERE source_id=? AND substr(start_at,1,10)='2025-01-02'",(f.sid,)).fetchall():
        row=dict(raw);row['id']=ident('synthetic_interval')
        for key in ('start_at','end_at'):row[key]=(datetime.fromisoformat(row[key])+timedelta(days=1)).isoformat()
        row['source_row']+=24;v=json.loads(row['values_json']);v['timestamp_utc']=row['start_at'];row['values_json']=encoded(v)
        c.execute('INSERT INTO energy_interval VALUES('+','.join('?' for _ in row)+')',tuple(row.values()))
os.environ.update(CECEP_DB_PATH=str(f.root/'auth.sqlite3'),CECEP_ENERGY_DB_PATH=str(f.db),CECEP_ENERGY_KNOWLEDGE_DB_PATH=str(f.root/'knowledge.sqlite3'),CECEP_AUTH_REQUIRED='1',CECEP_KNOWLEDGE_ROOT=str(f.root/'originals'),CECEP_KNOWLEDGE_EMBED_BACKEND='',CECEP_KNOWLEDGE_ACCESS_JSON='',CECEP_LLM_SETTINGS_PATH=str(f.root/'disabled.json'),CECEP_LLM_API_KEY='')
(f.root/'disabled.json').write_text('{"enabled":false}')
from cecep_console.energy_api import create_app,actor
from cecep_console.knowledge_core import access_from_request
from cecep_console import energy_period_report as reports,energy_agent
from cecep_console.energy_views import context
from fastapi import Request
import uvicorn
app=create_app(f.db,start_worker=False);first=len(app.router.routes)
@app.get('/__review_fixture')
def meta():return {'source_id':f.sid,'production':False,'source_mode':'synthetic','model_calls':0,'llm_calls':0}
@app.post('/__review_fixture_step')
def step():return {'executed':reports.run_one(f.db),'model_calls':0,'llm_calls':0}
@app.post('/api/v1/energy/__review_fixture_seed_plan')
def seed_plan(request:Request):
    f.actor=actor(request,False)
    return {'plan_id':f.plan(key=ident('synthetic_plan_seed')),'source_mode':'synthetic','model_calls':0,'llm_calls':0}
@app.post('/api/v1/energy/__review_fixture_probe')
def probe(request:Request):
    who=actor(request,False);access=access_from_request(request)
    with opened(f.db) as c:ctx=context(c,f.sid,'2025-01-02','2025-01-02T12:00:00Z','reconstruction')
    scope={k:ctx[k] for k in ('source_id','day','cutoff','mode','context_key')};scope.update(purpose='intraday',skill='plan_research',question='显式软件核对归档经验，未调用实际模型或大模型')
    rid=energy_agent.start(f.db,scope,who,ident('software_probe'),access);result=energy_agent.execute(f.db,rid,access)
    return {'status':result['status'],'case_checks':sum(bool(x.get('report_experience_id')) for x in result['evidence']),'model_calls':0,'llm_calls':0}
@app.post('/__review_fixture_stop')
def stop():server.should_exit=True;return {'stopping':True}
added=app.router.routes[first:];del app.router.routes[first:];app.router.routes[0:0]=added
server=uvicorn.Server(uvicorn.Config(app,host='127.0.0.1',port=int(os.environ.get('CECEP_REVIEW_QA_PORT','18668')),log_level='warning'))
try:server.run()
finally:f.tearDown()
