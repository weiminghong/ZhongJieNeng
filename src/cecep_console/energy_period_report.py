"""Period review reports reference immutable samples, independently of plan editing."""
from datetime import datetime,timedelta,date,timezone
from pathlib import Path
import calendar,hashlib,json,math,threading
from .energy_store import opened,encoded,digest,ident,now,source,action,check_migration_sequence
from .energy_contracts import instant
from .knowledge_core import require_role

SECTIONS={'prediction':'预测与修正','adoption':'方案与人工调整','risk':'风险与处置','settlement':'金额与结算','improvement':'问题与改进','experience':'可留存经验'}
STAGES=['汇总记录','计算效果','核对处置','形成报告']

REPORT_SQL = Path(__file__).with_name('review_report_sql')


def initialize(path):
    files = sorted(REPORT_SQL.glob('[0-9]*_*.sql'))
    versions = [int(f.name.split('_', 1)[0]) for f in files]

    with opened(path, write=True) as c:
        exists = c.execute("SELECT 1 FROM sqlite_master WHERE name='energy_report_migration'").fetchone()
        rows = list(c.execute('SELECT * FROM energy_report_migration ORDER BY version')) if exists else []
        check_migration_sequence(versions, [r['version'] for r in rows], exists, '复盘报告')
        for version, file in enumerate(files, 1):
            sql = file.read_text(encoding='utf-8')
            sha = hashlib.sha256(sql.encode()).hexdigest()
            if version <= len(rows):
                if rows[version - 1]['checksum'] != sha:
                    raise ValueError(f'复盘报告结构版本不一致，请核对第{version}版')
                continue
            # executescript 会先提交当前事务。逐条执行以保留初始化锁及触发器正文。
            import sqlite3
            buffer = ''
            for char in sql:
                buffer += char
                if char == ';' and sqlite3.complete_statement(buffer):
                    c.execute(buffer)
                    buffer = ''
            if buffer.strip():
                c.execute(buffer)
            c.execute('INSERT INTO energy_report_migration VALUES(?,?)', (version, sha))

def bounds(period,selected):
    try:d=date.fromisoformat(selected)
    except (ValueError,TypeError):raise ValueError('请选择有效复盘日期') from None
    if period=='day':a,b=d,d+timedelta(days=1)
    elif period=='week':a=d-timedelta(days=d.weekday());b=a+timedelta(days=7)
    elif period=='month':a=d.replace(day=1);b=a+timedelta(days=calendar.monthrange(a.year,a.month)[1])
    else:raise ValueError('请选择日、周或月复盘')
    return a.isoformat()+'T00:00:00+00:00',b.isoformat()+'T00:00:00+00:00'

def authorize(access,sid,write=False):
    require_role(access,'editor' if write else 'reader')
    if 'internal' not in access.visibilities or not ({'*','energy_project',sid}&set(access.scopes)):raise PermissionError('当前身份无权访问此来源的复盘报告')

def normalize(c,body):
    if not isinstance(body,dict) or set(body)-{'source_id','period','date','observed_until','mode','simulation_id'}:raise ValueError('复盘请求含无效字段')
    if not isinstance(body.get('source_id'),str) or not body['source_id'].strip():raise ValueError('请选择明确的数据来源')
    src=source(c,body.get('source_id'));a,b=bounds(body.get('period'),body.get('date'));observed=instant(body.get('observed_until'))
    coverage=c.execute('SELECT min(start_at),max(end_at) FROM energy_interval WHERE source_id=?',(src['id'],)).fetchone()
    last_day=(datetime.fromisoformat(coverage[1])-timedelta(microseconds=1)).date().isoformat() if coverage[1] else ''
    if not coverage[0] or not coverage[0][:10]<=body['date']<=last_day:raise ValueError('请选择资料覆盖范围内的日期')
    if observed<=a or observed>b:raise ValueError('观察截止须位于所选期间内')
    mode=body.get('mode','reconstruction')
    if mode not in ('reconstruction','strict'):raise ValueError('复盘模式不正确')
    sid=body.get('simulation_id')
    if sid:
        from .energy_simulation import get_session,get_state
        session,state=get_session(c,sid),get_state(c,sid)
        from .energy_wallclock import metadata as wall_metadata
        from .energy_simulation import now as simulation_now
        wall=wall_metadata(session,simulation_now())
        limit=(wall['source_now'] if wall['is_current_cycle'] else session['policy']['end']) if wall else state['business_time']
        if session['source_id']!=src['id'] or observed>instant(limit):raise ValueError('观察截止越过本轮模拟时钟或来源不一致')
        if not a[:10]<=session['day']<b[:10]:raise ValueError('所选期间不包含本轮业务日')
    return {'source_id':src['id'],'period':body['period'],'period_start':a,'period_end':b,'observed_until':observed,'mode':mode,'simulation_id':sid}

def enqueue(path,body,actor,key,access):
    with opened(path,write=True) as c:
        scope=normalize(c,body);authorize(access,scope['source_id'],True)
        if actor!=access.principal:raise PermissionError('复盘操作身份不一致')
        old=c.execute('SELECT * FROM energy_period_report_job WHERE request_key=?',(key,)).fetchone()
        if old:
            prior=json.loads(old['payload_json']);prior.pop('_forecast_snapshot',None)
            prior.pop('_business_snapshot',None)
            prior.pop('_plan_business_snapshot',None)
            prior.pop('_adoption_snapshot',None)
            if old['actor']!=actor or prior!=scope:raise ValueError('该操作标记已用于其他复盘范围')
            return {'job_id':old['id']}
        from .energy_period_forecasts import capture
        scope['_forecast_snapshot']=capture(c,scope)
        from .energy_evaluation_policy import current as evaluation_policy
        scope['_forecast_snapshot']['evaluation_policy']=evaluation_policy(c,scope['source_id'])
        from .energy_strategy import capture as capture_strategies
        sessions=scope['_forecast_snapshot']['coverage_days']['sessions']
        scopes=[{**scope,'simulation_id':sid,'period_start':bounds('day',day)[0],'period_end':bounds('day',day)[1],
                 'observed_until':min(bounds('day',day)[1],scope['observed_until'])}
                for day,sid in sorted(sessions.items()) if day<=scope['observed_until'][:10]] if sessions and scope['period']!='day' else [scope]
        scope['_forecast_snapshot']['strategy_evaluations']=[x for part in scopes for x in capture_strategies(c,part)]
        from .energy_business_records import capture as capture_business
        from .energy_plan_business import capture as capture_plan_business
        scope['_plan_business_snapshot']=[x for part in scopes for x in capture_plan_business(c,part)]
        scope['_business_snapshot']=capture_business(c,scope)
        from .energy_monitor_policy import capture as capture_monitor
        scope['_forecast_snapshot']['monitor']=capture_monitor(c,scope)
        from .energy_feedback_trial import capture_replays
        scope['_forecast_snapshot']['offer_replays']=[x for part in scopes for x in capture_replays(c,part)]
        # Use a single transaction for the chosen adoption, evidence and risk
        # handling. Worker startup time must not change a queued report.
        failures=[];selected=[];excluded=[]
        for part in scopes:
            failures.extend(prepare_snapshots(c,part,actor))
            paired,missing,_=collect(c,part,allow_empty=True)
            selected.extend(paired);excluded.extend(missing)
        scope['_adoption_snapshot']={'selected':selected,'excluded':excluded,'failures':failures,
            'event_max':c.execute('SELECT coalesce(max(id),0) FROM energy_action').fetchone()[0]}
        job=ident('period_report_job');stamp=now()
        c.execute("INSERT INTO energy_period_report_job VALUES(?,?,?,?,?,?,'pending',0,NULL,NULL,NULL)",(job,stamp,actor,scope['source_id'],key,encoded(scope)))
        c.execute('INSERT INTO energy_period_report_event(job_id,at,stage,state,message) VALUES(?,?,0,?,?)',(job,stamp,'pending','复盘范围已保存'))
        return {'job_id':job}

def collect(c,scope,*,allow_empty=False):
    effective=None
    if scope['simulation_id']:
        from .energy_simulation_effects import adoption_map
        effective=adoption_map(c,scope['simulation_id'])
    rows=c.execute('SELECT r.*,p.source_id,p.day,p.mode,p.version,p.analysis_json,p.points_json FROM energy_review r JOIN energy_plan p ON p.id=r.plan_id JOIN energy_archive a ON a.plan_id=p.id WHERE p.source_id=? AND p.mode=? AND p.day>=? AND p.day<? AND r.observed_until<=? ORDER BY r.observed_until DESC,r.rowid DESC',(scope['source_id'],scope['mode'],scope['period_start'][:10],scope['period_end'][:10],scope['observed_until'])).fetchall()
    per_plan={}
    for row in rows:
        if row['plan_id'] in per_plan:continue
        analysis=json.loads(row['analysis_json'])
        if analysis.get('material_excluded'):continue
        bound=c.execute("SELECT detail FROM energy_action WHERE kind='simulation_bundle_bound' AND object_id=(SELECT bundle_id FROM energy_plan WHERE id=?) ORDER BY id LIMIT 1",(row['plan_id'],)).fetchone()
        if scope['simulation_id']:
            if not bound or json.loads(bound['detail']).get('session_id')!=scope['simulation_id']:continue
        elif bound:continue
        per_plan[row['plan_id']]=dict(row)
    choices={}
    for row in per_plan.values():
        for sample in json.loads(row['samples_json']):
            start,end=sample['start'],sample['end']
            if start<scope['period_start'] or end>scope['observed_until']:continue
            if effective is not None and (not effective.get(start) or effective[start]['plan_id']!=row['plan_id']):continue
            choices.setdefault(start,[]).append({'sample':sample,'plan_id':row['plan_id'],'review_id':row['id'],'version':row['version'],'observed_until':row['observed_until']})
    selected=[];excluded=[]
    for start,items in sorted(choices.items()):
        if len(items)!=1:excluded.append({'start':start,'reason':'存在多份归档研究方案，缺逐时生效映射，未自动取末版'});continue
        sample=items[0]['sample']
        paired=any(all(isinstance(sample.get(k),(int,float)) and not isinstance(sample.get(k),bool) and math.isfinite(sample[k]) for k in pair) for pair in [('model_pv','pv_actual'),('baseline_price','day_price_actual'),('model_price','price_actual'),('spread','spread_actual')])
        if not paired:excluded.append({'start':start,'reason':'本小时没有独立实际与预测的有效配对'});continue
        selected.append(items[0])
    if not selected and not allow_empty:raise ValueError('当前范围没有可唯一配对的方案采用记录')
    return selected,excluded,per_plan

def prepare_snapshots(c,scope,actor):
    """Generate numerical observation snapshots through the existing workflow."""
    from .energy_workflow import review
    candidates=[dict(r) for r in c.execute('SELECT p.id,p.bundle_id,p.source_id,p.day,p.mode,p.cutoff_at FROM energy_plan p JOIN energy_archive a ON a.plan_id=p.id WHERE p.source_id=? AND p.mode=? AND p.day>=? AND p.day<?',(scope['source_id'],scope['mode'],scope['period_start'][:10],scope['period_end'][:10]))]
    failures=[]
    for plan in candidates:
        bound=c.execute("SELECT detail FROM energy_action WHERE kind='simulation_bundle_bound' AND object_id=? ORDER BY id LIMIT 1",(plan['bundle_id'],)).fetchone()
        if scope['simulation_id']:
            if not bound or json.loads(bound['detail']).get('session_id')!=scope['simulation_id']:continue
        elif bound:continue
        end=bounds('day',plan['day'])[1];observed=min(scope['observed_until'],end)
        if observed<=bounds('day',plan['day'])[0]:continue
        body={'source_id':plan['source_id'],'day':plan['day'],'cutoff':plan['cutoff_at'],'mode':plan['mode'],'observed_until':observed}
        try:
            review(c,plan['id'],body,actor)
        except ValueError as exc:failures.append({'plan_id':plan['id'],'reason':str(exc)})
    return failures

def _stats(samples,left,right,actual):
    rows=[s for s in samples if all(isinstance(s.get(k),(int,float)) and not isinstance(s.get(k),bool) and math.isfinite(s[k]) for k in [left,right,actual])]
    if not rows:return {'count':0,'before_mae':None,'after_mae':None,'change':None}
    before=sum(abs(s[left]-s[actual]) for s in rows)/len(rows);after=sum(abs(s[right]-s[actual]) for s in rows)/len(rows)
    return {'count':len(rows),'before_mae':before,'after_mae':after,'change':after-before}

def calculate(c,scope,selected,excluded,plans,forecasts=None,event_max=2**63-1):
    samples=[r['sample'] for r in selected];metrics={}
    for key,left,right,actual,unit in [('power_revision','baseline_pv','updated_pv','pv_actual','MW'),('power_adoption','model_pv','pv','pv_actual','MW'),('price_revision','baseline_price','updated_price','rt_price_actual','美元/MWh'),('price_adoption','model_price','price','price_actual','美元/MWh'),('day_price','baseline_price','baseline_price','day_price_actual','美元/MWh'),('spread','spread','spread','spread_actual','美元/MWh')]:metrics[key]={**_stats(samples,left,right,actual),'unit':unit}
    from .energy_adoption_effects import changed, comparisons
    metrics.update(comparisons(samples,_stats))
    manual=[r for r in selected if any(changed(r['sample'],field) for field in ('pv','price'))]
    ids={r['plan_id'] for r in selected};risks={};handled=set();handling={}
    for pid in ids:
        report=json.loads(plans[pid]['analysis_json']).get('adopted_risk') or {}
        for w in report.get('warnings',[]):
            if any(r['plan_id']==pid and r['sample']['start']==w.get('start') for r in selected):risks[(pid,w['key'])]=w
        for row in c.execute("SELECT at,detail FROM energy_action WHERE kind='adopted_plan_risk_handled_v1' AND object_id=? AND id<=? ORDER BY id",(pid,event_max)):
            item=json.loads(row['detail']);key=(pid,item.get('risk_key'));handled.add(key)
            from .energy_plan_risk import ACTION_STATES
            handling[key]={'at':row['at'],'state_name':ACTION_STATES.get(item.get('state'),'已记录意见'),'reason':item.get('reason')}
    count=len(selected);expected=int((datetime.fromisoformat(scope['period_end'])-datetime.fromisoformat(scope['period_start'])).total_seconds()/3600)
    def number(v,unit=''):return '缺共同样本' if v is None else f'{v:.2f} {unit}'.strip()
    pv=metrics['power_revision'];adopt=metrics['power_manual'];pending=len(set(risks)-handled)
    sections=[{'key':'prediction','name':'预测与修正','rows':[{'label':'功率修正','text':number(pv['before_mae'],'MW')+' → '+number(pv['after_mae'],'MW')},{'label':'共同样本','text':str(pv['count'])+'小时'},{'label':'其他目标','text':'日前价格、实时参考、直接价差分别核对'}]},
      {'key':'adoption','name':'方案与人工调整','rows':[{'label':'采用范围','text':str(len(ids))+'份归档对象 · '+str(len(manual))+'个有人工调整时段'},{'label':'人工效果','text':number(adopt['change'],'MW')+'（平均绝对误差变化）'},{'label':'口径','text':'逐时生效采用记录' if scope['simulation_id'] else '唯一归档研究对象；不代表正式执行履历'}]},
      {'key':'risk','name':'风险与处置','rows':[{'label':'风险记录','text':str(len(risks))+'项同点触发'},{'label':'处理记录','text':str(len(set(risks)&handled))+'项已记录，'+str(pending)+'项未登记处理'},{'label':'边界','text':'记录意见不等于解除风险'}]},
      {'key':'settlement','name':'金额与结算','rows':[{'label':'正式资料','text':'计量、费用、权益及账单未绑定本报告'},{'label':'正式净额','text':'—'},{'label':'研究估算','text':'按固定方案单独查看，不累计多轮预测金额'}]},
      {'key':'improvement','name':'问题与改进','rows':[{'label':'未计入小时','text':str(expected-count)+'个期间小时未计入'},{'label':'排除时段','text':str(len(excluded))+'个小时排除，原因以原记录为准'},{'label':'建议','text':'核对退化时段和缺失依据后登记改进事项'}]},
      {'key':'experience','name':'可留存经验','rows':[{'label':'范围','text':str(count)+'个已配对小时'},{'label':'状态','text':'待人工选择与确认'},{'label':'使用','text':'记录适用条件，不自动采用或训练'}]}]
    risk_records=[{'start':w.get('start'),'end':w.get('end'),'name':w['name'],'text':w['text'],'handling':handling.get(key)} for key,w in sorted(risks.items(),key=lambda item:(item[1].get('start') or '',item[1]['name'],item[0]))]
    result={'sections':sections,'metrics':metrics,'covered_hours':count,'expected_hours':expected,'excluded':excluded,'risk_count':len(risks),'pending_risks':pending,'risk_records':risk_records,'manual_hours':len(manual),'formal_net':None,'scope':scope,'summary':'已汇总固定复盘样本，请核对模型修正、人工采用和未闭环事项。'}
    if forecasts is not None:
        from .energy_period_forecasts import paired_hours,number
        raw=forecasts['points'];paired=paired_hours(raw)
        for key,left,right,actual,unit in [('power_day','baseline_pv','baseline_pv','pv_actual','MW'),('power_revision','baseline_pv','updated_pv','pv_actual','MW'),('price_revision','baseline_price','updated_price','rt_price_actual','美元/MWh'),('day_price','baseline_price','baseline_price','day_price_actual','美元/MWh'),('spread','spread','spread','spread_actual','美元/MWh')]:
            metrics[key]={**_stats(raw,left,right,actual),'unit':unit}
        result.update(protocol='forecast_and_optional_adoption_v2',forecast_snapshot=forecasts,adoption_hours=count,
            covered_hours=paired or count,scope_kind='forecast_with_adoption' if selected and paired else 'forecast_only' if paired else 'adoption_only' if selected else 'quality_only',
            prediction_hours=sum(any(number(p.get(k)) is not None for k in ('baseline_pv','updated_pv','baseline_price','updated_price')) for p in raw),
            actual_hours=sum(any(number(p.get(k)) is not None for k in ('pv_actual','day_price_actual','rt_price_actual')) for p in raw),
            summary='已按保存预测与实际观测形成复盘，方案采用和人工处置作为可选补充。')
        sections[0]['rows']=[{'label':'复盘输入','text':'已保存模型预测与合格实际，不要求先建方案'},{'label':'共同样本','text':str(paired)+'小时'}]
        span=forecasts.get('coverage_days')
        if span and scope['period']!='day':
            sections[0]['rows'].append({'label':'截至观察日','text':f"应有 {len(span['expected_days'])} 天，实测 {len(span['observed_days'])} 天，配对 {len(span['paired_days'])} 天"})
            if span['unpaired_days']:sections[0]['rows'].append({'label':'未配对日期','text':'、'.join(span['unpaired_days'])})
        if not selected:
            sections[1]['rows']=[{'label':'方案记录','text':'本报告未使用方案采用记录；预测复盘已独立完成'}]
        sections[4]['rows'][0]={'label':'未配对小时','text':str(expected-result['covered_hours'])+'个期间小时尚无合格预测与实际配对'}
        sections[5]['rows'][0]={'label':'范围','text':str(result['covered_hours'])+'个已配对小时'}
    return result

def _stage(path,job,lease,stage,message):
    with opened(path,write=True) as c:
        changed=c.execute("UPDATE energy_period_report_job SET stage=? WHERE id=? AND state='running' AND lease_until=?",(stage,job['id'],lease)).rowcount
        if not changed:raise ValueError('报告任务执行权已变化')
        c.execute('INSERT INTO energy_period_report_event(job_id,at,stage,state,message) VALUES(?,?,?,?,?)',(job['id'],now(),stage,'running',message))

def run_one(path,*,job_id=None):
    from .energy_runtime import task_access
    with opened(path,write=True) as c:
        requested=' AND id=?' if job_id is not None else ''
        row=c.execute("SELECT * FROM energy_period_report_job WHERE (state='pending' OR (state='running' AND lease_until<?))"+requested+" ORDER BY rowid LIMIT 1",(now(),job_id) if job_id is not None else (now(),)).fetchone()
        if not row:return False
        job=dict(row);lease=(datetime.now(timezone.utc)+timedelta(minutes=5)).isoformat()
        c.execute("UPDATE energy_period_report_job SET state='running',lease_until=? WHERE id=?",(lease,job['id']))
    try:
        scope=json.loads(job['payload_json']);forecasts=scope.pop('_forecast_snapshot',None);business=scope.pop('_business_snapshot',None);business_plans=scope.pop('_plan_business_snapshot',[]);authorize(task_access(job['actor']),scope['source_id'],True)
        if business is None:
            from .energy_business_records import capture as capture_business
            with opened(path) as c:business=capture_business(c,scope,job['created_at'])
        if forecasts is None:
            from .energy_period_forecasts import capture
            with opened(path) as c:forecasts=capture(c,scope,job['created_at'])
        _stage(path,job,lease,0,'正在固定原复盘样本')
        frozen=scope.pop('_adoption_snapshot',None)
        if frozen is None:
            with opened(path,write=True) as c:
                failures=prepare_snapshots(c,scope,job['actor'])
                selected,excluded,plans=collect(c,scope,allow_empty=True)
            event_max=2**63-1
        else:
            selected,excluded,failures,event_max=(frozen[k] for k in ('selected','excluded','failures','event_max'))
            with opened(path) as c:
                plans={pid:c.execute('SELECT analysis_json FROM energy_plan WHERE id=?',(pid,)).fetchone()
                       for pid in {s['plan_id'] for s in selected}}
        _stage(path,job,lease,1,'正在计算同目标共同样本')
        with opened(path) as c:
            body=calculate(c,scope,selected,excluded,plans,forecasts,event_max)
            body['unpaired_plans']=failures
            for metric in body['metrics'].values():
                metric['minimum_samples']=((forecasts or {}).get('evaluation_policy') or {}).get('minimum_samples')
            if forecasts:
                from .energy_forecast_evaluation import evaluate
                body['forecast_diagnostics']=evaluate(c,forecasts)
                from .energy_market_diagnostics import summarize, evidence_coverage
                from .energy_feedback_trial import compute
                body['feedback']=compute(c,scope,forecasts)
                body['forecast_diagnostics']['market']=summarize(forecasts['points'],scope['observed_until'])
                body['forecast_diagnostics']['trace']=evidence_coverage(business_plans,scope['observed_until'])
        _stage(path,job,lease,2,'已核对采用版本及风险处理记录')
        labels={'power_day':'日前功率独立误差','power_revision':'日前与日内功率修正比较','power_adoption':'模型功率与人工采用比较','price_revision':'同一实时价格目标的修正比较','price_adoption':'实时价格人工采用比较','day_price':'日前价格独立误差','spread':'直接价差独立误差'}
        labels.update(power_adoption='模型功率与全部采用值',price_adoption='模型价格与全部采用值',
                      power_manual='功率人工修改前后',price_manual='价格人工修改前后',price_anchor='出清价自动换锚前后')
        facts=[{'id':'report-'+k,'kind':'relationship','name':labels[k],'text':encoded(v),'value':None,'unit':v['unit'],'start':None} for k,v in body['metrics'].items()]
        facts.append({'id':'report-scope','kind':'scope','name':'本期复盘范围','text':encoded({'coverage':body['covered_hours'],'risks':body['risk_count'],'pending':body['pending_risks'],'money':'正式金额缺依据'}),'value':None,'unit':'','start':None})
        if business_plans:
            from .energy_plan_business import grounding
            for i,item in enumerate(business_plans[:6]):facts.append({'id':'report-business-'+str(i),'kind':'relationship','name':'固定采用方案与执行关联','text':grounding(item['archive'].get('draft'))[:1600]+'；业务对象：'+item.get('execution_context',{}).get('object_name','')+'；已关联执行原件 '+str(len(item['executions']))+' 份；原件声明未核验，不作正式结算。','value':None,'unit':'','start':None})
            for i,item in enumerate(business_plans[:6]):
                for calculation in item.get('calculations',[])[:3]:
                    facts.append({'id':'report-calculation-'+calculation['id'],'kind':'research_calculation','name':'固定业务核算回执',
                                  'text':encoded({'phase':calculation['phase'],'program':calculation['program'],'totals':calculation['totals'],
                                                  'parameters':calculation['parameters'],'formal_net':None}),
                                  'value':None,'unit':'人民币' if calculation.get('currency')=='CNY' else '美元','start':None})
        _stage(path,job,lease,3,'正在形成有依据的报告结论')
        from .energy_guidance import analyze
        from .energy_report_instances import candidates
        body['business_records']=business or [];body['business_plans']=business_plans
        body['strategy_evaluations']=(forecasts or {}).get('strategy_evaluations',[])
        instance_inputs=candidates(body)
        for index,item in enumerate(instance_inputs):
            fid='report-instance-'+str(index)
            facts.append({'id':fid,'kind':'relationship','name':item['title'],'text':encoded(item['facts']),'value':None,'unit':'','start':None})
            item['evidence']=[fid]+[x for x in item['evidence'] if any(f['id']==x for f in facts)]
        def checkpoint(token,value):
            # Durable batches are reusable only for this principal and identical frozen evidence.
            nonlocal lease
            authorize(task_access(job['actor']),scope['source_id'],True)
            key=digest([job['actor'],scope['source_id'],token])
            with opened(path,write=True) as c:
                next_lease=(datetime.now(timezone.utc)+timedelta(minutes=5)).isoformat()
                if not c.execute("""UPDATE energy_period_report_job SET lease_until=?
                        WHERE id=? AND state='running' AND lease_until=?""",(next_lease,job['id'],lease)).rowcount:
                    raise ValueError('复盘生成任务已交接')
                row=c.execute("""SELECT detail FROM energy_action WHERE kind='report_batch_verified_v1'
                                 AND object_id=? AND actor=? ORDER BY id DESC LIMIT 1""",(key,job['actor'])).fetchone()
                cached=json.loads(row[0]) if row else None
                if cached and cached.get('hash')!=digest(cached.get('result')):raise ValueError('复盘批次核验失败')
                if not cached and value is not None:
                    action(c,job['actor'],'report_batch_verified_v1',key,
                           {'result':value,'hash':digest(value),'source_id':scope['source_id'],'job_id':job['id']})
            lease=next_lease
            return cached['result'] if cached else None
        analysis=analyze(facts,{'purpose':'period_review','instances':instance_inputs,'scope':scope,'_checkpoint':checkpoint})
        body['analysis']=analysis;body['facts']=facts
        body['instances']=analysis.pop('instances',instance_inputs)
        if analysis.get('mode')=='deterministic_tools_only' and analysis.get('status')!='provider_failed':
            from .energy_report_brief import describe
            describe(body)
        body['instance_protocol']='structured_review_v1'
        if business:
            body['business_records']=business
            body['business_record_policy']='fixed_declarations_closed_measurement_intervals_v2'
            section=next(s for s in body['sections'] if s['key']=='settlement')
            section['rows'].insert(0,{'label':'已登记参考资料','text':str(len(business))+'条固定记录；原件、对象与可用性待核验，不参与正式收益计算'})
        if business_plans:body['business_plans']=business_plans
        if analysis.get('status')=='succeeded':body['summary']=analysis['summary']
        body['sections'][4]['agent_items']=analysis.get('recommendations',[])
        body['sections'][5]['agent_items']=analysis.get('counterview',[])
        authorize(task_access(job['actor']),scope['source_id'],True)
        with opened(path,write=True) as c:
            owner=c.execute('SELECT state,lease_until FROM energy_period_report_job WHERE id=?',(job['id'],)).fetchone()
            if owner['state']!='running' or owner['lease_until']!=lease:raise ValueError('报告执行权已变化，结果未写入其他任务')
            scope_hash=digest({k:v for k,v in scope.items() if k!='observed_until'});parent=c.execute('SELECT id,revision FROM energy_period_report WHERE scope_hash=? ORDER BY rowid DESC LIMIT 1',(scope_hash,)).fetchone();rid=ident('period_report');version=parent['revision']+1 if parent else 1
            body['input_refs']=[{k:r[k] for k in ('plan_id','review_id','version','observed_until')} for r in selected]
            content=digest(body);input_hash=digest({'forecasts':forecasts,'adoptions':selected,**({'business_records':business} if business else {}),**({'business_plans':business_plans} if business_plans else {})})
            c.execute('INSERT INTO energy_period_report VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(rid,job['id'],scope['source_id'],now(),job['actor'],scope['period'],scope['period_start'],scope['period_end'],scope['observed_until'],scope['mode'],scope['simulation_id'],version,parent['id'] if parent else None,scope_hash,input_hash,content,encoded(body)))
            from .energy_trade_reports import attach as attach_effects
            sessions=(forecasts or {}).get('coverage_days',{}).get('sessions',{})
            if scope.get('simulation_id') and scope['period'] in ('week','month') and sessions:
                for day,sid in sorted(sessions.items()):
                    if bounds('day',day)[0]<scope['observed_until']:
                        attach_effects(c,rid,dict(scope,simulation_id=sid),event_max,task_access(job['actor']))
            else:
                attach_effects(c,rid,scope,event_max,task_access(job['actor']))
            for r in selected:c.execute('INSERT INTO energy_period_report_input VALUES(?,?,?,?,?,?)',(rid,r['sample']['start'],r['sample']['end'],r['plan_id'],r['review_id'],digest(r['sample'])))
            c.execute("UPDATE energy_period_report_job SET state='succeeded',stage=4,result_id=?,lease_until=NULL WHERE id=?",(rid,job['id']))
            c.execute('INSERT INTO energy_period_report_event(job_id,at,stage,state,message) VALUES(?,?,4,?,?)',(job['id'],now(),'succeeded','数值报告已保存；文字分析状态单独标明'))
    except Exception as exc:
        message=str(exc) if isinstance(exc,(ValueError,PermissionError)) else '复盘生成未完成，请核对原样本与服务状态后重试'
        with opened(path,write=True) as c:
            c.execute("UPDATE energy_period_report_job SET state='failed',error=?,lease_until=NULL WHERE id=? AND lease_until=?",(message,job['id'],lease))
            c.execute('INSERT INTO energy_period_report_event(job_id,at,stage,state,message) VALUES(?,?,0,?,?)',(job['id'],now(),'failed',message))
    return True

def worker(path,stop):
    while not stop.is_set():
        try:active=run_one(path)
        except Exception:active=False
        stop.wait(1 if active else 3)

def detail(c,rid):
    row=c.execute('SELECT * FROM energy_period_report WHERE id=?',(rid,)).fetchone()
    if not row:raise ValueError('复盘报告不存在')
    d=dict(row);d['body']=json.loads(d.pop('body_json'));a=c.execute('SELECT * FROM energy_period_report_archive WHERE report_id=?',(rid,)).fetchone();d['archive']=dict(a) if a else None
    d['lessons']=[dict(r) for r in c.execute('SELECT * FROM energy_period_report_lesson WHERE report_id=?',(rid,))]
    for row in c.execute("SELECT at,actor,detail FROM energy_action WHERE kind='period_instance_lesson_confirmed_v1' AND object_id=? ORDER BY id",(rid,)):
        item=json.loads(row['detail']);d['lessons'].append({**item['body'],'id':item['lesson_id'],'report_id':rid,'confirmed_at':row['at'],'actor':row['actor']})
    return d

def report_evidence(c,report):
    """Resolve only immutable hours included in this report, never a latest review."""
    issues=[];selected=[];points=[]
    if digest(report['body'])!=report['content_hash']:
        return {'status':'unavailable','points':[],'issues':[{'start':None,'reason':'报告内容与原保存版本不一致'}]}
    inputs=c.execute('SELECT * FROM energy_period_report_input WHERE report_id=? ORDER BY start_at',(report['id'],)).fetchall()
    snapshots={}
    for item in inputs:
        if item['review_id'] not in snapshots:
            row=c.execute('SELECT r.plan_id,r.observed_until,r.samples_json,p.source_id,p.mode,p.version,p.purpose FROM energy_review r JOIN energy_plan p ON p.id=r.plan_id WHERE r.id=?',(item['review_id'],)).fetchone()
            snapshots[item['review_id']]=dict(row) if row else None
        snapshot=snapshots[item['review_id']]
        if not snapshot or snapshot['plan_id']!=item['plan_id'] or snapshot['source_id']!=report['source_id'] or snapshot['mode']!=report['mode']:
            issues.append({'start':item['start_at'],'reason':'原方案与固定复盘的关联无法核验'});continue
        candidates=[s for s in json.loads(snapshot['samples_json']) if s['start']==item['start_at']]
        if len(candidates)!=1 or candidates[0]['end']!=item['end_at'] or digest(candidates[0])!=item['sample_hash']:
            issues.append({'start':item['start_at'],'reason':'该时段的固定实际与预测样本无法核验'});continue
        if not report['period_start']<=item['start_at']<item['end_at']<=report['observed_until'] or snapshot['observed_until']>report['observed_until']:
            issues.append({'start':item['start_at'],'reason':'样本超出报告原观察范围'});continue
        sample=candidates[0]
        selected.append({'sample':sample,'plan_id':item['plan_id'],'review_id':item['review_id'],'version':snapshot['version'],'observed_until':snapshot['observed_until']})
        points.append({**sample,'plan_ref':item['plan_id'],'plan_version':snapshot['version'],'purpose':snapshot['purpose']})
    forecasts=report['body'].get('forecast_snapshot')
    for value in (forecasts or {}).get('strategy_evaluations',[]):
        from .energy_strategy import REPLAY
        original=c.execute("SELECT a.detail,p.source_id FROM energy_action a JOIN energy_plan p ON p.id=a.object_id WHERE a.kind=? AND json_extract(a.detail,'$.id')=?",(REPLAY,value['id'])).fetchone()
        if not original or original['source_id']!=report['source_id'] or json.loads(original['detail'])!=value:issues.append({'start':None,'reason':'固定策略回放原回执无法核验'})
    for item in (forecasts or {}).get('offer_replays',[]):
        from .energy_dispatch_search import REPLAY as offer_replay
        replay=item['replay']
        record=c.execute("SELECT detail FROM energy_action WHERE kind=? AND object_id=? AND json_extract(detail,'$.id')=?",
                         (offer_replay,replay['plan_id'],replay['id'])).fetchone()
        if not record or json.loads(record[0])!=replay or replay['source_id']!=report['source_id'] or replay['observed_until']>report['observed_until']:
            issues.append({'start':None,'reason':'冻结的优化回放与原回执不一致'})
    expected_count=report['body'].get('adoption_hours',report['body']['covered_hours'])
    business=report['body'].get('business_records',[])
    business_plans=report['body'].get('business_plans',[])
    expected_hash=digest({'forecasts':forecasts,'adoptions':selected,**({'business_records':business} if business else {}),**({'business_plans':business_plans} if business_plans else {})}) if forecasts is not None else digest(selected)
    if business_plans:
        from .energy_plan_business import verify_capture
        try:verify_capture(c,business_plans)
        except (ValueError,PermissionError):issues.append({'start':None,'reason':'业务方案或执行关联的固定版本未能核验'})
    if business:
        from .energy_business_records import _find
        for record in business:
            try:
                original=_find(c,record['id'],report['source_id'])
                if any(record.get(k)!=v for k,v in original.items()):raise ValueError('保存值不一致')
            except (ValueError,PermissionError,KeyError):
                issues.append({'start':record.get('start'),'reason':'报告固定业务资料与原保存记录不一致，未使用后续版本替换'})
    if forecasts is not None and (forecasts['source_id']!=report['source_id'] or forecasts['observed_until']!=report['observed_until']):
        issues.append({'start':None,'reason':'预测快照与本报告来源或观察范围不一致'})
    if len(inputs)!=expected_count or expected_hash!=report['input_hash']:
        issues.append({'start':None,'reason':'原报告共同样本未能完整核验，未使用其他记录补齐'})
    if issues:return {'status':'unavailable','points':[],'issues':issues}
    contexts=[]
    from .energy_business_materials import contains,business_facts,inactive_analysis,NOTICE
    for pid in sorted({item['plan_id'] for item in inputs}):
        row=c.execute('SELECT p.*,a.created_at AS archived_at,a.reason AS archive_reason,a.snapshot_hash FROM energy_plan p JOIN energy_archive a ON a.plan_id=p.id WHERE p.id=?',(pid,)).fetchone()
        if not row:continue
        original={k:json.loads(row[k+'_json']) for k in ('points','runs','evidence','analysis')}
        why=row['reason']
        if contains(original['evidence']):
            original['evidence']=business_facts(original['evidence']);original['analysis']=inactive_analysis(original['analysis']);why=NOTICE
        if digest(original)!=row['snapshot_hash']:
            contexts.append({'plan_ref':pid,'version':row['version'],'status':'unavailable'});continue
        analysis=original['analysis']
        contexts.append({'plan_ref':pid,'version':row['version'],'status':'verified','purpose':row['purpose'],'mode':row['mode'],
            'created_at':row['created_at'],'cutoff_at':row['cutoff_at'],'reason':why,'archived_at':row['archived_at'],'archive_reason':row['archive_reason'],
            'analysis':{k:analysis.get(k) for k in ('mode','status','intent','summary','manual_revision','recommendations','risks','counterview')},
            'evidence':original['evidence']})
    return {'status':'verified','points':points,'forecasts':forecasts['points'] if forecasts is not None else None,'plans':contexts,'issues':[]}


def confirm(path,rid,body,actor,key,access):
    if set(body)-{'confirmed','opinion','content_hash','workspace_hash'} or not {'confirmed','opinion','content_hash'}<=set(body) or body.get('confirmed') is not True or not isinstance(body.get('opinion'),str) or len(body['opinion'].strip())<3:raise ValueError('请填写复核意见并明确确认归档')
    with opened(path,write=True) as c:
        report=detail(c,rid);authorize(access,report['source_id'],True)
        if actor!=access.principal:raise PermissionError('复核身份不一致')
        if body['content_hash']!=report['content_hash']:raise ValueError('所选报告版本已变化')
        if digest(report['body'])!=report['content_hash']:raise ValueError('报告内容校验不一致，未确认归档')
        if report['body']['analysis'].get('status')=='provider_failed':raise ValueError('文字分析未完成，请生成完成版本后归档')
        old=c.execute('SELECT * FROM energy_period_report_archive WHERE request_key=?',(key,)).fetchone()
        if old:
            if old['report_id']!=rid or old['actor']!=actor or old['opinion']!=body['opinion'].strip():raise ValueError('确认标记已用于其他操作')
            frozen=c.execute("SELECT detail FROM energy_action WHERE kind='period_instance_archive_v1' AND object_id=?",(rid,)).fetchone()
            if frozen and json.loads(frozen['detail'])['workspace_hash']!=body.get('workspace_hash'):raise ValueError('归档重试的审核版本不一致')
            return {'report_id':rid,'archived':True}
        if report['archive']:raise ValueError('此报告已归档，只能追加新报告版本')
        from .energy_report_instances import freeze
        if report_evidence(c,report)['status']!='verified':raise ValueError('固定报告依据无法核验，未归档')
        state=freeze(c,report,body.get('workspace_hash'))
        c.execute('INSERT INTO energy_period_report_archive VALUES(?,?,?,?,?,?)',(rid,now(),actor,body['opinion'].strip(),report['content_hash'],key));action(c,actor,'period_review_archived',rid,{'content_hash':report['content_hash']})
        action(c,actor,'period_instance_archive_v1',rid,{'workspace_hash':state['hash'],'instances':state['items']})
        return {'report_id':rid,'archived':True}

def keep_lesson(path,rid,body,actor,key,access,*,actor_name='已登记操作人员'):
    if set(body)-{'section_key','conclusion','conditions','reason','confirmed','purpose','instance_id','model_scope','valid_until','match_conditions'} or not {'section_key','conclusion','conditions','reason','confirmed'}<=set(body) or body.get('confirmed') is not True:raise ValueError('请明确确认所选报告结论与适用条件')
    if 'purpose' in body and body['purpose'] not in ('day_ahead','intraday','both'):raise ValueError('请选择经验适用业务')
    if body.get('section_key') not in SECTIONS or body.get('conclusion') not in ('supported','counterexample','uncertain'):raise ValueError('请选择有效报告模块及结论类型')
    if any(not isinstance(body.get(k),str) or not 3<=len(body[k].strip())<=1200 for k in ('conditions','reason')):raise ValueError('请填写适用条件与确认理由，三个字以上且不超过允许长度')
    with opened(path,write=True) as c:
        report=detail(c,rid);authorize(access,report['source_id'],True)
        if actor!=access.principal:raise PermissionError('确认身份不一致')
        if not report['archive']:raise ValueError('报告须先人工复核归档，再选择留存结论')
        if 'instance_id' in body:
            if not isinstance(body['instance_id'],str) or not body['instance_id'] or body.get('purpose') not in ('day_ahead','intraday','both'):raise ValueError('请选择明确实例及适用业务')
            for row in c.execute("SELECT actor,detail FROM energy_action WHERE kind='period_instance_lesson_confirmed_v1' AND object_id=?",(rid,)):
                d=json.loads(row['detail'])
                if d['request_key']==key:
                    if row['actor']!=actor or d['body']!=body:raise ValueError('操作标记已用于其他实例')
                    return {'saved':True,'lesson_id':d['lesson_id']}
                if d['body']['instance_id']==body['instance_id']:raise ValueError('此实例已确认经验，请保留原记录或撤回')
            from .energy_report_experiences import register
            lid=ident('report_lesson');register(c,report,lid,body,actor,actor_name)
            action(c,actor,'period_instance_lesson_confirmed_v1',rid,{'lesson_id':lid,'body':body,'request_key':key})
            return {'saved':True,'lesson_id':lid}
        old=c.execute('SELECT * FROM energy_period_report_lesson WHERE request_key=?',(key,)).fetchone()
        if old:
            if old['report_id']!=rid or old['actor']!=actor or any(old[k]!=body[k].strip() for k in ('section_key','conclusion','conditions','reason')):raise ValueError('操作标记已用于其他结论')
            if 'purpose' in body:
                approved=c.execute("SELECT detail FROM energy_action WHERE kind='report_experience_confirmed_v1' AND object_id=?",(old['id'],)).fetchone()
                if not approved or json.loads(approved['detail'])['purpose']!=body['purpose']:raise ValueError('操作标记已用于其他适用范围')
            return {'saved':True}
        if c.execute('SELECT 1 FROM energy_period_report_lesson WHERE report_id=? AND section_key=?',(rid,body['section_key'])).fetchone():raise ValueError('此模块已留存结论，请保留原确认记录')
        lesson_id=ident('report_lesson')
        c.execute('INSERT INTO energy_period_report_lesson VALUES(?,?,?,?,?,?,?,?,?)',(lesson_id,rid,body['section_key'],now(),actor,body['conclusion'],body['conditions'].strip(),body['reason'].strip(),key))
        if 'purpose' in body:
            from .energy_report_experiences import register
            register(c,report,lesson_id,body,actor,actor_name)
        action(c,actor,'period_review_lesson_confirmed',rid,{'section_key':body['section_key'],'conclusion':body['conclusion'],'automatically_applied':False})
        return {'saved':True}
