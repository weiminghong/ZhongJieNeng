"""Frozen review feedback, explicitly approved experiments and withdrawal."""
from datetime import datetime
import json
import math
from statistics import fmean

from .energy_store import opened, action, digest, source, now, remember, command_result
from .energy_business_calculation import number
from .energy_contracts import instant
from .energy_joint_contract import PROTOCOL
from .energy_decision_scope import round_id

TRIAL='operating_trial_v1'
USED='operating_trial_used_v1'
SCORED='operating_trial_scored_v1'
VERSION='paired_trial_v1'


def recent(c,kind,oid):
    row=c.execute('SELECT detail FROM energy_action WHERE kind=? AND object_id=? ORDER BY id DESC LIMIT 1',(kind,oid)).fetchone()
    return json.loads(row[0]) if row else None


def source_forecast(c,sid,start,cutoff,policy):
    from .energy_simulation_time import disclose
    row=c.execute('SELECT * FROM energy_interval WHERE source_id=? AND start_at=?',(sid,start)).fetchone()
    if not row or cutoff>start:return None
    meta=source(c,sid)['metadata']
    if [(f.get('role'),f.get('unit')) for f in meta['fields'] if f['key']=='solar_da_forecast_mw']!=[('external_forecast','MW')]:
        return None
    value=number(disclose(dict(row),cutoff,policy)['values'].get('solar_da_forecast_mw'))
    return value if value is not None and value>=0 else None


def quantile(values):
    if not values:return None
    return sorted(values)[math.ceil(.90*len(values))-1]


def model_score(rows,minimum):
    if not rows:return None
    before,after=(fmean(abs(x[k]-x['actual']) for x in rows) for k in ('original','trial'))
    worst=max(abs(x['trial']-x['actual'])-abs(x['original']-x['actual']) for x in rows)
    return dict(count=len(rows),before=before,after=after,max_regression=worst,
                eligible=bool(minimum and len(rows)>=minimum and after<before-EPS and worst<=EPS))


EPS=1e-8


def model_rows(c,snap,session):
    from .energy_joint_views import interval
    rows=[]
    for pt in snap['points']:
        if pt['end']>snap['observed_until']:continue
        original=number(pt.get('updated_pv'));actual=number(pt.get('raw_pv_actual'))
        if original is None or actual is None or min(original,actual)<0:continue
        rid=pt.get('prediction_refs',{}).get('pv_update')
        row=c.execute('SELECT * FROM energy_run WHERE id=?',(rid,)).fetchone()
        if not row or row['source_id']!=session['source_id'] or row['module']!='pv_update':continue
        data=json.loads(row['input_json'])
        if data.get('session_id')!=session['id'] or data.get('joint_protocol')!=PROTOCOL:continue
        ref=interval(c,row,pt['start']).get('source_run_id')
        base=c.execute('SELECT cutoff_at FROM energy_run WHERE id=?',(ref,)).fetchone()
        if not base:continue
        supplied=source_forecast(c,row['source_id'],pt['start'],base['cutoff_at'],session['policy'])
        if supplied is None:continue
        rows.append(dict(start=pt['start'],end=pt['end'],original=original,actual=actual,source=supplied,
                         trial=(original+supplied)/2,cutoff=base['cutoff_at'],run=ref))
    return rows


def _policy_evidence(c,snap,session,scope):
    from .energy_market_diagnostics import SIGNALS,qualified_values,monitor_points
    from .energy_simulation_time import disclose
    meta=source(c,scope['source_id'])['metadata']
    series={};ctx=[]
    for pt in snap['points']:
        if pt['end']>scope['observed_until']:continue
        for k,left,right in [('pv_day','baseline_pv','raw_pv_actual'),('pv_update','updated_pv','raw_pv_actual'),
                             ('price_day','baseline_price','day_price_actual'),('price_update','updated_price','rt_price_actual')]:
            a,b=number(pt.get(left)),number(pt.get(right))
            if a is not None and b is not None and (not k.startswith('pv') or b>=0):
                series.setdefault(k,[]).append([pt['end'],abs(a-b)])
        row=c.execute('SELECT * FROM energy_interval WHERE source_id=? AND start_at=?',(scope['source_id'],pt['start'])).fetchone()
        if row and pt['start'][:10]==session['day']:
            data=disclose(dict(row),scope['observed_until'],session['policy'])['values']
            ctx.append(dict(start=pt['start'],end=pt['end'],values=qualified_values(meta,data),actual_visible=True))
    for k in SIGNALS:
        series[k]=[[r['end'],r['error']] for r in monitor_points(ctx,scope['observed_until'],k)]
    return series


def capture_replays(c,scope):
    from .energy_dispatch_search import REPLAY,_search
    seen=set();out=[]
    for row in c.execute("""SELECT a.detail,p.id FROM energy_action a JOIN energy_plan p ON a.object_id=p.id
            WHERE a.kind=? AND p.source_id=? AND p.day>=? AND p.day<? AND p.mode=? ORDER BY a.id DESC""",
            (REPLAY,scope['source_id'],scope['period_start'][:10],scope['period_end'][:10],scope['mode'])):
        replay=json.loads(row[0])
        if (row['id'] in seen or replay['observed_until']>scope['observed_until']
                or round_id(c,row['id'])!=scope.get('simulation_id')):continue
        original=_search(c,replay.get('search_plan_id',row['id']),replay['search_hash'])
        if digest({k:v for k,v in replay.items() if k!='hash'})!=replay['hash']:raise ValueError('策略回放原件无法核对')
        seen.add(row['id'])
        out.append(dict(replay=replay,object_name=original['material']['body']['object_name'],
                        identity=identity(original['material']['body']),params=assumptions(original['parameters'])))
    return out


def identity(body):
    return digest([body['object_name'],body.get('object_mapping',{}).get('values'),body['quote_currency']])


def assumptions(params):
    return digest({k:params.get(k) for k in ('base_ratio','adjustment_ratio','quantity_cap','fee_items','fill_assumption','deviation_terms','selection')})


def ranked(replays,minimum):
    if not replays:return None
    # Never pool alternatives from overlapping plans or different subjects.
    if len(replays)>1:
        groups=[ranked([entry],minimum) for entry in replays]
        return dict(count=0,name='多组回放，请按方案分别核对',eligible=False,groups=groups,
                    excluded_other_plans=len(groups),change=None,base=None,net=None)
    entry=replays[0]
    replay=entry['replay'];values=replay['values']
    order=sorted(values,key=lambda r:(-r['net'],r['index']))
    selected=order[0]
    index=replay.get('applied_index')
    base=values[index] if type(index) is int and 0<=index<len(values) else values[0]
    ranked_gain=selected['net']-base['net']
    prior=base.get('rows',[]);candidate=selected.get('rows',[])
    paired=len(prior)==len(candidate)==replay['count'] and all(
        a.get('start')==b.get('start') and a.get('end')==b.get('end') for a,b in zip(prior,candidate))
    changes=[b['net']-a['net'] for a,b in zip(prior,candidate)] if paired else []
    loss=min(changes,default=None)
    verified=bool(paired and type(index) is int and 0<=index<len(values)
                  and math.isclose(math.fsum(changes),ranked_gain,abs_tol=EPS))
    return dict(count=replay['count'],mode=selected['mode'],scale=selected['scale'],name=selected['name'],
                base=base['net'],net=selected['net'],change=ranked_gain,object_name=entry['object_name'],
                params=entry['params'],identity=entry['identity'],source_hash=replay['hash'],
                paired=verified,worst_change=loss,regressed_hours=sum(d < -EPS for d in changes),
                worst_start=candidate[changes.index(loss)].get('start') if changes else None,
                eligible=bool(minimum and replay['count']>=minimum and ranked_gain>EPS
                              and verified and loss is not None and loss>=-EPS),
                excluded_other_plans=len(replays)-1)


def compute(c,scope,snap):
    from .energy_simulation import get_session
    if not scope.get('simulation_id') or scope['mode']!='reconstruction' or not snap:return None
    session=get_session(c,scope['simulation_id'])
    if session.get('joint_protocol')!=PROTOCOL:return None
    if scope['source_id']!=session['source_id']:raise ValueError('报告与模型来源不一致')
    limit=(snap.get('evaluation_policy') or {}).get('minimum_samples')
    if not limit or limit<2:limit=None
    samples=model_rows(c,snap,session)
    history=_policy_evidence(c,snap,session,scope)
    return dict(version=VERSION,model_ids=session['model_ids'],source_hash=session['source_hash'],
                minimum=limit,until=scope['observed_until'],model=model_score(samples,limit),matched=samples,
                thresholds={key:dict(count=len(rows),p90=quantile([x[1] for x in rows]),
                                     eligible=bool(limit and len(rows)>=limit and quantile([x[1] for x in rows])>0)) for key,rows in history.items() if rows},
                series=history,strategy=ranked(snap.get('offer_replays',[]),limit))


def candidate(c,r):
    from .energy_period_report import report_evidence
    if report_evidence(c,r)['status']!='verified':raise ValueError('原复盘依据未能核验')
    f=r['body'].get('feedback')
    if not f:
        f=compute(c,r['body']['scope'],r['body'].get('forecast_snapshot'))
    return f


def safe_strategy(item):
    return bool(item and item.get('eligible') and item.get('paired') and item.get('worst_change') is not None
                and item['worst_change']>=-EPS and item.get('regressed_hours')==0)


def enabled_parts(f):
    if not f:return []
    parts=['model'] if (f.get('model') or {}).get('eligible') else []
    strategy=f.get('strategy') or {}
    if safe_strategy(strategy) or any(safe_strategy(x) for x in strategy.get('groups',[])):parts.append('strategy')
    if any(x['eligible'] for x in f.get('thresholds',{}).values()):parts.append('thresholds')
    return parts


def decide(path,rid,body,actor,key):
    from .energy_period_report import detail
    if set(body)-{'strategy_source','expires_at'}!={'operation','expected_revision','hash','parts','confirmed','reason'} or body['confirmed'] is not True:
        raise ValueError('请明确确认试用或撤回')
    if not isinstance(body['reason'],str) or not 3<=len(body['reason'].strip())<=1200:
        raise ValueError('请填写处理依据')
    request={'kind':TRIAL,'rid':rid,'body':body}
    with opened(path,write=True) as c:
        previous=command_result(c,key,actor,request)
        if previous:return previous
        r=detail(c,rid);sid=r['source_id']
        f=candidate(c,r)
        if not f or not r.get('archive') or r['content_hash']!=body['hash']:
            raise ValueError('仅已归档且版本一致的复盘可以试用')
        prior=recent(c,TRIAL,sid) or {'revision':0}
        if type(body['expected_revision']) is not int or body['expected_revision']!=prior['revision']:raise ValueError('试用版本已变化')
        parts=body['parts']
        if not isinstance(parts,list) or not all(isinstance(x,str) for x in parts) or len(parts)!=len(set(parts)):raise ValueError('请选择不重复的试用范围')
        if body['operation']=='approve':
            if 'strategy' in parts:
                groups=(f.get('strategy') or {}).get('groups')
                if groups:
                    chosen=next((x for x in groups if x['source_hash']==body.get('strategy_source')),None)
                    if not safe_strategy(chosen):raise ValueError('请选择同一对象、同一策略的有效回放组')
                    f={**f,'strategy':chosen}
                elif body.get('strategy_source') and body['strategy_source']!=(f.get('strategy') or {}).get('source_hash'):
                    raise ValueError('所选回放组与本报告不同')
            if not parts or set(parts)-set(enabled_parts(f)):raise ValueError('样本不足或改进证据不足，不能启用')
            if not body.get('expires_at') or instant(body['expires_at'])<=instant(f['until']):
                raise ValueError('请指定晚于样本截止的试用到期时间')
            if prior.get('active') and (not prior.get('expires_at') or instant(f['until'])<prior['expires_at']):
                raise ValueError('请先撤回本来源正在试用的版本')
        elif body['operation']=='withdraw':
            if parts or not prior.get('active') or prior['report_id']!=rid:raise ValueError('撤回须对应正在试用的原报告')
        else:raise ValueError('请选择试用或撤回')
        from .energy_monitor_policy import rules,current
        policy={r['target']:r['revision'] for r in rules(current(c,sid)) if r['enabled']}
        if 'thresholds' in parts and not any(k in policy and r['eligible'] for k,r in f['thresholds'].items()):
            raise ValueError('请先启用具有足够历史数据的监测目标')
        item=dict(report_id=rid,report_hash=r['content_hash'],revision=prior['revision']+1,parts=parts,active=bool(parts),
                  reason=body['reason'].strip(),at=now(),policy=policy,evidence=f,
                  training=False,market_action=False,scope='同一来源及模型的后续研究起报')
        if parts:item['expires_at']=instant(body['expires_at'])
        item['hash']=digest(item)
        action(c,actor,TRIAL,sid,item)
        result={k:item[k] for k in ('revision','parts','active','at')}
        remember(c,key,actor,request,result)
        return result


def active(c,session,at):
    trial=recent(c,TRIAL,session['source_id'])
    if not trial or not trial['active']:return None
    if trial.get('expires_at') and instant(at)>=trial['expires_at']:return None
    f=trial['evidence']
    if (session.get('joint_protocol')!=PROTOCOL or f['source_hash']!=session['source_hash']
            or f['model_ids']!=session['model_ids'] or f['until']>at or f['version']!=VERSION):
        return None
    if digest({k:v for k,v in trial.items() if k!='hash'})!=trial['hash']:raise ValueError('试用依据已变化')
    return trial


def adaptive(c,ctx,rule):
    from .energy_simulation import get_session
    from .energy_monitor_policy import EVENT
    sim=(ctx.get('simulation') or {}).get('id')
    if not sim or not recent(c,TRIAL,ctx['source_id']):return None
    trial=active(c,get_session(c,sim),ctx['cutoff'])
    k=rule['target']
    if not trial or 'thresholds' not in trial['parts'] or trial['policy'].get(k)!=rule['revision']:return None
    f=trial['evidence']
    if not f['thresholds'].get(k,{}).get('eligible'):return None
    sample={end:v for end,v in f['series'][k] if end<ctx['cutoff']}
    for r in c.execute("""SELECT detail FROM energy_action WHERE kind=? AND object_id=?
                AND json_extract(detail,'$.session_id')=? AND json_extract(detail,'$.target')=?
                AND json_extract(detail,'$.policy_revision')=? AND json_extract(detail,'$.cutoff')<?
                ORDER BY id""",(EVENT,ctx['source_id'],sim,k,rule['revision'],ctx['cutoff'])):
        ev=json.loads(r[0]);point=ev.get('peak')
        if point and f['until']<point['end']<ctx['cutoff']:sample[point['end']]=point['error']
    sample=sorted(sample.items())[-max(f['minimum'],48):]
    if len(sample)<f['minimum']:return None
    q=quantile([v for _,v in sample])
    if q<=0:return None
    return {'trial_revision':trial['revision'],'count':len(sample),'last':sample[-1][0],'raw':q,
            'configured':rule['threshold'],'threshold':min(rule['threshold'],q),'sample_hash':digest(sample)}


def use(c,ctx,session,actor):
    """Apply only a previously authorized challenger. Original inference remains read-only."""
    if not recent(c,TRIAL,session['source_id']):return None
    bid=ctx['bundle_id'];existing=recent(c,USED,bid)
    if existing:return existing
    trial=active(c,session,ctx['cutoff'])
    if not trial:return None
    from .energy_simulation_plan import make_plan_input
    points=make_plan_input(ctx,'intraday')['points']
    projected=[]
    if 'model' in trial['parts']:
        for pt in points:
            base=number(pt.get('updated_pv'))
            if base is None or pt['start']<=ctx['cutoff']:continue
            ref=source_forecast(c,session['source_id'],pt['start'],ctx['cutoff'],session['policy'])
            if ref is None:continue
            projected.append(dict(start=pt['start'],end=pt['end'],original=base,source=ref,trial=(base+ref)/2))
    result=dict(bundle_id=bid,source_id=session['source_id'],session_id=session['id'],trial_revision=trial['revision'],
                report_id=trial['report_id'],trial_hash=trial['hash'],cutoff=ctx['cutoff'],points=projected,
                parts=trial['parts'],strategy=trial['evidence']['strategy'] if 'strategy' in trial['parts'] else None,
                at=now(),training=False,original_changed=False)
    action(c,actor,USED,bid,result)
    return result


def track(c,ctx,session,actor):
    """Append one immutable actual comparison per ended forecast and hour."""
    if not recent(c,TRIAL,session['source_id']):return
    known={r['start']:r for r in ctx['points'] if r['end']<=ctx['cutoff'] and r.get('actual_visible')}
    rows=c.execute("SELECT detail FROM energy_action WHERE kind=? AND json_extract(detail,'$.session_id')=?",(USED,session['id'])).fetchall()
    for row in rows:
        trial=json.loads(row[0])
        for x in trial['points']:
            oid=digest([trial['bundle_id'],x['start']])
            if x['start'] not in known or recent(c,SCORED,oid):continue
            actual=number(known[x['start']].get('observation_values',{}).get('solar_actual_mw'))
            if actual is None or actual<0:continue
            action(c,actor,SCORED,oid,dict(**x,report_id=trial['report_id'],revision=trial['trial_revision'],
                    actual=actual,cutoff=trial['cutoff'],observed=ctx['cutoff'],bundle=trial['bundle_id']))


def view(c,r):
    f=candidate(c,r);t=recent(c,TRIAL,r['source_id']) or {}
    same=t.get('report_id')==r['id']
    when=r['observed_until']
    if r.get('simulation_id'):
        from .energy_simulation import get_state
        when=max(when,get_state(c,r['simulation_id'])['business_time'])
    expired=bool(t.get('expires_at') and instant(when)>=t['expires_at'])
    read=lambda kind:[json.loads(x[0]) for x in c.execute("SELECT detail FROM energy_action WHERE kind=? AND json_extract(detail,'$.report_id')=? ORDER BY id",(kind,r['id']))]
    runs=read(USED);results=read(SCORED)
    return dict(report_id=r['id'],parts=enabled_parts(f),available=bool(f),minimum=f and f['minimum'],
                strategy_groups=((f or {}).get('strategy') or {}).get('groups',[]),
                model=f and f['model'],strategy=f and f['strategy'],thresholds=f and f['thresholds'],
                active=bool(t.get('active') and same and not expired),expired=expired and same,expires_at=t.get('expires_at'),selected=t.get('parts',[]) if same else [],
                revision=t.get('revision',0),other=bool(t.get('active') and not same and not expired),
                forecasts=sum(len(x['points']) for x in runs),runs=len(runs),outcome=model_score(results,None))
