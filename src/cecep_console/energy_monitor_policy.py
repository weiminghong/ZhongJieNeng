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
    cases=[(e.get('review') or {}).get('handling',{}).get('state','pending') for e in events
           if (e.get('review') or {}).get('result') in ('confirmed','missed')]
    return {'case_counts':{name:cases.count(name) for name in ('pending','claimed','escalated','resolved')},'feedback_counts':counts,'unreviewed':sum(bool(e['paired']) and not e.get('review') for e in events),
            'cooldown':sum(e['state']=='cooldown' for e in events),'unavailable':sum(not e['paired'] for e in events),
            'reviewed':n,'accuracy':(tp+tn)/n if n else None,'precision':tp/(tp+fp) if tp+fp else None,
            'recall':tp/(tp+fn) if tp+fn else None}

def capture(c,scope):
    events=events_for(c,scope['source_id'],scope)
    versions={}
    for e in events:versions.setdefault((e['policy_revision'],e['target'],e['threshold']),[]).append(e)
    return {'events':events,'groups':[dict(revision=k[0],target=k[1],name=v[0]['name'],batch=i,threshold=v[0]['threshold'],
            unit=v[0]['unit'],**outcomes(v)) for i,(k,v) in enumerate(versions.items())]}

def rules(policy):
    if 'rules' in policy:return policy['rules']
    return [policy] if policy.get('target') else []


def view(c,sid):
    source(c,sid)
    events=events_for(c,sid)
    policy=current(c,sid)
    active={(r['revision'],r['target']) for r in rules(policy) if r['enabled']}
    return {'policy':{**policy,'rules':rules(policy)},'targets':[{'key':k,'name':v[0],'unit':v[2]} for k,v in TARGETS.items()],
            'events':events,**outcomes([e for e in events if (e['policy_revision'],e['target']) in active])}


def save(path,sid,body,actor,key):
    fields={'enabled','target','threshold','cooldown_seconds'}
    if not isinstance(body,dict) or type(body.get('expected_revision')) is not int:
        raise ValueError('请核对监测条件版本')
    batch='rules' in body
    if set(body)!=({'rules'} if batch else fields)|{'expected_revision','reason'}:
        raise ValueError('请核对监测条件字段')
    entries=body['rules'] if batch else [{k:body[k] for k in fields}]
    if not isinstance(entries,list) or not 1<=len(entries)<=len(TARGETS):
        raise ValueError('请明确选择要设置或停用的监测目标')
    seen=set()
    for row in entries:
        if (not isinstance(row,dict) or set(row)!=fields or type(row['enabled']) is not bool
                or not isinstance(row['target'],str) or row['target'] not in TARGETS or row['target'] in seen):
            raise ValueError('请选择不重复的目标并明确启用状态')
        seen.add(row['target'])
        n=row['threshold'];cool=row['cooldown_seconds']
        if type(n) not in (float,int) or not math.isfinite(n) or n<0 or type(cool) is not int or not 0<=cool<=86400:
            raise ValueError('每项须明确非负阈值和冷却秒数')
    if not isinstance(body['reason'],str) or not 3<=len(body['reason'].strip())<=1200:raise ValueError('请填写监测条件依据')
    payload={'operation':POLICY,'source_id':sid,'body':body}
    with opened(path,write=True) as c:
        old=command_result(c,key,actor,payload)
        if old:return old
        source(c,sid);prior=current(c,sid)
        if prior['revision']!=body['expected_revision']:raise ValueError('监测条件版本已变化，请核对最新记录')
        registered={r['target']:r for r in rules(prior)}
        rev=prior['revision']+1
        for row in entries:
            prev=registered.get(row['target'])
            if not prev or any(prev[k]!=row[k] for k in fields):
                registered[row['target']]={**row,'revision':rev}
        if list(registered.values())==rules(prior):raise ValueError('监测条件没有变化')
        result={**entries[-1],'rules':list(registered.values()),'enabled':any(x['enabled'] for x in registered.values()),
                'revision':rev,'reason':body['reason'].strip(),'created_at':now()}
        action(c,actor,POLICY,sid,result);remember(c,key,actor,payload,result);return result


def evaluate(c,ctx,actor):
    active=[r for r in rules(current(c,ctx['source_id'])) if r['enabled']]
    if not active:return {'state':'disabled','triggered':False,'events':[]}
    events=[_evaluate(c,ctx,actor,r) for r in active]
    if len(events)==1:return events[0]
    hit=[e for e in events if e['triggered']]
    return {'state':'triggered' if hit else 'observed','triggered':bool(hit),'events':events,
            'id':hit[0]['id'] if hit else None}


def _evaluate(c,ctx,actor,policy):
    session_id=(ctx.get('simulation') or {}).get('id')
    key=digest(['monitor_opportunity_v3',policy['revision'],policy['target'],ctx['source_id'],ctx['cutoff'],session_id or ctx.get('bundle_id')])
    old=c.execute("SELECT detail FROM energy_action WHERE kind=? AND object_id=? AND json_extract(detail,'$.dedup_key')=?",(EVENT,ctx['source_id'],key)).fetchone()
    if old:return json.loads(old['detail'])
    module=policy['target'];_,field,unit=TARGETS[module];pairs=[]
    if module=='price_update' and (ctx.get('simulation') or {}).get('pre_declaration_spread',{}).get('qualified'):
        ctx={**ctx,'points':[]}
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
    if peak and peak['end']!=latest:
        peak=None
        pairs=[]
    last=c.execute("""SELECT detail FROM energy_action WHERE kind=? AND object_id=? AND json_extract(detail,'$.triggered')=1
        AND json_extract(detail,'$.session_id') IS ? AND json_extract(detail,'$.policy_revision')=?
        AND json_extract(detail,'$.target')=? AND json_extract(detail,'$.cutoff')<=? ORDER BY json_extract(detail,'$.cutoff') DESC,id DESC LIMIT 1""",
        (EVENT,ctx['source_id'],session_id,policy['revision'],module,ctx['cutoff'])).fetchone()
    previous=json.loads(last['detail']) if last else None
    cooldown=bool(previous and previous['policy_revision']==policy['revision'] and previous.get('session_id')==(ctx.get('simulation') or {}).get('id') and 0<=(datetime.fromisoformat(ctx['cutoff'])-datetime.fromisoformat(previous['cutoff'])).total_seconds()<policy['cooldown_seconds'])
    from .energy_feedback_trial import adaptive
    adjustment=adaptive(c,ctx,policy)
    if adjustment:policy={**policy,'threshold':adjustment['threshold']}
    cooldown=bool(cooldown and peak and peak['error']>=policy['threshold'])
    fired=bool(peak and peak['error']>=policy['threshold'] and not cooldown)
    result={'id':ident('monitor_event'),'dedup_key':key,'policy_revision':policy['revision'],'cutoff':ctx['cutoff'],'session_id':(ctx.get('simulation') or {}).get('id'),'target':module,'name':TARGETS[module][0],'unit':unit,'paired':len(pairs),'peak':peak,'threshold':policy['threshold'],'triggered':fired,'state':'missing_pairs' if not peak else 'cooldown' if cooldown else 'triggered' if fired else 'below_threshold','created_at':now()}
    if adjustment:result['adaptive']=adjustment
    action(c,actor,EVENT,ctx['source_id'],result);return result

def before_prediction(c,session,state,at):
    policy=current(c,session['source_id'])
    if not policy['enabled']:return {'state':'scheduled','triggered':False}
    targets={r['target'] for r in rules(policy) if r['enabled']}
    forecasts={}
    for name in targets-SIGNALS.keys():
        rid=state.get('runs',{}).get(name)
        if not rid:continue
        info=c.execute('SELECT source_id,module,input_json FROM energy_run WHERE id=?',(rid,)).fetchone()
        if not info or info['source_id']!=session['source_id'] or info['module']!=name:continue
        if json.loads(info['input_json']).get('stage')=='pre_declaration':continue
        forecasts[name]={x['start_at']:{'value':x['predicted']} for x in c.execute(
            'SELECT start_at,predicted FROM energy_prediction WHERE run_id=? AND end_at<=?',(rid,at))}
    from .energy_simulation_time import disclose
    points=[]
    for row in c.execute('SELECT * FROM energy_interval WHERE source_id=? AND end_at<=? AND start_at>=? ORDER BY start_at',(session['source_id'],at,session['policy']['start'])):
        values=disclose(dict(row),at,session['policy'])['values']
        points.append({'start':row['start_at'],'end':row['end_at'],'actual_visible':True,'values':values,
                       'predictions':{k:v.get(row['start_at']) for k,v in forecasts.items()}})
    return evaluate(c,{'source_id':session['source_id'],'cutoff':at,'bundle_id':'pre:'+session['id']+':'+at,'simulation':{'id':session['id']},'points':points},session['actor'])

def disposition(c,event,prior,body,actor):
    positive=body['result'] in ('confirmed','missed')
    old=prior.get('handling') or {}
    state=body.get('handling') or ('pending' if positive else 'dismissed')
    if not isinstance(state,str):raise ValueError('请选择有效处置进度')
    if not positive and old.get('state') in ('claimed','escalated') and old.get('owner')!=actor:
        raise ValueError('事件仍在处置，请先由经办人员核对')
    if not positive and state!='dismissed':raise ValueError('误报或正确未报无需进入处置')
    if positive:
        allowed={'pending':{'pending','claimed','escalated'},'claimed':{'claimed','escalated','resolved'},
                 'escalated':{'claimed','escalated'},'resolved':{'claimed','resolved'}}
        if state not in allowed.get(old.get('state'),allowed['pending']):
            raise ValueError('请先接单，完成核查后才能解除')
        if state=='resolved' and old.get('owner')!=actor:raise ValueError('请由接单人员登记解除依据')
        if state=='claimed' and old.get('state')=='claimed' and old['owner']!=actor:
            raise ValueError('其他人员已接单，请先办理升级交接')
    detail={'state':state,'owner':actor if state=='claimed' else old.get('owner'),
            'start':(event.get('peak') or {}).get('start'),'plan_id':old.get('plan_id')}
    if (positive and detail['start'] and event.get('session_id') and not detail['plan_id'] and
            c.execute("""SELECT 1 FROM energy_action WHERE kind='simulation_adoption_confirmed_v1'
                AND json_extract(detail,'$.session_id')=? LIMIT 1""",(event['session_id'],)).fetchone()):
        from .energy_simulation_effects import adoption_map
        selected=adoption_map(c,event['session_id']).get(detail['start'])
        if selected:detail['plan_id']=selected['plan_id']
    return detail


def feedback(path,sid,body,actor,key):
    if set(body)-{'event_id','expected_revision','result','reason','confirmed','handling'} or body.get('result') not in ('confirmed','false_alarm','missed','correct_negative') or body.get('confirmed') is not True:raise ValueError('请明确确认此监测事件的业务反馈')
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
        result['handling']=disposition(c,event,prior,body,actor)
        action(c,actor,REVIEW,event['id'],result);remember(c,key,actor,payload,result);return result
