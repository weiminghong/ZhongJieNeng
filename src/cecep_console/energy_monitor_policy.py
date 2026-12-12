"""Versioned deviation monitoring, deduplication, cooldown and human outcome labels."""
import json,math
from datetime import datetime
from .energy_store import opened,source,action,command_result,remember,now,ident,digest
POLICY='deviation_monitor_policy_v1';EVENT='deviation_monitor_event_v1';REVIEW='deviation_monitor_review_v1'
TARGETS={'pv_day':('日前功率误差','solar_actual_mw','MW'),'pv_update':('日内功率误差','solar_actual_mw','MW'),'price_day':('日前电价误差','dam_lmp','美元/MWh'),'price_update':('日内价格误差','rt_lmp','美元/MWh')}

from .energy_market_diagnostics import SIGNALS, monitor_points
TARGETS.update(SIGNALS)

def current(c,sid):
    r=c.execute('SELECT detail FROM energy_action WHERE kind=? AND object_id=? ORDER BY id DESC LIMIT 1',(POLICY,sid)).fetchone()
    return json.loads(r['detail']) if r else {'revision':0,'enabled':False,'target':None,'threshold':None,'cooldown_seconds':None}

def events_for(c,sid,scope=None):
    # Old receipts may contain both pre- and post-inference observations at
    # the same cutoff. Keep the first judgement opportunity without rewriting it.
    rows=c.execute("""SELECT a.detail,(SELECT b.detail FROM energy_action b
        WHERE b.kind=? AND b.object_id=json_extract(a.detail,'$.id') ORDER BY b.id DESC LIMIT 1) AS review
        FROM energy_action a WHERE a.kind=? AND a.object_id=? ORDER BY a.id""",(REVIEW,EVENT,sid))
    unique={}
    for row in rows:
        e=json.loads(row['detail'])
        if scope and (e.get('session_id')!=scope.get('simulation_id')
                      or not scope['period_start']<e['cutoff']<=scope['observed_until']):continue
        key=(e.get('session_id'),e['policy_revision'],e['target'],e['cutoff'],(e.get('peak') or {}).get('start'))
        e['review']=json.loads(row['review']) if row['review'] else None
        if key not in unique:unique[key]=e
        elif e['review'] and not unique[key]['review'] and e['triggered']==unique[key]['triggered']:unique[key]=e
    return list(reversed(unique.values()))

def outcomes(events):
    labels=('confirmed','false_alarm','missed','correct_negative')
    counts={k:sum((e.get('review') or {}).get('result')==k for e in events) for k in labels}
    tp,fp,fn,tn=(counts[k] for k in labels)
    n=tp+fp+fn+tn
    return {'feedback_counts':counts,'unreviewed':sum(bool(e['paired']) and not e.get('review') for e in events),
            'cooldown':sum(e['state']=='cooldown' for e in events),'unavailable':sum(not e['paired'] for e in events),
            'reviewed':n,'accuracy':(tp+tn)/n if n else None,'precision':tp/(tp+fp) if tp+fp else None,
            'recall':tp/(tp+fn) if tp+fn else None}

def capture(c,scope):
    events=events_for(c,scope['source_id'],scope)
    versions={}
    for e in events:versions.setdefault(e['policy_revision'],[]).append(e)
    return {'events':events,'groups':[dict(revision=k,name=v[0]['name'],threshold=v[0]['threshold'],
            unit=v[0]['unit'],**outcomes(v)) for k,v in versions.items()]}

def view(c,sid):
    source(c,sid)
    events=events_for(c,sid)
    policy=current(c,sid)
    return {'policy':policy,'targets':[{'key':k,'name':v[0],'unit':v[2]} for k,v in TARGETS.items()],
            'events':events,**outcomes([e for e in events if e['policy_revision']==policy['revision']])}

def save(path,sid,body,actor,key):
    if set(body)-{'expected_revision','enabled','target','threshold','cooldown_seconds','reason'} or type(body.get('enabled')) is not bool or body.get('target') not in TARGETS:raise ValueError('请选择监测目标并明确是否启用')
    if type(body.get('threshold')) not in (int,float) or not math.isfinite(body['threshold']) or body['threshold']<0 or type(body.get('cooldown_seconds')) is not int or not 0<=body['cooldown_seconds']<=86400:raise ValueError('请明确误差阈值及冷却秒数，不使用默认阈值')
    if not isinstance(body.get('reason'),str) or not 3<=len(body['reason'].strip())<=1200:raise ValueError('请填写监测条件依据')
    payload={'operation':POLICY,'source_id':sid,'body':body}
    with opened(path,write=True) as c:
        old=command_result(c,key,actor,payload)
        if old:return old
        source(c,sid);prior=current(c,sid)
        if prior['revision']!=body.get('expected_revision'):raise ValueError('监测条件版本已变化')
        result={k:body[k] for k in ('enabled','target','threshold','cooldown_seconds','reason')};result.update(revision=prior['revision']+1,created_at=now())
        action(c,actor,POLICY,sid,result);remember(c,key,actor,payload,result);return result

def evaluate(c,ctx,actor):
    policy=current(c,ctx['source_id'])
    if not policy['enabled']:return {'state':'disabled','triggered':False}
    session_id=(ctx.get('simulation') or {}).get('id')
    key=digest(['monitor_opportunity_v2',policy['revision'],ctx['source_id'],ctx['cutoff'],session_id or ctx.get('bundle_id')])
    old=c.execute("SELECT detail FROM energy_action WHERE kind=? AND object_id=? AND json_extract(detail,'$.dedup_key')=?",(EVENT,ctx['source_id'],key)).fetchone()
    if old:return json.loads(old['detail'])
    module=policy['target'];_,field,unit=TARGETS[module];pairs=[]
    if module=='price_update' and (ctx.get('simulation') or {}).get('pre_declaration_spread',{}).get('qualified'):
        return {'state':'missing_parent_prediction','triggered':False}
    for p in (ctx['points'] if module not in SIGNALS else []):
        if p['end']>ctx['cutoff'] or not p.get('actual_visible'):continue
        actual=p.get('values',{}).get(field);forecast=(p.get('predictions',{}).get(module) or {}).get('value')
        if any(type(v) not in (float,int) or not math.isfinite(v) for v in (actual,forecast)):continue
        if module.startswith('pv'):actual=max(0.,actual)
        pairs.append({'start':p['start'],'end':p['end'],'error':abs(forecast-actual)})
    if module in SIGNALS:
        from .energy_market_diagnostics import qualified_values
        meta=source(c,ctx['source_id'])['metadata']
        checked=[{**p,'values':qualified_values(meta,p['values'])} for p in ctx['points']
                 if p.get('actual_visible') and p['end']<=ctx['cutoff']]
        pairs=list(monitor_points(checked,ctx['cutoff'],module))
    peak=max(pairs,key=lambda r:(r['end'],r['start'])) if pairs else None
    latest=max((p['end'] for p in ctx['points'] if p['end']<=ctx['cutoff']),default=None)
    if module in SIGNALS and peak and peak['end']!=latest:
        peak=None
        pairs=[]
    last=c.execute("""SELECT detail FROM energy_action WHERE kind=? AND object_id=? AND json_extract(detail,'$.triggered')=1
        AND json_extract(detail,'$.session_id') IS ? AND json_extract(detail,'$.policy_revision')=?
        AND json_extract(detail,'$.cutoff')<=? ORDER BY json_extract(detail,'$.cutoff') DESC,id DESC LIMIT 1""",
        (EVENT,ctx['source_id'],session_id,policy['revision'],ctx['cutoff'])).fetchone()
    previous=json.loads(last['detail']) if last else None
    cooldown=bool(previous and previous['policy_revision']==policy['revision'] and previous.get('session_id')==(ctx.get('simulation') or {}).get('id') and 0<=(datetime.fromisoformat(ctx['cutoff'])-datetime.fromisoformat(previous['cutoff'])).total_seconds()<policy['cooldown_seconds'])
    cooldown=bool(cooldown and peak and peak['error']>=policy['threshold'])
    fired=bool(peak and peak['error']>=policy['threshold'] and not cooldown)
    result={'id':ident('monitor_event'),'dedup_key':key,'policy_revision':policy['revision'],'cutoff':ctx['cutoff'],'session_id':(ctx.get('simulation') or {}).get('id'),'target':module,'name':TARGETS[module][0],'unit':unit,'paired':len(pairs),'peak':peak,'threshold':policy['threshold'],'triggered':fired,'state':'missing_pairs' if not peak else 'cooldown' if cooldown else 'triggered' if fired else 'below_threshold','created_at':now()}
    action(c,actor,EVENT,ctx['source_id'],result);return result

def before_prediction(c,session,state,at):
    policy=current(c,session['source_id'])
    if not policy['enabled']:return {'state':'scheduled','triggered':False}
    rid=state.get('runs',{}).get(policy['target'])
    if not rid and policy['target'] not in SIGNALS:return {'state':'missing_parent_prediction','triggered':False}
    if policy['target']=='price_update':
        info=c.execute('SELECT input_json FROM energy_run WHERE id=?',(rid,)).fetchone()
        if info and json.loads(info['input_json']).get('stage')=='pre_declaration':
            return {'state':'missing_parent_prediction','triggered':False}
    from .energy_simulation_time import disclose
    points=[]
    for row in c.execute('SELECT * FROM energy_interval WHERE source_id=? AND end_at<=? AND start_at>=? ORDER BY start_at',(session['source_id'],at,session['policy']['start'])):
        values=disclose(dict(row),at,session['policy'])['values']
        if policy['target'] in SIGNALS:
            points.append({'start':row['start_at'],'end':row['end_at'],'values':values,'actual_visible':True})
            continue
        prediction=c.execute('SELECT predicted FROM energy_prediction WHERE run_id=? AND start_at=?',(rid,row['start_at'])).fetchone()
        if prediction:points.append({'start':row['start_at'],'end':row['end_at'],'actual_visible':True,'values':values,'predictions':{policy['target']:{'value':prediction['predicted']}}})
    return evaluate(c,{'source_id':session['source_id'],'cutoff':at,'bundle_id':'pre:'+session['id']+':'+at,'simulation':{'id':session['id']},'points':points},session['actor'])

def feedback(path,sid,body,actor,key):
    if set(body)-{'event_id','expected_revision','result','reason','confirmed'} or body.get('result') not in ('confirmed','false_alarm','missed','correct_negative') or body.get('confirmed') is not True:raise ValueError('请明确确认此监测事件的业务反馈')
    if not isinstance(body.get('reason'),str) or not 3<=len(body['reason'].strip())<=1200:raise ValueError('请说明业务判断及核对依据')
    payload={'operation':REVIEW,'source_id':sid,'body':body}
    with opened(path,write=True) as c:
        old=command_result(c,key,actor,payload)
        if old:return old
        r=c.execute("SELECT detail FROM energy_action WHERE kind=? AND object_id=? AND json_extract(detail,'$.id')=?",(EVENT,sid,body.get('event_id'))).fetchone()
        if not r:raise ValueError('监测事件不属于当前来源')
        event=json.loads(r['detail'])
        if not event['paired']:raise ValueError('缺少共同样本的事件不能计入触发效果反馈')
        if body['result'] in ('confirmed','false_alarm') and not event['triggered']:raise ValueError('此事件未触发，不能登记为已触发的确认或误报')
        if body['result'] in ('missed','correct_negative') and event['triggered']:raise ValueError('已触发事件只能登记为确认或误报')
        previous=c.execute('SELECT detail FROM energy_action WHERE kind=? AND object_id=? ORDER BY id DESC LIMIT 1',(REVIEW,event['id'])).fetchone();prior=json.loads(previous['detail']) if previous else {'revision':0}
        if body.get('expected_revision')!=prior['revision']:raise ValueError('反馈版本已变化，请核对最新记录')
        result={'revision':prior['revision']+1,'result':body['result'],'reason':body['reason'].strip(),'actor':actor,'at':now(),'automatic_parameter_change':False}
        action(c,actor,REVIEW,event['id'],result);remember(c,key,actor,payload,result);return result
