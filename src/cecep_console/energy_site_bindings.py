"""Append-only pilot ownership of existing replay records, never plant telemetry."""
from datetime import datetime
import json

from .energy_store import opened,initialize,source,encoded,digest,now,action
from .energy_sites import directory as configured_directory
from .energy_wallclock import POLICY,clock

PILOT='zhenhai-lanneng'
MODULES=('pv_day','price_day','pv_update','price_update')
SESSION='last_day_session_created_v1'
STATE='last_day_session_state_v1'


def _site(c,site_id,version=None):
    row=c.execute('SELECT * FROM energy_site_archive WHERE site_id=?'+(' AND version=?' if version is not None else ' ORDER BY version DESC LIMIT 1'),(site_id,version) if version is not None else (site_id,)).fetchone()
    if not row:raise ValueError('所选电厂档案尚未登记')
    record=json.loads(row['record_json'])
    if digest(record)!=row['content_hash']:raise ValueError('电厂档案校验不一致')
    return {**record,'archive_version':row['version'],'site_kind':row['kind']}


def directory(path):
    with opened(path) as c:
        c.execute('BEGIN')
        rows=c.execute('SELECT site_id,max(version) FROM energy_site_archive GROUP BY site_id ORDER BY CASE WHEN site_id=? THEN 0 ELSE 1 END,site_id',(PILOT,)).fetchall()
        if not rows:raise ValueError('电厂档案正在准备')
        sites=[_site(c,row[0],row[1]) for row in rows]
        if _source_binding(c):
            pilot=_current(c)[0]
            sites=[pilot if site['id']==PILOT else site for site in sites]
    return {'sites':sites,'count':len(sites),'default_site':PILOT,'pilot_site':PILOT}


def _source_binding(c,site_id=PILOT):
    return c.execute('SELECT * FROM energy_site_source_binding WHERE site_id=? ORDER BY id DESC LIMIT 1',(site_id,)).fetchone()


def capture_state(c,session,state,state_action_id=None):
    """Called in the owning state transaction. Unassigned research sources stay unassigned."""
    cycle=c.execute('SELECT * FROM energy_site_cycle WHERE session_id=?',(session['id'],)).fetchone()
    assignment=_source_binding(c)
    if not cycle and (not assignment or assignment['source_id']!=session['source_id'] or session.get('clock_policy')!=POLICY):return
    if not c.in_transaction:raise ValueError('试点关联须与轮次状态原子保存')
    if not cycle:
        original=c.execute('SELECT id FROM energy_action WHERE kind=? AND object_id=? ORDER BY id LIMIT 1',(SESSION,session['id'])).fetchone()
        c.execute('INSERT INTO energy_site_cycle VALUES(?,?,?,?,?,?)',(session['id'],assignment['id'],original['id'],session['day'],session['cycle_day'],now()))
    row=c.execute('SELECT id,detail FROM energy_action WHERE kind=? AND object_id=?'+(' AND id=?' if state_action_id is not None else ' ORDER BY id DESC LIMIT 1'),(STATE,session['id'],state_action_id) if state_action_id is not None else (STATE,session['id'])).fetchone()
    if not row or json.loads(row['detail'])!=state:raise ValueError('试点状态与原记录不一致')
    if c.execute('SELECT 1 FROM energy_site_cycle_state WHERE state_action_id=?',(row['id'],)).fetchone():return
    runs=state.get('runs',{});fixed=session.get('fixed_day_ahead_runs',{})
    selected={key:runs.get(key) or (fixed.get(key) if key.endswith('day') else None) for key in MODULES}
    c.execute('INSERT INTO energy_site_cycle_state VALUES(?,?,?,?,?,?,?,?,?)',(row['id'],session['id'],state['revision'],state['business_time'],now(),*[selected[key] for key in MODULES]))


def register(path,source_id,actor='system:pilot-binding',at=None):
    """Explicit installation/backfill command; no model calls, source changes or GET writes."""
    initialize(path)
    stamp=at or now()
    with opened(path,write=True) as c:
        original=source(c,source_id)
        for configured in configured_directory()['sites']:
            record=dict(configured)
            if record['source_mode']=='synthetic':
                record['display_values']={'power':round(record['capacity_mw']*.4,2),'energy':round(record['capacity_mw']*2,2)}
            kind='pilot' if record['id']==PILOT else 'display'
            prior=c.execute('SELECT version,content_hash FROM energy_site_archive WHERE site_id=? ORDER BY version DESC LIMIT 1',(record['id'],)).fetchone()
            if not prior or prior['content_hash']!=digest(record):
                c.execute('INSERT INTO energy_site_archive VALUES(?,?,?,?,?,?,?)',(record['id'],prior['version']+1 if prior else 1,kind,stamp,actor,encoded(record),digest(record)))
        pilot=_site(c,PILOT)
        prior=_source_binding(c)
        if prior and (prior['archive_version'],prior['source_id'],prior['source_hash'])!=(pilot['archive_version'],source_id,original['content_hash']):prior=None
        if not prior:
            c.execute('INSERT INTO energy_site_source_binding(site_id,archive_version,source_id,source_hash,purpose,created_at,actor) VALUES(?,?,?,?,?,?,?)',(PILOT,pilot['archive_version'],source_id,original['content_hash'],'prototype_reference',stamp,actor))
        day=c.execute('SELECT max(substr(start_at,1,10)) FROM energy_interval WHERE source_id=?',(source_id,)).fetchone()[0]
        if not day:raise ValueError('来源尚无可绑定数据')
        cycle_day=clock(day,stamp)['cycle_day']
        sessions=c.execute("SELECT detail FROM energy_action WHERE kind=? AND json_extract(detail,'$.source_id')=? AND json_extract(detail,'$.cycle_day')=? AND json_extract(detail,'$.clock_policy')=? ORDER BY id",(SESSION,source_id,cycle_day,POLICY)).fetchall()
        for row in sessions:
            session=json.loads(row['detail'])
            for state_row in c.execute('SELECT id,detail FROM energy_action WHERE kind=? AND object_id=? ORDER BY id',(STATE,session['id'])).fetchall():
                capture_state(c,session,json.loads(state_row['detail']),state_row['id'])
        result={'site_id':PILOT,'archive_version':pilot['archive_version'],'source_id':source_id,'cycle_day':cycle_day,'bound_cycles':len(sessions),'display_sites':c.execute("SELECT count(DISTINCT site_id) FROM energy_site_archive WHERE kind='display'").fetchone()[0]}
        if not prior:action(c,actor,'pilot_binding_registered_v1',PILOT,result)
        return result


def _current(c,at=None):
    assignment=_source_binding(c)
    if not assignment:raise ValueError('试点数据绑定正在准备')
    day=c.execute('SELECT max(substr(start_at,1,10)) FROM energy_interval WHERE source_id=?',(assignment['source_id'],)).fetchone()[0]
    wall=clock(day,at or now())
    cycle=c.execute('SELECT c.* FROM energy_site_cycle c JOIN energy_site_source_binding b ON b.id=c.source_binding_id WHERE b.site_id=? AND c.cycle_day=? ORDER BY c.session_action_id DESC LIMIT 1',(PILOT,wall['cycle_day'])).fetchone()
    if cycle:assignment=c.execute('SELECT * FROM energy_site_source_binding WHERE id=?',(cycle['source_binding_id'],)).fetchone()
    site=_site(c,PILOT,assignment['archive_version'])
    if source(c,assignment['source_id'])['content_hash']!=assignment['source_hash']:raise ValueError('试点来源版本校验不一致')
    state=c.execute('SELECT * FROM energy_site_cycle_state WHERE session_id=? ORDER BY state_action_id DESC LIMIT 1',(cycle['session_id'],)).fetchone() if cycle else None
    if cycle:
        latest=c.execute('SELECT id FROM energy_action WHERE kind=? AND object_id=? ORDER BY id DESC LIMIT 1',(STATE,cycle['session_id'])).fetchone()
        if not state or latest['id']!=state['state_action_id']:raise ValueError('试点轮次关联待同步')
    return site,assignment,cycle,state,day


def descriptor(c):
    stamp=now()
    site,assignment,cycle,state,day=_current(c,stamp)
    return {'site':site,'source_id':assignment['source_id'],'day':cycle['day'] if cycle else day,'session_id':cycle['session_id'] if cycle else None,'ready':bool(cycle),'binding_id':assignment['id'],'state_id':state['state_action_id'] if state else None,'read_at':stamp}


def context(c,site_id,view='current',expected_source=None,expected_day=None,at=None):
    if site_id!=PILOT:raise ValueError('该电厂仅提供展示数据')
    if view not in ('current','day_ahead'):raise ValueError('请选择有效的业务视图')
    stamp=at or now()
    site,assignment,cycle,state,day=_current(c,stamp)
    if expected_source and expected_source!=assignment['source_id'] or expected_day and expected_day!=(cycle['day'] if cycle else day):raise ValueError('请求范围与试点绑定不一致')
    if not cycle:raise ValueError('当天轮次正在准备')
    runs={key:state[key+'_run_id'] for key in MODULES}
    from .energy_simulation import get_session,get_state,current_context
    session=get_session(c,cycle['session_id'])
    from .energy_day_ahead_view import read
    fixed=read(c,assignment['source_id'],cycle['day'],clock(cycle['day'],stamp)['source_batch'],bound_session=session,bound_runs=runs,wall_at=stamp)
    current=current_context(c,cycle['session_id'],wall_at=stamp)
    result=fixed if view=='day_ahead' else current
    if view=='day_ahead' and session.get('joint_protocol'):
        # Current model outputs remain a current round even though their
        # day-ahead values are frozen. History stays a separate read path.
        result['simulation']=dict(current['simulation'])
        result['context_key']=current['context_key']
        for key in ('bundle_id','binding'):
            if key in current:result[key]=current[key]
    for point,baseline,live in zip(result['points'],fixed['points'],current['points']):
        if point['start']!=baseline['start'] or point['start']!=live['start']:raise ValueError('试点预测时段不一致')
        point['predictions']={**point['predictions'],**{m:baseline['predictions'].get(m) for m in ('pv_day','price_day')},**{m:live['predictions'].get(m) for m in ('pv_update','price_update')}}
    coverage={**{x['key']:x for x in fixed['coverage'] if x['key'].endswith('day')},**{x['key']:x for x in current['coverage'] if x['key'].endswith('update')}}
    result['coverage']=[coverage[x['key']] for x in result['coverage']]
    # A read transaction makes these checks and the result one coherent snapshot.
    if get_state(c,cycle['session_id'])['revision']!=state['revision']:raise ValueError('试点状态版本不一致')
    for item in result['coverage']:
        if item.get('run_id') and item['run_id']!=runs[item['key']]:raise ValueError('预测结果不属于当前试点绑定')
    result['site_binding']={'site_id':PILOT,'archive_version':assignment['archive_version'],'source_binding_id':assignment['id'],'session_id':cycle['session_id'],'state_id':state['state_action_id'],'cycle_day':cycle['cycle_day'],'run_ids':runs,'purpose':assignment['purpose']}
    result['site_archive']=site
    return result


def display(c,site_id):
    site=_site(c,site_id)
    if site['site_kind']!='display':raise ValueError('请读取试点业务数据')
    return {'site_id':site_id,'archive_version':site['archive_version'],'display_only':True,'source_mode':site['source_mode'],'values':site.get('display_values',{'power':None,'energy':None})}


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser();parser.add_argument('--db',required=True);parser.add_argument('--source-id',required=True);parser.add_argument('--actor',default='system:pilot-binding')
    args=parser.parse_args();print(json.dumps(register(args.db,args.source_id,args.actor),ensure_ascii=False))
