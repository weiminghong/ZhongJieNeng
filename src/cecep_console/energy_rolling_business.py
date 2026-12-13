"""Compare an immutable operating plan against a newly published intraday bundle."""
from copy import deepcopy
from datetime import datetime
import json
import math

from .energy_business_profiles import component
from .energy_business_terms import position
from .energy_delivery_contract import boundary
from .energy_store import digest, action, opened, command_result, remember, encoded, now, ident
from .energy_plan_business import _last, _plan, DRAFT, ARCHIVE

CHANGE = 'rolling_business_snapshot_v1'
FORK = 'rolling_business_proposal_v1'


def difference(a,b):
    return b-a if a is not None and b is not None else None


def _flow(draft,row,point):
    body=draft['body']
    green=component(body,'green').get('values',{})
    limit=component(body,'intraday').get('values',{}).get('quantity_limit')
    from .energy_capacity import values_at
    gen=values_at(component(body,'generation').get('values',{}),point['start'])
    bound=boundary(body,row,point)
    h=(datetime.fromisoformat(point['end'])-datetime.fromisoformat(point['start'])).total_seconds()/3600
    pv=point.get('pv')
    power=min([pv]+[gen[k] for k in ('available_capacity','dispatch_limit') if k in gen]) if pv is not None else None
    energy=power*h if body.get('average_power_assumption') is True and power is not None else None
    fixed=position(draft,point)
    reserve=bound['reserved']
    uncommitted=energy-reserve if energy is not None else None
    cap=min(max(0.,uncommitted),bound['cap']) if uncommitted is not None and bound['cap'] is not None else None
    gap=difference(fixed['quantity'],uncommitted)
    allocated=next((x['quantity'] for x in green.get('green_rows',[]) if x['start']==point['start']),None)
    attr_gap=max(0.,allocated-energy) if energy is not None and allocated is not None else None
    contract=row.get('contract_quantity')
    if row.get('contract_allocations'):
        contract=math.fsum(x['quantity'] for x in row['contract_allocations'])
    risks=[]
    if power is None:risks.append('缺功率')
    elif power!=pv:risks.append('容量或调度限发')
    if energy is None:risks.append('缺电量换算依据')
    if cap is None:risks.append('缺可售权益依据')
    if uncommitted is not None and uncommitted<0:risks.append('实物交付不足')
    if green and allocated is None:risks.append('分时属性未分配')
    if attr_gap:risks.append('绿电覆盖不足')
    if fixed['quantity'] is None:risks.append('缺日前持仓')
    elif fixed['day_price'] is None:risks.append('缺同币种出清价')
    if cap is not None and fixed['quantity'] is not None and fixed['quantity']>cap:
        risks.append('持仓超过可供量')
    if gap is not None and limit is not None and abs(gap)>limit:risks.append('偏差超出处置上限')
    if row.get('quantity') is not None and cap is not None and row['quantity']>cap:
        risks.append('原报量超过当前可供量')
    if point.get('price') is None:risks.append('缺实时价格参考')
    if gap is not None and point.get('spread') is not None and gap*point['spread']<0:
        risks.append('少发价高' if gap<0 else '多发价低')
    return dict(power=power,energy=energy,available=cap,position=fixed['quantity'],anchor=fixed['day_price'],
                physical=reserve,contract=contract,green=allocated,green_short=attr_gap,gap=gap,
                uncovered=max(abs(gap)-limit,0.) if gap is not None and limit is not None else None,
                quote=row.get('price'),offered=row.get('quantity'),floor=bound['floor'],ceiling=bound['ceiling'],
                risks=risks,price=point.get('price'),spread=point.get('spread'),model_power=point.get('model_pv'),
                gross=None,net=None,cost=None,contract_value=None,exposure=None)


def _amounts(c,p,d,points,rows,side,fees):
    # Use the same two-settlement code and the same cleared quantities on both sides.
    from .energy_business_calculation import calculate
    clone={**p,'archive':None,'simulation':None,'purpose':'intraday','points':points}
    frozen={**d,'body':{**d['body'],'rows':[x for x in d['body']['rows'] if x['start'] in rows]}}
    values=calculate(c,clone,{'draft':frozen},{'phase':'expected','business_draft_id':d['id'],'fee_items':fees})
    for line in values['rows']:
        output=line['outputs'];slot=rows[line['start']][side]
        slot.update(gross=output['gross'],cost=output['cost'],net=output['net_reference'],
                    contract_value=output['contract_difference'],exposure=(output.get('deviation_exposure') or {}).get('amount'))
        slot['risks']+=output.get('missing',[])


def _previous(point,purpose):
    old=deepcopy(point)
    if purpose=='day_ahead':
        old['price']=old['updated_price']=point.get('pre_declaration_price_reference')
        old['price_anchor']={}
    elif old.get('updated_price') is None and not old.get('manual',{}).get('price'):
        old['price']=None
    return old


def material_at(c,p,d,ctx,points):
    from .energy_dispatch_search import distribute,_terms
    selected={r['start']:r for r in points}
    context={**p,'cutoff_at':ctx['cutoff'],'purpose':'intraday'}
    draft=_terms(c,context,d,selected)
    original=_narrow(d,set(selected))
    if draft['body'].get('commitments',[])!=original.get('commitments',[]):
        raise ValueError('日前持仓依据已变化，请明确重新绑定')
    green=component(draft['body'],'green').get('values')
    if green:
        caps={}
        for row in draft['body']['rows']:
            q=_flow(draft,row,selected[row['start']])
            if q['energy'] is None or row.get('quantity') is None:raise ValueError('绿电重排缺同小时电量')
            caps[row['start']]=min(q['energy'],row['quantity'])
        updated=distribute(green,caps)
        green['green_rows']=[{'start':k,'quantity':v} for k,v in updated.items()]
    return draft


def compare(c,p,d,ctx,fresh,eligible,events,expected=None):
    from .energy_business_terms import selection
    from .energy_business_rules import issues
    from .energy_business_basis import issues as basis_issues
    old={x['start']:x for x in p['points']}
    inputs={x['start']:x for x in d['body']['rows']}
    blockers=[]
    rows={};before=[];after=[]
    body=d['body']
    peers=[x for x in fresh if x['start']>ctx['cutoff'] and x['start'] in inputs and x['start'] in eligible
           and x['start'] in old and x.get('updated_pv') is not None and x.get('updated_price') is not None]
    if not peers:return None
    updated=material_at(c,p,d,ctx,peers)
    next_rows={r['start']:r for r in updated['body']['rows']}
    contract_changed=updated['body']['contracts']!=_narrow(d,set(next_rows)).get('contracts',[])
    for point in fresh:
        start=point['start']
        if start<=ctx['cutoff'] or start not in eligible or start not in inputs or start not in old:continue
        if point.get('updated_pv') is None and point.get('updated_price') is None:continue
        if old[start]['end']!=point['end']:raise ValueError('调整前后原生时段不一致')
        if point.get('updated_pv') is None or point.get('updated_price') is None:
            blockers.append(start[11:16]+' 量价修订未配齐')
            continue
        prev=_previous(old[start],p['purpose'])
        first=_flow(d,inputs[start],prev);last=_flow(updated,next_rows[start],point)
        if last['green_short']:blockers.append(start[11:16]+' 绿电属性超过可供量，须先核对分解')
        before.append({**prev,'pv':first['power']});after.append({**point,'pv':last['power']})
        rows[start]=dict(start=start,end=point['end'],before=first,after=last,manual=bool(prev.get('manual')))
    if not rows:return None
    if not contract_changed and p.get('archive') and not any(
            row['before']['power']!=row['after']['power'] or row['before']['price']!=row['after']['price']
            or row['before']['spread']!=row['after']['spread'] or row['before']['green']!=row['after']['green'] for row in rows.values()):
        blockers.append('本轮量价没有有效变化，保留原采用方案')
    projected={**p,'purpose':'intraday','cutoff_at':ctx['cutoff'],'points':after}
    blockers.extend(x['name'] for x in basis_issues(projected,d))
    blockers.extend(issues(c,d))
    if body.get('rule_receipts'):blockers.append('规则回执绑定旧预测，请用新截止重新核验')
    if body.get('quote_curve_stale'):blockers.append('原报价曲线待核对')
    when=component(body,'intraday').get('values',{}).get('execution_deadline')
    if when and when<=ctx['cutoff']:blockers.append('已过日内处置截止')
    if not body.get('average_power_assumption'):blockers.append('未声明平均功率换算依据')
    if body.get('quote_currency')!='USD':blockers.append('缺同币种量价依据')
    fees=(expected or {}).get('parameters',{}).get('fee_items')
    reduced=bool(fees and any(x['basis']=='fixed' and x['rate'] and x.get('inclusion','deduct')=='deduct' for x in fees)
                 and set(rows)!={x['start'] for x in expected['rows']})
    if reduced:fees=None
    if not blockers:
        try:
            _amounts(c,projected,d,before,rows,'before',fees)
            _amounts(c,projected,updated,after,rows,'after',fees)
        except ValueError as exc:blockers.append(str(exc))
    for item in rows.values():
        left,right=item['before'],item['after']
        item['delta']={k:difference(left[k],right[k]) for k in
                       ('power','price','energy','gap','gross','net','available','green_short','exposure')}
        item['reasons']=[title for name,title in [('power','出力修订'),('price','价格更新'),('gap','持仓偏差变化'),
                            ('green_short','属性覆盖变化')] if item['delta'][name] not in (None,0)]
        if any(x.get('trial_reference') and x['start']==item['start'] for x in peers):item['reasons'].append('组合模型试用')
        if contract_changed:item['reasons'].append('合同新版本')
        if right['green']!=left['green']:item['reasons'].append('绿电重新分配')
        if item['manual']:item['reasons'].append('原人工值待复核')
        if not item['reasons']:item['reasons'].append('新起报核对')
        item['added']=[v for v in right['risks'] if v not in left['risks']]
        item['cleared']=[v for v in left['risks'] if v not in right['risks']]
    matched=[x for x in rows.values() if x['delta']['gross'] is not None]
    result=dict(trial_hash=next((r['trial_reference']['trial_hash'] for r in peers if r.get('trial_reference')),None),
                repriced=contract_changed,material_hash=digest(updated['body']),plan_id=p['id'],plan_version=p['version'],prior_cutoff=p['cutoff_at'],source_id=p['source_id'],
                session_id=ctx['simulation']['id'],bundle_id=ctx['bundle_id'],cutoff=ctx['cutoff'],
                business_hash=d['content_hash'],draft_revision=d['revision'],object_name=body['object_name'],
                input_hash=digest([p['points'],fresh,sorted(eligible)]),calculation_id=(expected or {}).get('id'),
                triggers=[{'name':x['name'],'id':x['id'],'value':x['peak']['error'],'unit':x['unit']}
                          for x in events if x.get('triggered') and x.get('peak')],
                rows=list(rows.values()),paired=len(matched),fee_scope_changed=reduced,
                gross_change=math.fsum(x['delta']['gross'] for x in matched) if matched else None,
                source_adopted=bool(p.get('archive')),blockers=list(dict.fromkeys(blockers)),formal_money=False,
                market_action=False,protocol='rolling_business_v2')
    result['hash']=digest(result)
    return result

def _source(c,pid):
    from .energy_business_calculation import saved
    p=_plan(c,pid)
    archive=_last(c,ARCHIVE,pid)
    d=archive['draft'] if archive else _last(c,DRAFT,pid)
    if not d or not p['simulation']:raise ValueError('缺少同轮固定的分时业务方案')
    calc=next((x for x in saved(c,pid) if x['phase']=='expected' and x['business_hash']==d['content_hash']
               and x.get('intent','current')=='current'),None)
    return p,d,calc


def _targets(c,ctx):
    from .energy_simulation_plan import make_plan_input
    data=make_plan_input(ctx,'intraday')
    # A cumulative rolling run can retain older points. Use only this new window.
    stamps=None
    for m in ('pv_update','price_update'):
        run=next((r.get('run_id') for r in ctx['coverage'] if r['key']==m),None)
        info=c.execute('SELECT input_json,cutoff_at FROM energy_run WHERE id=?',(run,)).fetchone()
        if not info or info['cutoff_at']!=ctx['cutoff']:return data,[]
        saved=json.loads(info['input_json'])
        if saved.get('session_id')!=ctx['simulation']['id'] or saved.get('stage')=='pre_declaration':return data,[]
        known={x['start'] for x in saved.get('snapshots',[]) if x.get('start')}
        if not known:
            native=saved.get('native_input',{})
            full=saved.get('native_output',{}).get('future_points',[])
            known={full[i]['start'] for i in native.get('indices',[]) if 0<=i<len(full)}
        stamps=known if stamps is None else stamps & known
    selected=[x for x in data['points'] if x['start'] in stamps]
    from .energy_feedback_trial import recent,USED
    trial=recent(c,USED,ctx['bundle_id'])
    if trial and trial['session_id']==ctx['simulation']['id']:
        for x in selected:
            paired=next((r for r in trial['points'] if r['start']==x['start'] and r['original']==x['updated_pv']),None)
            if paired:
                x.update(trial_reference={**paired,'trial_hash':trial['trial_hash']},pv=paired['trial'],pv_source='approved_trial')
                x['business_reference']['pv']=paired['trial']
    return data,selected


def _eligible(p,d,active):
    if p['archive']:
        return {start for start,a in active.items() if a and a['plan_id']==p['id']}
    return {r['start'] for r in d['body']['rows'] if not active.get(r['start'])}


def freeze(c,ctx,monitor,actor):
    from .energy_simulation_effects import adoption_map
    sid=ctx['simulation']['id']
    existing=c.execute("SELECT detail FROM energy_action WHERE kind=? AND object_id=? ORDER BY id LIMIT 1",
                       (CHANGE,ctx['bundle_id'])).fetchone()
    if existing:return json.loads(existing[0])
    result={'session_id':sid,'bundle_id':ctx['bundle_id'],'cutoff':ctx['cutoff'],'items':[],'issues':[]}
    active=adoption_map(c,sid)
    ids={v['plan_id'] for k,v in active.items() if v and k>ctx['cutoff']}
    # Unconfirmed work can be reviewed separately. It cannot displace any adopted hour.
    ids.update(row[0] for row in c.execute("""SELECT p.id FROM energy_plan p
        JOIN energy_action a ON a.object_id=p.bundle_id AND a.kind='simulation_bundle_bound'
        WHERE json_extract(a.detail,'$.session_id')=? AND p.day=? AND p.source_id=? AND p.cutoff_at<?
        AND NOT EXISTS (SELECT 1 FROM energy_archive WHERE plan_id=p.id)
        AND NOT EXISTS (SELECT 1 FROM energy_plan n WHERE n.family_id=p.family_id AND n.version>p.version)
        AND EXISTS (SELECT 1 FROM energy_action b WHERE b.kind=? AND b.object_id=p.id)""",
        (sid,ctx['day'],ctx['source_id'],ctx['cutoff'],DRAFT)))
    events=monitor.get('events',[monitor])
    if ids:
        _,points=_targets(c,ctx)
        for pid in sorted(ids):
            try:
                p,d,calc=_source(c,pid)
                if p['simulation']['id']!=sid or p['source_id']!=ctx['source_id'] or p['day']!=ctx['day']:continue
                if p['cutoff_at']>=ctx['cutoff']:continue
                from .energy_contract_ledger import last,STATE
                if not p['archive'] and (last(c,STATE,p['family_id']) or {}).get('state')=='released':continue
                receipt=compare(c,p,d,ctx,points,_eligible(p,d,active), events,calc)
                if receipt:result['items'].append(receipt)
            except ValueError as exc:
                result['issues'].append({'plan_id':pid,'reason':str(exc)})
    action(c,actor,CHANGE,ctx['bundle_id'],result)
    return result


def update_terms(c,p,actor):
    """Reissue only this plan's comparison at the current published cutoff."""
    from .energy_simulation import get_state,latest_session
    from .energy_context import bundle_context
    from .energy_simulation_effects import adoption_map
    from .energy_monitor_policy import events_for
    sid=p['simulation']['id'];state=get_state(c,sid)
    if state['state']!='ready' or state['phase']!='intraday' or not state.get('bundle_id'):return
    if latest_session(c,p['source_id'])['id']!=sid:return
    bid=state['bundle_id']
    ctx=bundle_context(c,bid)
    previous=recorded(c,bid)
    data={k:v for k,v in previous.items() if k not in ('event_id','at')}
    data.update(bundle_id=bid,session_id=sid,cutoff=ctx['cutoff'])
    for key in ('items','issues'):data[key]=[x for x in data[key] if x['plan_id']!=p['id']]
    try:
        _,points=_targets(c,ctx)
        _,d,calc=_source(c,p['id'])
        events=[v for v in events_for(c,p['source_id']) if v['session_id']==sid and v['cutoff']==ctx['cutoff']]
        current=compare(c,p,d,ctx,points,_eligible(p,d,adoption_map(c,sid)),events,calc)
        if current:data['items'].append(current)
    except ValueError as exc:data['issues'].append({'plan_id':p['id'],'reason':str(exc)})
    action(c,actor,CHANGE,bid,data)


def recorded(c,bundle):
    r=_last(c,CHANGE,bundle)
    return r or {'items':[],'issues':[]}


def view(c,pid):
    from .energy_simulation import get_state, latest_session
    from .energy_simulation_effects import plan_scope
    row=c.execute('SELECT id,source_id,bundle_id,day,points_json,analysis_json,purpose FROM energy_plan WHERE id=?',(pid,)).fetchone()
    p={**dict(row),'points':json.loads(row['points_json'])}
    scope=plan_scope(c,p)
    if not scope:return {'items':[],'issues':[]}
    state=get_state(c,scope['id'])
    applied=_last(c,FORK,pid)
    origin=json.loads(p['analysis_json']).get('rolling_reference')
    history=[{**(applied or origin)['receipt'],'opened':True,'can_prepare':False}] if applied or origin else []
    latest=state.get('bundle_id')
    via=(json.loads(p['analysis_json']).get('input_selection') or {}).get('bundle_id')
    current=recorded(c,latest)
    matching=[x for x in current['items'] if x['plan_id']==pid]
    data=current if matching or not via or any(x['plan_id']==pid for x in current['issues']) else recorded(c,via)
    linked=not history and via and via==data.get('bundle_id')
    items=[]
    for x in data['items']:
        if (x['plan_id']!=pid and not linked) or x['session_id']!=scope['id']:continue
        original=_last(c,DRAFT,x['plan_id'])
        if not original or original['content_hash']!=x['business_hash']:continue
        existing=c.execute("SELECT object_id FROM energy_action WHERE kind=? AND json_extract(detail,'$.receipt.hash')=? ORDER BY id LIMIT 1",(FORK,x['hash'])).fetchone()
        live=(latest==x['bundle_id'] and state['state']=='ready' and latest_session(c,p['source_id'])['id']==scope['id']
              and all(r['start']>scope['current_business_time'] for r in x['rows']))
        if live and x['source_adopted'] and not existing:
            from .energy_context import bundle_context
            from .energy_simulation_effects import adoption_map
            try:
                source_plan,d,calc=_source(c,x['plan_id'])
                ctx=bundle_context(c,x['bundle_id'])
                _,peers=_targets(c,ctx)
                events=[{'name':q['name'],'id':q['id'],'peak':{'error':q['value']},'unit':q['unit'],'triggered':True}
                        for q in x['triggers']]
                fresh=compare(c,source_plan,d,ctx,peers,_eligible(source_plan,d,adoption_map(c,scope['id'])),events,calc)
                if not fresh or not all(r['start']>scope['current_business_time'] for r in fresh['rows']):
                    raise ValueError('当前已无可调整时段')
                if x['hash']!=fresh['hash']:
                    x={**fresh,'superseded_snapshot':x['hash']}
                    existing=c.execute("SELECT object_id FROM energy_action WHERE kind=? AND json_extract(detail,'$.receipt.hash')=? ORDER BY id LIMIT 1",(FORK,x['hash'])).fetchone()
            except ValueError as exc:x={**x,'blockers':[*x['blockers'],str(exc)]}
        elif x.get('protocol')!='rolling_business_v2':
            x={**x,'blockers':[*x['blockers'],'原版计算口径已更新，仅供回读']}
        if x.get('trial_hash'):
            from .energy_feedback_trial import recent,TRIAL
            if x['trial_hash']!=(recent(c,TRIAL,p['source_id']) or {}).get('hash'):
                x={**x,'blockers':[*x['blockers'],'该组合已撤回，请使用后续起报']}
        items.append({**x,'can_prepare':bool(live and x['source_adopted'] and not existing and not x['blockers']),
                      'created_plan':existing[0] if existing else None,'live':live})
    return {'items':sorted(items,key=lambda x:not x['source_adopted'])+history,'revision':state['revision'],
            'issues':[x['reason'] for x in data['issues'] if x['plan_id'] in (None,pid)]}


def description(receipt):
    parts=['上次采用与新起报的同点试算，持仓固定，执行状态尚未确认。按传入的当前业务版本复核。']
    parts.extend(x['name']+'触发' for x in receipt['triggers'])
    def change(v):return format(v,'.5g') if v is not None else '未能比较'
    for row in receipt['rows']:
        delta=row['delta']
        parts.append(row['start'][11:16]+' UTC 出力变化 '+change(delta['power'])+' MW，参考价变化 '+
                     change(delta['price'])+' 美元/MWh，持仓偏差 '+change(row['after']['gap'])+
                     ' MWh，需核对 '+('、'.join(row['after']['risks']) or '调整依据'))
    return '。'.join(parts+receipt['blockers'])


def guard_trial(c,sid,points):
    from .energy_feedback_trial import recent,TRIAL
    for point in points:
        if point.get('trial_reference') and point['trial_reference']['trial_hash']!=(recent(c,TRIAL,sid) or {}).get('hash'):
            raise ValueError('该试用版本已撤回或被替换，请核对最新起报')


def require_current(c,p,d):
    from .energy_simulation_effects import adoption_map
    from .energy_simulation import get_state
    from .energy_business_terms import selection
    original=p['analysis']['rolling_reference']['receipt']
    if get_state(c,original['session_id']).get('bundle_id')!=original['bundle_id']:
        raise ValueError('滚动预测已更新，请核对新起报后再确认')
    mapping=adoption_map(c,original['session_id'])
    for point in p['points']:
        if (mapping.get(point['start']) or {}).get('plan_id')!=original['plan_id']:
            raise ValueError('原采用范围已被其他版本替换，请核对最新记录')
    guard_trial(c,p['source_id'],p['points'])
    selected=_narrow(d,{r['start'] for r in p['points']})
    current=selection(c,p,selected,selected['object_name'])
    if current!=(selected.get('contracts',[]),selected.get('commitments',[])):
        raise ValueError('合同或持仓已更新，请重新绑定后研判')


def _narrow(d,starts):
    from .energy_business_profiles import components
    body=deepcopy(d['body'])
    body['rows']=[r for r in body['rows'] if r['start'] in starts]
    for field,ids in [('commitments','commitment_ids'),('contracts','contract_ids')]:
        if not body.get(field):continue
        body[field]=[x for x in body[field] if any(x['record']['start']<=start<x['record']['end'] for start in starts)]
        body[ids]=[x['record']['id'] for x in body[field]]
    if 'contract_ids' in body:
        current=set(body['contract_ids'])
        body['contract_id']=body['contract_ids'][0] if current else None
        for row in body['rows']:
            if 'contract_allocations' in row:
                row['contract_allocations']=[x for x in row['contract_allocations'] if x['contract_id'] in current]
    if body.get('quote_curves'):
        body['quote_curves']=[r for r in body['quote_curves'] if r['start'] in starts]
    body.pop('trade_limits',None)
    body.pop('optimization',None)
    body['components']=components(body)
    generation=component(body,'generation').get('values')
    if generation and 'capacity_periods' in generation:
        generation['capacity_periods']=[r for r in generation['capacity_periods'] if r['start'] in starts]
    green=component(body,'green').get('values')
    if green and 'green_rows' in green:
        green['green_rows']=[r for r in green['green_rows'] if r['start'] in starts]
        green['allocated_mwh']=math.fsum(r['quantity'] for r in green['green_rows'])
    return body


def constrained_points(points,receipt):
    rows={r['start']:r for r in receipt['rows']}
    result=deepcopy(points)
    for point in result:
        value=rows[point['start']]['after']['power']
        if value is not None and point['pv']!=value:
            point['constraint_reference']=dict(unconstrained=point['pv'],adopted=value,business_hash=receipt['business_hash'],kind='saved_generation_constraints')
            point['pv_source']='capacity_constraint'
            point['pv']=value
            point.setdefault('business_reference',{})['pv']=value
    return result


def prepare(path,pid,body,actor,key):
    from .energy_context import bundle_context
    from .energy_simulation_effects import guard_plan,adoption_map
    from .energy_workflow import candidate_summary
    from .energy_plan_business import _content
    from .energy_business_profiles import rebuild
    from .energy_contract_ledger import check,allocation_state
    from .energy_simulation_risk import report
    from .energy_plan_risk import facts as risk_facts
    from .energy_business_calculation import calculate,KIND
    if (set(body)!={'hash','expected_revision','reason'} or type(body['expected_revision']) is not int
            or not isinstance(body['reason'],str) or not 3<=len(body['reason'].strip())<=1200):
        raise ValueError('请核对本次调整范围并填写调整依据')
    payload={'kind':FORK,'plan':pid,'body':body}
    with opened(path,write=True) as c:
        prior=command_result(c,key,actor,payload)
        if prior:return prior
        listing=view(c,pid)
        item=next((x for x in listing['items'] if x['hash']==body['hash']),None)
        if not item or not item['can_prepare'] or listing['revision']!=body['expected_revision']:
            raise ValueError('当前预测、可调整时段或草案状态已变化，请核对最新变化')
        bid=item['bundle_id']
        ctx=bundle_context(c,bid)
        p,d,calc=_source(c,item['plan_id'])
        data,fresh=_targets(c,ctx)
        starts={r['start'] for r in item['rows']}
        decision=guard_plan(c,p,{'expected_simulation_revision':listing['revision']},starts)
        active=adoption_map(c,decision['id'])
        events=[{'name':x['name'],'id':x['id'],'peak':{'error':x['value']},'unit':x['unit'],'triggered':True} for x in item['triggers']]
        frozen=compare(c,p,d,ctx,fresh,_eligible(p,d,active),events,calc)
        if not frozen or frozen['hash']!=item['hash'] or frozen['blockers']:
            raise ValueError('生效方案、合同或持仓依据已变化，请核对原版本')
        points=constrained_points([x for x in fresh if x['start'] in starts],frozen)
        guard_trial(c,p['source_id'],points)
        why=body['reason'].strip()
        oid,family=ident('plan'),ident('family')
        analysis={'intent':'retrospective','mode':'deterministic_tools_only','status':'pending','manual_revision':True,
                  'simulation_basis':data['basis'],'simulated_adoption':True,'missing_items':data['missing'],
                  'rolling_reference':{'receipt':frozen},'summary':'','recommendations':[],'counterview':[],'risks':[],
                  'input_selection':{'bundle_id':bid,'context_key':ctx['context_key']}}
        ctx['analysis_current']=False
        analysis['adopted_risk']=report(ctx,'intraday',previous=p['analysis'].get('adopted_risk'),points=points)
        facts=[f for f in data['evidence_facts'] if not f.get('start') or f['start'] in starts]+risk_facts(analysis['adopted_risk'])
        runs={r['key']:r['run_id'] for r in ctx['coverage']}
        c.execute('INSERT INTO energy_plan VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
            (oid,family,1,now(),actor,p['source_id'],bid,p['day'],ctx['cutoff'],p['mode'],'intraday',points[0]['start'],
             points[-1]['end'],encoded(runs),None,why,encoded(analysis),encoded(points),encoded(facts),encoded(candidate_summary(points))))
        action(c,actor,'simulation_plan_forked_from_archive',oid,{'archived_plan_id':p['id'],'session_id':decision['id'],
               'decision_time':decision['current_business_time'],'future_starts':sorted(starts)})
        new=_plan(c,oid);material=material_at(c,p,d,ctx,points)['body']
        contracts=material.get('contracts',[])
        contract=contracts[0]['record'] if contracts else None
        quotation=component(material,'quotation').get('values',{})
        if quotation.get('deadline') and quotation['deadline']<=ctx['cutoff']:
            material['components'].pop('quotation',None)
            if (material.get('profile') or {}).get('kind')=='quotation':material.pop('profile')
        material['components']=rebuild(c,new,{'body':material},material)
        if material.get('profile'):material['profile']=material['components'][material['profile']['kind']]
        draft={'id':ident('business_draft'),'revision':1,'body':material,'contract':contract,'site_binding':d.get('site_binding'),
               'created_at':now(),'reason':why,'inherited_from':d['id'],'content_hash':_content(new,material,contract,d.get('site_binding'))}
        check(c,new,draft)
        action(c,actor,DRAFT,oid,draft)
        allocation_state(c,new,draft,'reserved',actor,why)
        fees=calc['parameters'].get('fee_items') if calc and not frozen['fee_scope_changed'] else None
        result=calculate(c,new,{'draft':draft},{'business_draft_id':draft['id'],'phase':'expected','fee_items':fees})
        receipt={'id':ident('calculation'),'created_at':now(),'reason':why,**result}
        receipt['input_hash']=digest({k:receipt[k] for k in ('program','phase','observed_until','parameters','rows','business_hash','source_hash')})
        receipt['content_hash']=digest(receipt)
        action(c,actor,KIND,oid,receipt)
        action(c,actor,FORK,oid,{'receipt':frozen,'reason':why})
        response={'plan_id':oid,'requires_reassessment':True,'adopted':False}
        remember(c,key,actor,payload,response)
        return response
