"""Wall-clock January simulation agent. Only existing public rows and weights."""
from contextlib import closing
from datetime import datetime,timedelta,timezone
from pathlib import Path
from uuid import uuid4
import hashlib,json,os,sqlite3,time
import numpy as np
from . import foundation_engine as e,foundation_scope as scopes,foundation_prediction as prediction,task_catalog as tc

PERIOD=900
START='2026-01-01T12:00:00+08:00'
END_DAY='2026-01-14'
SCHEMA="""
CREATE TABLE live_schema(version INTEGER PRIMARY KEY,checksum TEXT NOT NULL);
CREATE TABLE live_config(id TEXT PRIMARY KEY,batch_id TEXT NOT NULL REFERENCES processing_batch,start_at TEXT NOT NULL,end_day TEXT NOT NULL,period_seconds INTEGER NOT NULL CHECK(period_seconds=900),created_at TEXT NOT NULL);
CREATE TABLE live_control(seq INTEGER PRIMARY KEY AUTOINCREMENT,state TEXT NOT NULL CHECK(state IN ('running','paused','finished')),reason TEXT NOT NULL,actor TEXT NOT NULL,wall_at REAL NOT NULL,created_at TEXT NOT NULL);
CREATE TABLE live_tick(id TEXT PRIMARY KEY,ordinal INTEGER UNIQUE NOT NULL,simulated_at TEXT NOT NULL UNIQUE,target_day TEXT NOT NULL,wall_started REAL NOT NULL,created_at TEXT NOT NULL);
CREATE TABLE live_event(seq INTEGER PRIMARY KEY AUTOINCREMENT,tick_id TEXT REFERENCES live_tick,state TEXT NOT NULL,step TEXT NOT NULL,message TEXT NOT NULL,created_at TEXT NOT NULL);
CREATE TABLE live_result(id TEXT PRIMARY KEY,tick_id TEXT NOT NULL REFERENCES live_tick,task_id TEXT NOT NULL REFERENCES forecast_task,model_id TEXT NOT NULL REFERENCES forecast_model,baseline_run_id TEXT REFERENCES forecast_run,input_json TEXT NOT NULL,input_hash TEXT NOT NULL,points_json TEXT NOT NULL,output_hash TEXT NOT NULL,called INTEGER NOT NULL,new_points INTEGER NOT NULL,same_numeric_input INTEGER NOT NULL,created_at TEXT NOT NULL,UNIQUE(tick_id,task_id));
CREATE TABLE live_baseline(day TEXT NOT NULL,task_id TEXT NOT NULL,run_id TEXT NOT NULL REFERENCES forecast_run,PRIMARY KEY(day,task_id));
"""

def location():
    return Path(os.environ.get('CECEP_LIVE_PREDICTION_DB',str(e.DB.parent/'january_live'/'stream.sqlite3'))).resolve()

def open_db(readonly=False):
    p=location()
    c=sqlite3.connect(p.as_uri()+('?mode=ro' if readonly else '?mode=rw'),uri=True,timeout=20)
    c.row_factory=sqlite3.Row;c.execute('PRAGMA foreign_keys=ON')
    if readonly:c.execute('PRAGMA query_only=ON')
    return c

def initialize(base=None,start_at=START,end_day=END_DAY):
    """One private data snapshot, not a copy per day or per browser."""
    p=location()
    if p.exists():
        with closing(open_db(True)) as existing:
            row=existing.execute("SELECT version,checksum FROM live_schema").fetchone()
            if not row or tuple(row)!=(1,hashlib.sha256(SCHEMA.encode()).hexdigest()):raise ValueError("连续预测底库版本不符，保留原库并停止新执行")
        return
    source=Path(base or e.DB).resolve()
    if not source.is_file():raise ValueError('已有公开数据底库尚未准备')
    import shutil
    p.parent.mkdir(parents=True,exist_ok=True)
    if p.parent.is_symlink() or not os.access(p.parent,os.W_OK):raise ValueError('连续预测目录不可写')
    if shutil.disk_usage(p.parent).free<source.stat().st_size*2+512*1024*1024:raise ValueError('连续预测存储空间不足')
    stamp=datetime.fromisoformat(start_at)
    if stamp.tzinfo is None or stamp.minute%15 or stamp.second or stamp.microsecond:raise ValueError('模拟起点须含时区并处于15分钟边界')
    with closing(sqlite3.connect(source.as_uri()+'?mode=ro',uri=True)) as src:
        src.row_factory=sqlite3.Row
        row=src.execute("SELECT b.id FROM processing_batch b JOIN simulation_source s ON s.source_version_id=b.source_version_id WHERE s.site_id='public-data-plant' AND s.protocol='existing_public21' ORDER BY b.rowid DESC LIMIT 1").fetchone()
        if not row:raise ValueError('没有已核验的公开数据输入版本')
        bid=row[0]
        dates=[r[0] for r in src.execute('SELECT DISTINCT trading_date FROM standard_interval WHERE batch_id=? AND trading_date>=? AND trading_date<=? ORDER BY trading_date',(bid,stamp.date().isoformat(),end_day))]
        expected=(datetime.fromisoformat(end_day).date()-stamp.date()).days+1
        if len(dates)!=expected:raise ValueError('模拟日期范围超出已有数据，不自动补造')
        counts=src.execute('SELECT trading_date,count(*) FROM standard_interval WHERE batch_id=? AND trading_date>=? AND trading_date<=? GROUP BY trading_date',(bid,stamp.date().isoformat(),end_day)).fetchall()
        if any(r[1]!=96 for r in counts):raise ValueError('模拟日期原生时段不完整，不自动补造')
        tmp=p.with_name('building_'+uuid4().hex+'.sqlite3')
        try:
            with closing(sqlite3.connect(tmp)) as dest:
                src.backup(dest);dest.executescript(SCHEMA)
                dest.execute('INSERT INTO live_schema VALUES(1,?)',(hashlib.sha256(SCHEMA.encode()).hexdigest(),))
                dest.execute('INSERT INTO live_config VALUES(?,?,?,?,?,?)',('january-live',bid,start_at,end_day,PERIOD,e.now()))
                dest.execute('INSERT INTO live_control(state,reason,actor,wall_at,created_at) VALUES(?,?,?,?,?)',('running','按用户要求启动一月历史数据连续预测','system:authorized_simulation',time.time(),e.now()))
                for table in ['live_config','live_control','live_tick','live_event','live_result','live_baseline']:
                    for op in ['UPDATE','DELETE']:
                        dest.execute(f"CREATE TRIGGER {table}_no_{op.lower()} BEFORE {op} ON {table} BEGIN SELECT RAISE(ABORT,'append-only {table}'); END")
                dest.commit()
            # Do not overwrite any prior run.
            os.link(tmp,p)
        finally:
            if tmp.exists():tmp.unlink()

def event(c,tid,state,step,message):
    c.execute('INSERT INTO live_event(tick_id,state,step,message,created_at) VALUES(?,?,?,?,?)',(tid,state,step,message,e.now()));c.commit()

def state(c):
    return c.execute('SELECT * FROM live_control ORDER BY seq DESC LIMIT 1').fetchone()

def _scope(c,bid,day,cutoff):
    with c:sid=scopes.ensure(scopes.BusinessScope(day,cutoff),c,bid)
    return sid

def _model_call(prepared,predict):
    """A real weight invocation, even when a previous input happens to be equal."""
    indices=prepared['allowed']
    if not indices:return {},False
    output=predict(prepared['model']['payload'],{k:v[indices] for k,v in prepared['data'].items()})
    if len(output)!=len(indices) or not np.isfinite(output).all():raise ValueError('已有模型输出无效')
    grid=tc.slots(prepared['task'])
    return {grid[i]:float(v) for i,v in zip(indices,output)},True

class LivePredictionAgent:
    """Bounded tools: release -> prepare -> invoke -> persist -> pair; no LLM gates."""
    def __init__(self,c,model_lookup=None,predict=None):
        from .learning import predict_payload
        self.c=c;self.model_lookup=model_lookup or prediction.frozen_model;self.predict=predict or predict_payload

    def execute(self,tick):
        c=self.c;config=c.execute('SELECT * FROM live_config').fetchone();bid=config['batch_id'];day=tick['target_day'];tid=tick['id']
        current=tick['simulated_at'];ahead=(datetime.fromisoformat(day)-timedelta(days=1)).replace(tzinfo=e.TZ,hour=9).isoformat()
        sid=_scope(c,bid,day,current);ahead_sid=_scope(c,bid,day,ahead)
        days=e.days_from_l1(c,bid,(datetime.fromisoformat(day)-timedelta(days=28)).date().isoformat(),day)
        event(c,tid,'running','release','按模拟截止读取既有记录，原始输入不改写')
        for task,spec in sorted(tc.TASKS.items(),key=lambda item:item[1]['intraday']):
            if c.execute('SELECT 1 FROM live_result WHERE tick_id=? AND task_id=?',(tid,task)).fetchone():continue
            with c:
                c.execute('INSERT OR IGNORE INTO forecast_task VALUES(?,?,?,?,?,?,?)',(task,spec['name'],spec['unit'],spec['target'],int(spec['hourly']),int(spec['intraday']),len(tc.slots(task))))
                model=self.model_lookup(c,task,day)
            base=None
            if spec['intraday']:
                row=c.execute('SELECT run_id FROM live_baseline WHERE day=? AND task_id=?',(day,prediction.PAIRS[task])).fetchone()
                if not row:raise ValueError('当日缺少已保存日前基线')
                base=row[0]
            prepared=prediction.prepare(c,sid if spec['intraday'] else ahead_sid,task,model,base,input_days=days)
            event(c,tid,'running','prepare:'+task,'实际特征矩阵已准备，未来观测已遮蔽')
            values,called=_model_call(prepared,self.predict)
            event(c,tid,'running','invoke:'+task,'已调用已有小模型权重' if called else '所需输入不足，未调用权重并保留基线')
            if not spec['intraday']:
                baseline=c.execute('SELECT run_id FROM live_baseline WHERE day=? AND task_id=?',(day,task)).fetchone()
                if not baseline:
                    # Persist one immutable day-ahead baseline using the already computed values.
                    grid=tc.slots(task)
                    result=prediction.execute(c,prepared,lambda payload,data:np.array([values[int(s)] for s in data['slots']]))
                    base=result['run_id']
                    with c:c.execute('INSERT INTO live_baseline VALUES(?,?,?)',(day,task,base))
                else:base=baseline[0]
            else:
                old=c.execute('SELECT points_json FROM live_result r JOIN live_tick t ON t.id=r.tick_id WHERE r.task_id=? AND t.target_day=? ORDER BY r.rowid DESC LIMIT 1',(task,day)).fetchone()
                old_points={p['slot']:p for p in json.loads(old[0])} if old else {}
                for i,p in enumerate(prepared['base_points']):
                    status=prepared['snapshot']['revision_states'][i]
                    if status!='revised':
                        values[p['slot']]=old_points[p['slot']]['prediction'] if status=='executed_baseline' and p['slot'] in old_points else p['prediction']
            if set(values)!=set(tc.slots(task)):raise ValueError('连续预测缺少输出点')
            dt=datetime.fromisoformat(day).replace(tzinfo=e.TZ);points=[]
            for i,slot in enumerate(tc.slots(task)):
                start=dt+timedelta(minutes=(slot-3 if spec['hourly'] else slot)*15)
                origin=prepared['snapshot']['revision_states'][i] if spec['intraday'] else 'day_ahead_recomputed'
                if spec['intraday'] and origin=='executed_baseline' and slot in old_points and old_points[slot]['origin'] in ('revised','issued_prediction'):origin='issued_prediction'
                issued=old_points[slot].get('issued_tick') if spec['intraday'] and origin=='issued_prediction' else tid if origin in ('revised','day_ahead_recomputed') else None
                points.append(dict(slot=slot,start=start.isoformat(),end=(start+timedelta(minutes=60 if spec['hourly'] else 15)).isoformat(),prediction=values[slot],origin=origin,issued_tick=issued))
            snap=prepared['snapshot'];ih=snap['model_input_hash']
            previous=c.execute('SELECT input_hash FROM live_result WHERE task_id=? ORDER BY rowid DESC LIMIT 1',(task,)).fetchone()
            with c:c.execute('INSERT INTO live_result VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',('live-result_'+e.digest([tid,task])[:28],tid,task,model['id'],base,e.enc(snap),ih,e.enc(points),e.digest(points),int(called),len(prepared['allowed']),int(previous is not None and previous[0]==ih),e.now()))
            event(c,tid,'succeeded','persist:'+task,'预测版本与实际输入已保存；同输入重算也明确留痕')
        event(c,tid,'succeeded','tick','本轮六任务处理完成')

def drive(c,wall=None,model_lookup=None,predict=None):
    """One quarter per 900 real seconds; restart resumes, never backfills in a burst."""
    wall=time.time() if wall is None else wall
    ctl=state(c)
    if ctl['state']!='running':return
    last=c.execute('SELECT * FROM live_tick ORDER BY ordinal DESC LIMIT 1').fetchone()
    status=c.execute("SELECT * FROM live_event WHERE tick_id=? AND step='tick' ORDER BY seq DESC LIMIT 1",(last['id'],)).fetchone() if last else None
    incomplete=last is not None and (not status or status['state']!='succeeded')
    if incomplete:
        newest=c.execute('SELECT created_at FROM live_event WHERE tick_id=? ORDER BY seq DESC LIMIT 1',(last['id'],)).fetchone()
        if newest and wall-datetime.fromisoformat(newest[0].replace('Z','+00:00')).timestamp()<30:return
        tick=last
    else:
        anchor=max(last['wall_started'],ctl['wall_at']) if last else 0
        if last and wall<anchor+PERIOD:return
        config=c.execute('SELECT * FROM live_config').fetchone()
        simulated=datetime.fromisoformat(last['simulated_at'])+timedelta(minutes=15) if last else datetime.fromisoformat(config['start_at'])
        if simulated.date().isoformat()>config['end_day']:
            # Keep the service alive and finish revealing final-day actuals after the delay.
            finish=datetime.fromisoformat(config['end_day']).replace(tzinfo=e.TZ)+timedelta(days=1,hours=1)
            if simulated>=finish:
                with c:c.execute('INSERT INTO live_control(state,reason,actor,wall_at,created_at) VALUES(?,?,?,?,?)',('finished','已有一月资料播放完毕，服务待命，不生成新日期数据','system:simulation_agent',wall,e.now()))
            else:
                with c:c.execute('INSERT INTO live_tick VALUES(?,?,?,?,?,?)',('live_'+uuid4().hex,(last['ordinal']+1),simulated.isoformat(),config['end_day'],wall,e.now()))
                pending=c.execute('SELECT * FROM live_tick ORDER BY ordinal DESC LIMIT 1').fetchone()
                event(c,pending['id'],'succeeded','tick','等待最后时段实际揭示，未执行超出数据范围的新预测')
            return
        tid='live_'+uuid4().hex
        with c:c.execute('INSERT INTO live_tick VALUES(?,?,?,?,?,?)',(tid,last['ordinal']+1 if last else 1,simulated.isoformat(),simulated.date().isoformat(),wall,e.now()))
        tick=c.execute('SELECT * FROM live_tick WHERE id=?',(tid,)).fetchone()
    try:LivePredictionAgent(c,model_lookup,predict).execute(tick)
    except Exception as exc:
        import logging
        logging.getLogger(__name__).exception('January simulation model execution failed')
        c.rollback();event(c,tick['id'],'failed','tick','本轮模型执行未完成，请核对既有模型与输入；成功版本保留，系统稍后重试')

def tick():
    """Called by the existing persistent replay supervisor, not by browser timers."""
    if os.environ.get('CECEP_JANUARY_LIVE','1')!='1' or not e.DB.is_file():return
    from .replay_runtime import lock
    try:
        with lock('january-live',wait=0):
            initialize()
            with closing(open_db()) as c:
                drive(c)
                from .live_business import sync
                sync(c)
    except (ValueError,OSError,sqlite3.Error):return

def context(task_id=None,selected_tick=None):
    if not location().is_file():return dict(state='starting',tick_state='starting',tasks=[],history=[],events=[],selected_tick=None,message='正在准备一月连续预测输入')
    if task_id is not None:tc.spec(task_id)
    with closing(open_db(True)) as c:
        cfg=dict(c.execute('SELECT * FROM live_config').fetchone());ctl=dict(state(c))
        latest=c.execute('SELECT * FROM live_tick ORDER BY ordinal DESC LIMIT 1').fetchone()
        history=[dict(r) for r in c.execute("SELECT t.id,t.ordinal,t.simulated_at,t.target_day,t.created_at FROM live_tick t WHERE (SELECT state FROM live_event WHERE tick_id=t.id AND step='tick' ORDER BY seq DESC LIMIT 1)='succeeded' AND (SELECT count(*) FROM live_result WHERE tick_id=t.id)=6 ORDER BY ordinal DESC LIMIT 2000")]
        chosen=c.execute('SELECT * FROM live_tick WHERE id=?',(selected_tick,)).fetchone() if selected_tick else c.execute("SELECT t.* FROM live_tick t WHERE (SELECT state FROM live_event WHERE tick_id=t.id AND step='tick' ORDER BY seq DESC LIMIT 1)='succeeded' AND (SELECT count(*) FROM live_result WHERE tick_id=t.id)=6 ORDER BY ordinal DESC LIMIT 1").fetchone()
        if selected_tick and (not chosen or c.execute('SELECT count(*) FROM live_result WHERE tick_id=?',(selected_tick,)).fetchone()[0]!=6):raise ValueError('所选预测版本不存在或尚未完整保存')
        simulated=latest['simulated_at'] if latest else cfg['start_at']
        if ctl['state']=='finished':simulated=(datetime.fromisoformat(cfg['end_day']).replace(tzinfo=e.TZ)+timedelta(days=1,hours=1)).isoformat()
        visible_end=datetime.fromisoformat(simulated)-timedelta(hours=1)
        tasks=[]
        if chosen:
            actual_rows=e.days_from_l1(c,cfg['batch_id'],chosen['target_day'],chosen['target_day']).get(chosen['target_day'],{})
            for task,spec in tc.TASKS.items():
                r=c.execute('SELECT * FROM live_result WHERE tick_id=? AND task_id=?',(chosen['id'],task)).fetchone()
                points=json.loads(r['points_json']) if r else []
                for point in points:
                    visible=datetime.fromisoformat(point['end'])<=visible_end
                    point['actual']=tc.target(task,actual_rows,point['slot']) if visible else None
                    point['actual_state']='paired' if point['actual'] is not None else 'source_missing' if visible else 'not_yet_visible'
                    point['error']=point['prediction']-point['actual'] if point['actual'] is not None else None
                errors=[p['error'] for p in points if p['error'] is not None]
                model=c.execute('SELECT name FROM forecast_model WHERE id=?',(r['model_id'],)).fetchone() if r else None
                tasks.append(dict(key=task,name=spec['name'].replace('区域',''),unit=spec['display_unit'],hourly=spec['hourly'],intraday=spec['intraday'],model_name=model[0] if model else None,called=bool(r['called']) if r else False,new_points=r['new_points'] if r else 0,same_numeric_input=bool(r['same_numeric_input']) if r else False,called_at=r['created_at'] if r else None,paired_points=len(errors),missing_actual_points=sum(p['actual_state']=='source_missing' for p in points),call_reason='已有输入满足，已实际调用权重' if r and r['called'] else '当前缺少完整近期参考，未调用日内权重；保留原预测或日前基线',mae=sum(abs(v) for v in errors)/len(errors) if errors else None,points=points))
        last_status=c.execute("SELECT state,message FROM live_event WHERE tick_id=? AND step='tick' ORDER BY seq DESC LIMIT 1",(latest['id'],)).fetchone() if latest else None
        event_tick=chosen['id'] if selected_tick and chosen else latest['id'] if latest else None
        events=[dict(r) for r in c.execute('SELECT state,step,message,created_at FROM live_event WHERE tick_id=? ORDER BY seq DESC LIMIT 24',(event_tick,))]
        next_due=max(latest['wall_started'],ctl['wall_at'])+PERIOD if latest and ctl['state']=='running' else None
        return dict(state=ctl['state'],tick_state=last_status['state'] if last_status else 'starting',message=last_status['message'] if last_status else '等待第一轮模型执行',source_mode='public_reference',scenario='january_wall_clock_simulation',start_at=cfg['start_at'],end_day=cfg['end_day'],period_seconds=PERIOD,simulated_at=simulated,observed_until=visible_end.isoformat(),next_due_epoch=next_due,server_epoch=time.time(),selected_tick=dict(chosen) if chosen else None,history=history,tasks=tasks,events=events,notice='已有2026年1月数据按模拟时间揭示；每15分钟调用已有权重，不训练、不造新数据。日前保持原信息口径，日内只修订输入支持的点。')

def inputs(tick_id,task_id,slot):
    tc.spec(task_id)
    with closing(open_db(True)) as c:
        r=c.execute('SELECT * FROM live_result WHERE tick_id=? AND task_id=?',(tick_id,task_id)).fetchone()
        if not r:raise ValueError('所选任务尚无保存输入')
        point=next((p for p in json.loads(r['points_json']) if p['slot']==slot),None)
        if not point:raise ValueError('所选时段不属于本任务')
        source=r;description='本轮此时段实际送入权重的输入'
        if point['origin']=='issued_prediction':
            source=c.execute('SELECT * FROM live_result WHERE tick_id=? AND task_id=?',(point['issued_tick'],task_id)).fetchone()
            if not source:raise ValueError('此前已发预测的输入快照缺失，不能用最新输入替代')
            description='此前已发预测的原输入；本轮只保留原值'
        if point['origin'] in ('unsupported_baseline','executed_baseline'):
            source=c.execute('SELECT input_json,model_id FROM forecast_run WHERE id=?',(r['baseline_run_id'],)).fetchone()
            if not source:raise ValueError('该点所沿用的日前基线输入缺失')
            description='该点未调用日内模型，展示实际采用的日前基线输入'
        snap=json.loads(source['input_json']);grid=snap['slots']
        from .operating_imports import FEATURE_LABELS
        i=grid.index(slot)
        model=c.execute('SELECT name FROM forecast_model WHERE id=?',(source['model_id'],)).fetchone()
        return dict(task_name=tc.spec(task_id)['name'],model_name=model[0] if model else '原保存模型',slot=slot,information_cutoff=snap['information_cutoff'],availability=snap['availability'],features=[dict(name=FEATURE_LABELS.get(n,'历史派生输入'),value=snap['x'][i][j]) for j,n in enumerate(snap['features'])],notice=description+'；保存快照不随新数据改写。')

def control(action,reason,actor):
    if action not in ('pause','resume') or not reason.strip():raise ValueError('请选择有效操作并说明依据')
    from .replay_runtime import lock
    with lock('january-live'):
        with closing(open_db()) as c:
            ctl=state(c)
            if ctl['state']=='finished':raise ValueError('已有资料范围已结束，保留历史，不自动重开')
            wanted='paused' if action=='pause' else 'running'
            if ctl['state']!=wanted:
                with c:c.execute('INSERT INTO live_control(state,reason,actor,wall_at,created_at) VALUES(?,?,?,?,?)',(wanted,reason,actor,time.time(),e.now()))
    return dict(saved=True)
