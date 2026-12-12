"""Versioned deviation monitoring, deduplication, cooldown and human outcome labels."""
import json,math
from datetime import datetime
from .energy_store import opened,source,action,command_result,remember,now,ident,digest
POLICY='deviation_monitor_policy_v1';EVENT='deviation_monitor_event_v1';REVIEW='deviation_monitor_review_v1'
TARGETS={'pv_day':('日前功率误差','solar_actual_mw','MW'),'pv_update':('日内功率误差','solar_actual_mw','MW'),'price_day':('日前电价误差','dam_lmp','美元/MWh'),'price_update':('日内价格误差','rt_lmp','美元/MWh')}

def current(c,sid):
    r=c.execute('SELECT detail FROM energy_action WHERE kind=? AND object_id=? ORDER BY id DESC LIMIT 1',(POLICY,sid)).fetchone()
    return json.loads(r['detail']) if r else {'revision':0,'enabled':False,'target':None,'threshold':None,'cooldown_seconds':None}

def view(c,sid):
    source(c,sid);events=[json.loads(r['detail']) for r in c.execute('SELECT detail FROM energy_action WHERE kind=? AND object_id=? ORDER BY id DESC',(EVENT,sid))]
    for event in events:
        r=c.execute('SELECT detail FROM energy_action WHERE kind=? AND object_id=? ORDER BY id DESC LIMIT 1',(REVIEW,event['id'])).fetchone();event['review']=json.loads(r['detail']) if r else None
    return {'policy':current(c,sid),'targets':[{'key':k,'name':v[0],'unit':v[2]} for k,v in TARGETS.items()],'events':events,
            'feedback_counts':{kind:sum(e.get('review',{}).get('result')==kind for e in events if e.get('review')) for kind in ('confirmed','false_alarm','missed')},
            'unreviewed':sum(not e.get('review') for e in events)}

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
    key=digest([policy['revision'],ctx['source_id'],ctx['cutoff'],ctx.get('bundle_id')])
    old=c.execute("SELECT detail FROM energy_action WHERE kind=? AND object_id=? AND json_extract(detail,'$.dedup_key')=?",(EVENT,ctx['source_id'],key)).fetchone()
    if old:return json.loads(old['detail'])
    module=policy['target'];_,field,unit=TARGETS[module];pairs=[]
    for p in ctx['points']:
        if p['end']>ctx['cutoff'] or not p.get('actual_visible'):continue
        actual=p.get('values',{}).get(field);forecast=(p.get('predictions',{}).get(module) or {}).get('value')
        if any(type(v) not in (float,int) or not math.isfinite(v) for v in (actual,forecast)):continue
        if module.startswith('pv'):actual=max(0.,actual)
        pairs.append({'start':p['start'],'end':p['end'],'error':abs(forecast-actual)})
    peak=max(pairs,key=lambda r:(r['end'],r['start'])) if pairs else None
    last=c.execute("SELECT detail FROM energy_action WHERE kind=? AND object_id=? AND json_extract(detail,'$.triggered')=1 ORDER BY id DESC LIMIT 1",(EVENT,ctx['source_id'])).fetchone()
    previous=json.loads(last['detail']) if last else None
    cooldown=bool(previous and previous['policy_revision']==policy['revision'] and previous.get('session_id')==(ctx.get('simulation') or {}).get('id') and 0<=(datetime.fromisoformat(ctx['cutoff'])-datetime.fromisoformat(previous['cutoff'])).total_seconds()<policy['cooldown_seconds'])
    fired=bool(peak and peak['error']>=policy['threshold'] and not cooldown)
    result={'id':ident('monitor_event'),'dedup_key':key,'policy_revision':policy['revision'],'cutoff':ctx['cutoff'],'session_id':(ctx.get('simulation') or {}).get('id'),'target':module,'name':TARGETS[module][0],'unit':unit,'paired':len(pairs),'peak':peak,'threshold':policy['threshold'],'triggered':fired,'state':'missing_pairs' if not peak else 'cooldown' if cooldown else 'triggered' if fired else 'below_threshold','created_at':now()}
    action(c,actor,EVENT,ctx['source_id'],result);return result

def before_prediction(c,session,state,at):
    policy=current(c,session['source_id'])
    if not policy['enabled']:return {'state':'scheduled','triggered':False}
    rid=state.get('runs',{}).get(policy['target'])
    if not rid:return {'state':'missing_parent_prediction','triggered':False}
    from .energy_simulation_time import disclose
    points=[]
    for row in c.execute('SELECT * FROM energy_interval WHERE source_id=? AND end_at<=? AND start_at>=? ORDER BY start_at',(session['source_id'],at,session['policy']['start'])):
        values=disclose(dict(row),at,session['policy'])['values']
        prediction=c.execute('SELECT predicted FROM energy_prediction WHERE run_id=? AND start_at=?',(rid,row['start_at'])).fetchone()
        if prediction:points.append({'start':row['start_at'],'end':row['end_at'],'actual_visible':True,'values':values,'predictions':{policy['target']:{'value':prediction['predicted']}}})
    return evaluate(c,{'source_id':session['source_id'],'cutoff':at,'bundle_id':'pre:'+session['id']+':'+at,'simulation':{'id':session['id']},'points':points},session['actor'])

def feedback(path,sid,body,actor,key):
    if set(body)-{'event_id','expected_revision','result','reason','confirmed'} or body.get('result') not in ('confirmed','false_alarm','missed') or body.get('confirmed') is not True:raise ValueError('请明确确认此监测事件的业务反馈')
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
        if body['result']=='missed' and event['triggered']:raise ValueError('已触发事件不能登记为漏报')
        previous=c.execute('SELECT detail FROM energy_action WHERE kind=? AND object_id=? ORDER BY id DESC LIMIT 1',(REVIEW,event['id'])).fetchone();prior=json.loads(previous['detail']) if previous else {'revision':0}
        if body.get('expected_revision')!=prior['revision']:raise ValueError('反馈版本已变化，请核对最新记录')
        result={'revision':prior['revision']+1,'result':body['result'],'reason':body['reason'].strip(),'actor':actor,'at':now(),'automatic_parameter_change':False}
        action(c,actor,REVIEW,event['id'],result);remember(c,key,actor,payload,result);return result
