"""Verify consecutive real CPU calls on a server-only isolated database copy."""
import argparse
from datetime import datetime,timedelta,timezone
import json
import os
from pathlib import Path
import platform
import sqlite3
import sys
import time


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--database',required=True);parser.add_argument('--hours',nargs=2,type=int,default=[10,11]);args=parser.parse_args()
    if platform.system()!='Linux':raise SystemExit('Only run on a synchronized Linux server candidate.')
    root=Path(__file__).resolve().parents[1];out=root/'runtime/intraday-native-validation';out.mkdir(parents=True,exist_ok=True)
    for name in ('tmp','cache'):(out/name).mkdir(exist_ok=True)
    os.environ.update(TMPDIR=str(out/'tmp'),XDG_CACHE_HOME=str(out/'cache'),CECEP_LLM_SETTINGS_PATH=str(out/'unconfigured-provider.json'),CECEP_LLM_API_KEY='',CECEP_ML_WORKER='0',CECEP_AGENT_WORKER='0',CECEP_DB_PATH=str(out/'auth.sqlite3'))
    sys.path[:0]=[str(root/'src'),str(root)]
    original=Path(args.database).resolve();db=out/'energy.sqlite3'
    if db.exists():raise SystemExit('Preserve prior validation; use a fresh synchronized candidate checkout.')
    src=sqlite3.connect('file:'+str(original)+'?mode=ro',uri=True);dst=sqlite3.connect(db);src.backup(dst);dst.close();src.close()
    from cecep_console import energy_intraday_forecaster as native,energy_simulation as sim
    from cecep_console.energy_store import opened
    actor='verification:original-intraday-native'
    with opened(db) as c:sid=c.execute('SELECT id FROM energy_source ORDER BY rowid DESC LIMIT 1').fetchone()[0]
    os.environ['CECEP_KNOWLEDGE_ACCESS_JSON']=json.dumps({'isolated_validation':{'principal':actor,'roles':['reader','editor'],'visibilities':['public','internal'],'scopes':[sid],'environments':['research'],'verified':True}})
    registered=native.register(db,sid,actor);start=sim.start(db,{'source_id':sid,'restart':True,'step_seconds':1},actor,'native-validation-new-cycle');sid_session=start['session_id']
    def execute(jid):
        lease=(datetime.now(timezone.utc)+timedelta(minutes=20)).isoformat()
        with opened(db,write=True) as c:
            c.execute("UPDATE energy_job SET state='running',lease_until=? WHERE id=?",(lease,jid));job=dict(c.execute('SELECT * FROM energy_job WHERE id=?',(jid,)).fetchone())
        sim.run_step(db,job,lease)
        with opened(db) as c:return sim.get_state(c,sid_session)
    state=execute(start['job_id']);results=[];first_refs=None
    for hour in args.hours:
        if not 0<=hour<=23:raise ValueError('Hour must be native UTC 0–23.')
        with opened(db,write=True) as c:
            session=sim.get_session(c,sid_session);at=session['day']+f'T{hour:02d}:00:00+00:00';queued=sim._enqueue(c,session,state,at,'intraday')
        print(json.dumps({'phase':'native_call_started','cutoff':at,'modules':['pv_update','price_update']},ensure_ascii=False),flush=True)
        begun=time.monotonic();state=execute(queued['job_id']);elapsed=time.monotonic()-begun
        with opened(db) as c:
            one={}
            for module in native.FEATURES:
                outcome=state['modules'][module]
                if outcome['state']!='succeeded':raise ValueError(outcome.get('reasons'))
                run=dict(c.execute('SELECT * FROM energy_run WHERE id=?',(state['runs'][module],)).fetchone());inputs=json.loads(run['input_json']);proof=inputs['native_output']
                assert run['origin']=='inference' and inputs['session_id']==sid_session and proof['protocol']==native.PROTOCOL
                assert proof['feature_count']==len(native.FEATURES[module]) and proof['training_called'] is False
                snapshot=inputs['snapshots'][0];vector=snapshot['native_input'];assert set(vector['past_names'])|set(vector['future_names'])==set(native.FEATURES[module]);assert not(set(vector['past_names'])&set(vector['future_names']))
                assert 'net_load_rtd_forecast_mw_diff_1h' not in vector['future_names'] and 'shortwave_radiation' not in vector['future_names']
                point=dict(c.execute('SELECT * FROM energy_prediction WHERE run_id=? AND start_at=?',(run['id'],at)).fetchone())
                assert point['baseline_value'] is not None and point['correction'] is not None
                from cecep_console.energy_simulation_views import input_detail
                detail=input_detail(c,sid_session,module,at,run['id'],0);assert len(detail['items'])==len(native.FEATURES[module]);assert detail['window']['points']
                one[module]={'run_id':run['id'],'raw_prediction':point['raw_prediction'],'baseline':point['baseline_value'],'prediction':point['predicted'],'feature_count':proof['feature_count'],'past_only_names':proof['past_only_names'],'future_names':proof['future_names'],'input_hash':run['input_hash'],'actual_started_at':inputs['actual_started_at'],'actual_finished_at':inputs['actual_finished_at'],'retained_points':c.execute('SELECT count(*) FROM energy_prediction WHERE run_id=?',(run['id'],)).fetchone()[0]}
            if first_refs:
                for module,rid in first_refs.items():
                    old=[tuple(r) for r in c.execute('SELECT * FROM energy_prediction WHERE run_id=? ORDER BY start_at',(rid,))];assert old==results[0]['original_rows'][module]
            original_rows={module:[tuple(r) for r in c.execute('SELECT * FROM energy_prediction WHERE run_id=? ORDER BY start_at',(state['runs'][module],))] for module in native.FEATURES}
        record={'cutoff':at,'elapsed_seconds':elapsed,'modules':one,'original_rows':original_rows};results.append(record)
        if first_refs is None:first_refs={module:state['runs'][module] for module in native.FEATURES}
        print(json.dumps({'phase':'native_call_finished','cutoff':at,'elapsed_seconds':elapsed,'modules':{m:{k:v for k,v in d.items() if k not in ('run_id','input_hash')} for m,d in one.items()}},ensure_ascii=False),flush=True)
    receipt={'status':'succeeded','source_mode':'historical','production':False,'protocol':native.PROTOCOL,'checkpoint_sha256':native.WEIGHT_SHA,'training_called':False,'download_called':False,'physical_model_calls':4,'registered':registered,'events':[{k:v for k,v in r.items() if k!='original_rows'} for r in results]}
    (out/'receipt.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=2));print(json.dumps({'status':'succeeded','physical_model_calls':4,'output':str(out/'receipt.json')},ensure_ascii=False),flush=True)


if __name__=='__main__':main()
