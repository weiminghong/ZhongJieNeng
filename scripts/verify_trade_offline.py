"""Offline verification on a new SQLite backup only. Never starts a server or worker."""
import argparse
import json
import os
from datetime import datetime, timezone, timedelta
from pathlib import Path

from cecep_console import energy_simulation as sim, energy_period_report as reports
from cecep_console.energy_store import opened, initialize, source, digest
from cecep_console.energy_joint_contract import SUPPLY, REVISION_SIGNAL


def old_records(c):
    return {name: digest([tuple(r) for r in c.execute(f'SELECT * FROM {name} ORDER BY rowid')])
            for name in ('energy_plan','energy_archive','energy_period_report','energy_prediction')}


def run(path, hour):
    with opened(path) as c:
        sid = source(c)['id']
        original = old_records(c)
        assert c.execute('pragma quick_check').fetchone()[0] == 'ok'
    for _ in range(2):
        initialize(path)
        reports.initialize(path)
    with opened(path) as c:
        assert old_records(c) == original
        assert not c.execute('pragma foreign_key_check').fetchone()
    actor = 'verification:trade-offline'
    os.environ['CECEP_KNOWLEDGE_ACCESS_JSON'] = json.dumps({'offline': dict(
        principal=actor, roles=['reader','editor'], visibilities=['internal','public'],
        scopes=[sid], environments=['research'], verified=True)})
    start = sim.start(path,dict(source_id=sid,restart=True,step_seconds=3600),actor,'offline-new-cycle')
    session_id = start['session_id']

    def step(job_id):
        lease = (datetime.now(timezone.utc)+timedelta(minutes=20)).isoformat()
        with opened(path,write=True) as c:
            assert c.execute("UPDATE energy_job SET state='running',lease_until=? WHERE id=? AND state='pending'",
                             (lease,job_id)).rowcount == 1
            job = dict(c.execute('SELECT * FROM energy_job WHERE id=?',(job_id,)).fetchone())
        sim.run_step(path,job,lease)
        with opened(path) as c:
            state = sim.get_state(c,session_id)
            assert not state['historical_outputs_used'] and state['current_window_complete']
            return state

    day = step(start['job_id'])
    print('day complete',flush=True)
    with opened(path,write=True) as c:
        session = sim.get_session(c,session_id)
        cutoff = session['day']+f'T{hour:02d}:00:00+00:00'
        job = sim._enqueue(c,session,day,cutoff,'intraday')
    state = step(job['job_id'])
    runs = {**state['runs'],'price_predeclaration':day['runs']['price_update']}
    receipt = dict(day=session['day'],mode='reconstruction',strict_pit=False,source=sid,
                   session=session_id,cutoff=cutoff,baseline=original,results={})
    with opened(path) as c:
        for role, rid in runs.items():
            row = c.execute('SELECT * FROM energy_run WHERE id=?',(rid,)).fetchone()
            data = json.loads(row['input_json'])
            assert row['origin']=='inference' and data['session_id']==session_id and data['joint_role']==role
            assert data['native_output']['training_called'] is False
            points = c.execute('SELECT start_at,predicted FROM energy_prediction WHERE run_id=? ORDER BY start_at',(rid,)).fetchall()
            assert points and (len(points)==24 if not role.endswith('update') else all(p[0]>cutoff for p in points))
            if role.startswith('price'):
                link = 'pv_update' if role=='price_update' else 'pv_day'
                assert any(x['run_id']==runs[link] for x in data['dependencies'])
                assert (REVISION_SIGNAL if link=='pv_update' else SUPPLY) in data['native_input']['future_names']
            receipt['results'][role]=dict(run=rid,points=len(points),input_hash=row['input_hash'],
                                          execution=data['native_execution_id'],first=tuple(points[0]))
    # Only the private copy in this run loses read access.
    import os,shutil
    from unittest.mock import patch
    from cecep_console import energy_joint_engine as engine
    with opened(path) as c:
        record=source(c,sid)
        power=engine.read_model(c,session['model_ids']['pv_day'])
        original_run=runs['pv_day']
        entry=dict(model=power,day=session['day'],prepared=dict(input_hash=receipt['results']['pv_day']['input_hash']))
        before=old_records(c)
    cached=engine._batch(path,None,None,session,[entry],'day_power_physical')
    assert cached[session['day']]==original_run
    receipt['reused_power_run']=original_run
    empty=path.parent/'unbound-assets'
    empty.mkdir()
    ref=power['manifest']['native_artifact']
    weight=Path(record['metadata']['asset_root'])/ref['path']
    private=(empty/ref['path']).resolve()
    assert private.is_relative_to(empty.resolve()) and not private.exists()
    private.parent.mkdir(exist_ok=True,parents=True)
    with weight.open('rb') as src,private.open('xb') as dest:
        shutil.copyfileobj(src,dest)
    assert not weight.samefile(private)
    private.chmod(0)
    assert not os.access(private,os.R_OK) and os.access(weight,os.R_OK)
    hidden=dict(record,metadata=dict(record['metadata'],asset_root=str(empty)))
    with patch.object(engine,'source',return_value=hidden):
        try:engine.run_day_ahead(path,None,None,session)
        except ValueError as exc:assert '登记不完整' in str(exc),str(exc)
        else:raise AssertionError('unbound weights accepted')
    with opened(path) as c:
        assert before==old_records(c)
    receipt['unbound_asset_probe']='blocked_before_inference'
    return receipt


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('backup',type=Path)
    parser.add_argument('output',type=Path)
    parser.add_argument('--hour',type=int,choices=range(0,23),default=13)
    args=parser.parse_args()
    if not __debug__:
        raise ValueError('请启用断言核对离线结果')
    args.output.mkdir(mode=0o700,parents=False,exist_ok=False)
    db=args.output/'isolated.sqlite3'
    with opened(args.backup) as src:
        from contextlib import closing
        from cecep_console.energy_store import connect
        with closing(connect(db)) as dst:
            src.backup(dst)
    receipt=run(db,args.hour)
    (args.output/'forecast.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=2),encoding='utf-8')
    print({k:v['points'] for k,v in receipt['results'].items()})
