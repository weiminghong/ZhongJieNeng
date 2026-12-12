"""Same-hour quantity, offer and environmental-rights search for research plans."""
from copy import deepcopy
from datetime import datetime
from itertools import product
import json
import math
from statistics import fmean

from .energy_store import action, command_result, digest, ident, now, opened, remember, source
from .energy_plan_business import _last, _plan, DRAFT, _content
from .energy_business_terms import selection, contract_difference, position
from .energy_business_profiles import component, components, rebuild
from .energy_business_calculation import ledger, number, calculate, KIND as CALC
from .energy_business_costs import allocate
from .energy_delivery_contract import for_period, boundary
from .energy_contract_ledger import root_id, check, allocation_state, last, STATE
from .energy_strategy import KIND as STRATEGY, deviation_cost

SEARCH='business_offer_search_v1'
IMPACT='contract_impact_v1'
APPLIED='business_optimization_applied_v1'
REPLAY='optimized_offer_replay_v1'
EPS=1e-8


def _terms(c,p,d,starts):
    """Follow replacement chains by root only. No selection by names or latest global plan."""
    from .energy_business_records import _all
    from .energy_rolling_business import _narrow
    b=_narrow(d,starts)
    records=_all(c,p['source_id'])
    old=[x['record'] for x in b.get('contracts',[])]
    by_parent={r['replaces']:r for r in records if r.get('replaces')}
    updated={}
    for original in old:
        x=original
        while x['id'] in by_parent:x=by_parent[x['id']]
        if x.get('object_name')!=original.get('object_name'):
            raise ValueError('补正原件的业务对象已改变，须另行核对主体')
        updated[original['id']]=x
    b['contract_ids']=[r['id'] for r in updated.values()]
    b['contract_id']=next(iter(b['contract_ids']),None)
    b['contracts'],b['commitments']=selection(c,p,b,b['object_name'])
    for row in b['rows']:
        prior={x['contract_id']:x['quantity'] for x in row.get('contract_allocations',[])}
        if len(old)==1 and not prior:prior[old[0]['id']]=row.get('contract_quantity')
        parts=[]
        for rid,record in updated.items():
            start=row['start'];end=starts[start]['end']
            q=for_period(record,start,end)['quantity'] if record.get('annex') else prior.get(rid)
            if q is None or (q>0 and not record['start']<=start<end<=record['end']):
                raise ValueError('补正合同缺少本时段有效分解，须重新分配')
            parts.append({'contract_id':record['id'],'quantity':q})
        if parts:
            row.update(contract_allocations=parts,contract_quantity=math.fsum(x['quantity'] for x in parts))
    return {**d,'body':b,'contract':b['contracts'][0]['record'] if b['contracts'] else None}


def distribute(green,slots):
    """Keep the batch total, splitting proportionally across eligible unstarted hours."""
    if not green:return {}
    amounts=green.get('green_rows',[])
    by_start={r['start']:r['quantity'] for r in amounts}
    total=green.get('allocated_mwh')
    if (not slots or number(total) is None or number(green.get('entitled_mwh')) is None or
            total>green['entitled_mwh']+EPS or total<0 or number(green.get('attribute_price')) is None or
            len(by_start)!=len(amounts) or not set(slots)<=set(by_start) or
            abs(math.fsum(by_start.values())-total)>EPS):
        raise ValueError('请先核对绿色权益总量、时段、批次和计价依据')
    frozen=math.fsum(v for k,v in by_start.items() if k not in slots)
    available=math.fsum(slots.values())
    remaining=total-frozen
    if remaining>available+EPS:raise ValueError('剩余可供量不足以承接绿电分配，不能自动削减权益总量')
    result={k:(remaining*cap/available if available else 0.) for k,cap in slots.items()}
    if available:
        k=max(slots,key=slots.get)
        result[k]+=remaining-math.fsum(result.values())
    return result


def _bands(c,p,points):
    from .energy_joint_views import interval
    output={}
    for name in ('pv_day','price_day','price_update'):
        rid=p['runs'].get(name)
        run=c.execute('SELECT * FROM energy_run WHERE id=?',(rid,)).fetchone()
        if (not run or run['module']!=name or run['source_id']!=p['source_id'] or run['day']!=p['day']
                or run['cutoff_at']!=p['cutoff_at'] or run['mode']!=p['mode']):
            raise ValueError('缺同源同起报的日前功率、电价或独立申报前价差')
        metadata=json.loads(run['input_json'])
        if (metadata.get('session_id')!=(p.get('simulation') or {}).get('id')
                or name=='price_update' and metadata.get('stage')!='pre_declaration'):
            raise ValueError('预测轮次或价差阶段不同，不能用于申报前寻优')
        for start,point in points.items():
            band=interval(c,run,start,'correction' if name=='price_update' else 'adopted')
            center=point.get({'pv_day':'pv','price_day':'baseline_price','price_update':'spread'}[name])
            if not band.get('available') or number(center) is None:
                raise ValueError('缺同点分位或申报前方向，不能生成完整报价')
            output.setdefault(start,{})[name]=(min(band['q10'],center),center,max(band['q90'],center))
    return output


def quote(amount,prices,mode,low,high):
    if low is None or high is None or low>high:raise ValueError('请明确有效报价上下限')
    prices=[max(low,min(x,high)) for x in prices]
    ticks=[prices[mode]] if mode<3 else prices
    pieces=[]
    for price in ticks:
        if pieces and pieces[-1]['price']==price:pieces[-1]['quantity']+=amount/len(ticks)
        else:pieces.append({'price':price,'quantity':amount/len(ticks)})
    pieces[-1]['quantity']+=amount-math.fsum(x['quantity'] for x in pieces)
    return pieces


def filled(segments,price,assumption):
    if assumption not in ('price_taker','all_accepted'):raise ValueError('未指定受理方式')
    return math.fsum(x['quantity'] for x in segments if assumption=='all_accepted' or x['price']<=price)


def _cash(d,row,A,D,R,params,fee):
    q=filled(row['segments'],D,params['fill_assumption'])
    terms=contract_difference(d,{**row['input'],'delivery_end':row['end']},D,R)
    if terms['amount'] is None:raise ValueError('合同分项缺有效计价口径')
    penalty=deviation_cost(q,max(0.,A-row['physical']),D,R,params.get('deviation_terms'))
    from .energy_business_terms import separate_attribute,attribute_volume
    eligible=attribute_volume(d,row['green'],A,q)
    attribute=eligible*row['attribute_price'] if eligible and separate_attribute(d) else 0.
    result=ledger(q,A,D,R)
    return {'net':math.fsum([result['gross'],terms['amount'],attribute,-fee,-(penalty or 0.)]),
            'assumed_accepted':q,'fee':fee,'penalty':penalty,'green_value':attribute,
            'contract_value':terms['amount'],'green_gap':row['green']-eligible}


def _starts(p,d):
    at=(p.get('simulation') or {}).get('current_business_time',p['cutoff_at'])
    entries={r['start'] for r in d['body']['rows']}
    return {x['start']:x for x in p['points'] if x['start']>=at and x['start'] in entries}


def _prepare(c,p,d,strategy):
    if p['purpose']!='day_ahead':raise ValueError('日内持仓固定，只能重排未交付权益')
    if not d or not strategy:raise ValueError('请先冻结本版策略的报量比例、费用和受理假设')
    if (p.get('simulation') and (p['simulation'].get('wall_clock') or {}).get('is_current_cycle') is False):
        raise ValueError('旧轮次的报价仅供回读')
    if strategy['source_hash']!=source(c,p['source_id'])['content_hash'] or strategy['project_hash']!=digest(p['points']):
        raise ValueError('原策略的资料或预测版本不一致')
    if digest({k:v for k,v in strategy.items() if k!='content_hash'})!=strategy['content_hash']:
        raise ValueError('冻结策略摘要不一致')
    params=strategy['parameters']
    if d['body'].get('average_power_assumption') is not True or d['body']['quote_currency']!='USD':
        raise ValueError('请明确小时平均功率假设与原币种')
    if d['body'].get('commitments'):raise ValueError('已有固定持仓，不能按未成交假设重排报价')
    pts=_starts(p,d)
    if not pts:raise ValueError('没有未来可调整的原生时段')
    if any(x['basis']=='fixed' and x['rate'] for x in params['fee_items']) and set(pts)!={x['start'] for x in strategy['rows']}:
        raise ValueError('固定费用原分配范围已改变，请明确新费用范围')
    material=_terms(c,p,d,pts)
    b=material['body']
    if b.get('rule_receipts') and b['contracts']!=d['body'].get('contracts'):
        raise ValueError('合同变化后须重新核对绑定的规则回执')
    from .energy_business_rules import issues
    if issues(c,material):raise ValueError('须先更新本版规则依据')
    bounds=_bands(c,p,pts)
    slots=[]
    for row in b['rows']:
        start=row['start'];point=pts[start]
        edge=boundary(b,row,point)
        if edge['cap'] is None or edge['reserved']>edge['available']+EPS:
            raise ValueError('可交易权益缺失或实物交付超过上限')
        volume,prices,spread=(bounds[start][k] for k in ('pv_day','price_day','price_update'))
        hours=(datetime.fromisoformat(point['end'])-datetime.fromisoformat(start)).total_seconds()/3600
        volumes=[min(edge['available'],max(0.,x*hours)) for x in volume]
        if volumes[1]+EPS<edge['reserved']:raise ValueError('实物交付超出本时段预计发电量，请先处理履约缺口')
        slots.append(dict(start=start,end=point['end'],input=row,physical=edge['reserved'],supply=volumes,
                    prices=prices,spread=spread,cap=min(edge['cap'],params['quantity_cap']),
                    low=edge['floor'],high=edge['ceiling']))
    return material,slots,params


def _make_rows(slots,params,scale,mode,green):
    rows=[]
    for s in slots:
        a=max(0.,s['supply'][1]-s['physical'])
        direction=1 if s['spread'][1]<0 else -1 if s['spread'][1]>0 else 0
        ratio=min(1.,max(0.,params['base_ratio']+scale*direction*params['adjustment_ratio']))
        q=min(s['cap'],a*ratio)
        limits=params.get('selection',{})
        step=limits.get('price_step')
        prices=s['prices']
        if step:
            lower=math.ceil(s['low']/step-EPS);upper=math.floor(s['high']/step+EPS)
            if lower>upper:raise ValueError(s['start'][11:16]+' 报价区间内没有可用步长')
            prices=[min(upper,max(lower,round(price/step)))*step for price in prices]
        if 'max_change' in limits and rows and abs(rows[-1]['quantity']-q)>limits['max_change']+EPS:
            raise ValueError(s['start'][11:16]+' 与上段报量变化超过限制')
        segments=quote(q,prices,mode,s['low'],s['high'])
        price=math.fsum(x['price']*x['quantity'] for x in segments)/q if q else segments[0]['price']
        rows.append({**s,'quantity':q,'price':price,'segments':segments})
    if 'max_total' in params.get('selection',{}) and math.fsum(r['quantity'] for r in rows)>params['selection']['max_total']+EPS:
        raise ValueError('本次累计报量超过所选时段总量上限')
    allocations=distribute(green,{r['start']:r['quantity'] for r in rows})
    return [{**r,'green':allocations.get(r['start'],0.),'attribute_price':green.get('attribute_price',0.)} for r in rows]


def _candidate(d,slots,params,scale,mode):
    green=component(d['body'],'green').get('values',{})
    rows=_make_rows(slots,params,scale,mode,green)
    outcomes=[]
    for i,j,k in product(range(3),repeat=3):
        fees=allocate(params['fee_items'],[r['supply'][i] for r in rows])
        if any(v is None for v in fees):raise ValueError('费用不足以支持全部压力情景')
        points=[_cash(d,r,r['supply'][i],r['prices'][j],r['prices'][j]+r['spread'][k],params,fee) for r,fee in zip(rows,fees)]
        outcomes.append(math.fsum(x['net'] for x in points))
    if 'min_cash' in params.get('selection',{}) and min(outcomes)<params['selection']['min_cash']-EPS:
        raise ValueError('最差情景金额低于确认底线')
    names={0:'不调量',.5:'半幅调整',1:'全幅调整'}
    return dict(scale=scale,mode=mode,name=names[scale]+' · '+['低位报价','中位报价','高位报价','三段报价'][mode],
                rows=rows,center=outcomes[13],worst=min(outcomes),best=max(outcomes),mean=fmean(outcomes),
                total=math.fsum(x['quantity'] for x in rows),green=math.fsum(x['green'] for x in rows))


def promote(entries,rule):
    """Only break a tie on the protected downside. Never relax a contract."""
    index=next((i for i,x in enumerate(entries) if x['mode']==rule['mode'] and x['scale']==rule['scale']),None)
    if index is None or entries[index]['worst']<entries[0]['worst']-EPS:return False
    entries.insert(0,entries.pop(index))
    return True


def solve(c,p,d,strategy):
    material,slots,params=_prepare(c,p,d,strategy)
    modes=range(4) if params['fill_assumption']=='price_taker' else [1]
    entries=[];excluded=[]
    for scale,mode in product((0,.5,1),modes):
        try:entry=_candidate(material,slots,params,scale,mode)
        except ValueError as err:
            excluded.append(str(err));continue
        entries.append(entry)
    if not entries:raise ValueError(excluded[0] if excluded else '无完整可比策略')
    objective=params.get('selection',{}).get('objective','feasible')
    if objective=='worst_then_mean':entries.sort(key=lambda r:(-r['worst'],-r['mean'],r['scale'],r['mode']))
    elif objective=='mean_then_worst':entries.sort(key=lambda r:(-r['mean'],-r['worst'],r['scale'],r['mode']))
    trial=None
    if p.get('simulation') and objective=='worst_then_mean':
        from .energy_feedback_trial import active,identity,assumptions,safe_strategy
        from .energy_simulation import get_session
        run=active(c,get_session(c,p['simulation']['id']),p['cutoff_at'])
        rule=run['evidence'].get('strategy') if run and 'strategy' in run['parts'] else None
        if (safe_strategy(rule) and p['created_at']>=run['at'] and rule['identity']==identity(material['body'])
                and rule['params']==assumptions(params)):
            trial={'revision':run['revision'],'report_id':run['report_id'],'name':rule['name'],'applied':False}
            trial['applied']=promote(entries,rule)
    result=dict(strategy_trial=trial,candidates=entries,skipped=len(excluded),gaps=sorted(set(excluded)),scenario_count=27,
                plan_id=p['id'],source_id=p['source_id'],business_hash=d['content_hash'],strategy_id=strategy['id'],
                strategy_hash=strategy['content_hash'],material=material,parameters=params,
                forecast_hash=digest(p['points']),cutoff=p['cutoff_at'],criterion=objective,pricing_version=2,
                formal_money=False,market_submission_performed=False)
    result['hash']=digest(result)
    return result


def _stored(c,pid,kind):
    row=c.execute('SELECT detail FROM energy_action WHERE object_id=? AND kind=? ORDER BY id DESC LIMIT 1',(pid,kind)).fetchone()
    return json.loads(row[0]) if row else None


def _guard(c,p,d):
    if not d or p['archive'] or p['versions'][-1]['id']!=p['id'] or p['analysis'].get('material_excluded'):
        raise ValueError('只允许另存当前未归档草案')
    sim=p.get('simulation')
    if sim:
        from .energy_simulation_effects import guard_plan
        guard_plan(c,p,{'expected_simulation_revision':sim['current_revision']})
        deadline=component(d['body'],'quotation').get('values',{}).get('deadline')
        if deadline and deadline<=sim['current_business_time']:raise ValueError('已过本版报价截止')
    allocation=last(c,STATE,p['family_id'])
    if allocation and allocation.get('state')=='released':raise ValueError('草案预占已释放，请先重新核对合同')
    if p['mode']=='strict':raise ValueError('现有假设仅用于公开资料研究，不能转作严格申报')


def refresh(c,pid,actor,reason):
    p=_plan(c,pid);d=_last(c,DRAFT,pid);strategy=_stored(c,pid,STRATEGY)
    try:
        _guard(c,p,d)
        result=solve(c,p,d,strategy)
    except ValueError as err:
        result={'business_hash':(d or {}).get('content_hash'),'candidates':[],'error':str(err)}
    result.update(created_at=now(),trigger=reason)
    action(c,actor,SEARCH,pid,result)
    return result


def contract_changed(c,record,actor,reason):
    """Append the impact and recompute from explicitly bound inputs in the same transaction."""
    if record.get('kind')!='contract':return
    cid=root_id(c,record)
    rows=c.execute("""SELECT p.id FROM energy_plan p WHERE p.source_id=?
        AND NOT EXISTS (SELECT 1 FROM energy_plan n WHERE p.family_id=n.family_id AND n.version>p.version)
        AND EXISTS (SELECT 1 FROM energy_action d WHERE d.object_id=p.id AND d.kind=?)""",
        (record['source_id'],DRAFT)).fetchall()
    for row in rows:
        d=_last(c,DRAFT,row['id'])
        if not any(root_id(c,x['record'])==cid for x in d['body'].get('contracts',[])):continue
        p=_plan(c,row['id'])
        previous=_stored(c,p['id'],SEARCH)
        result={'record_id':record['id'],'version':record['version'],'name':(record.get('contract_details') or {}).get('name') or '关联合同',
                'reason':reason,'draft_hash':d['content_hash'],'at':now(),'scope':'archived' if p['archive'] else 'draft'}
        if p['purpose']=='day_ahead' and not p['archive'] and _stored(c,p['id'],STRATEGY):
            latest=refresh(c,p['id'],actor,reason)
            if latest.get('error'):result['problem']=latest['error']
            elif (previous or {}).get('candidates'):
                a=previous['candidates'][0]
                b=next((x for x in latest['candidates'] if (a['scale'],a['mode'])==(x['scale'],x['mode'])),None)
                if b and [x['start'] for x in a['rows']]==[x['start'] for x in b['rows']]:
                    result['quantity_change']=b['total']-a['total']
                    result['center_change']=b['center']-a['center']
        try:
            points=_starts(p,d)
            if p['archive']:
                from .energy_plan_business import _adopted_starts
                active=set(_adopted_starts(c,p,2**63-1))
                points={k:v for k,v in points.items() if k in active}
            if points:
                now_bound=_terms(c,p,d,points)
                old={x['start']:x for x in d['body']['rows']}
                details=[]
                for r in now_bound['body']['rows']:
                    pt=points[r['start']]
                    a,b=[boundary(m['body'],q,pt) for m,q in ((d,old[r['start']]),(now_bound,r))]
                    price=position(d,pt)['day_price'] if p['purpose']=='intraday' else pt['baseline_price']
                    rt=pt.get('price') if p['purpose']=='intraday' and pt.get('updated_price') is not None else pt.get('pre_declaration_price_reference')
                    amounts=[contract_difference(m,{**q,'delivery_end':pt['end']},price,rt)['amount']
                             for m,q in ((d,old[r['start']]),(now_bound,r))]
                    details.append({'start':r['start'],'prior_cap':a['cap'],'cap':b['cap'],
                                    'prior_adjustment':amounts[0],'adjustment':amounts[1]})
                result['rows']=details
            else:result['problem']='没有待交付的生效时段，保留原执行记录'
        except ValueError as err:result['problem']=str(err)
        if p['archive'] and p.get('simulation'):
            from .energy_rolling_business import update_terms
            try:
                update_terms(c,p,actor)
            except ValueError as exc:
                result['problem']=str(exc)
        action(c,actor,IMPACT,p['id'],result)


def _merge(p,d,result,selected,why):
    original=d['body'];body=deepcopy(result['material']['body'])
    rows={r['start']:r for r in body['rows']}
    if len(rows)!=len(original['rows']) and original.get('contracts')!=body.get('contracts'):
        raise ValueError('已有交付时段不能重绑原件，请从当前可调整窗口另存')
    quotes={r['start']:r for r in original.get('quote_curves',[])}
    for x in selected['rows']:
        rows[x['start']].update(quantity=x['quantity'],price=x['price'],reason=why)
        quotes[x['start']]={'start':x['start'],'segments':x['segments']}
    body['rows']=[rows.get(r['start'],r) for r in original['rows']]
    body['quote_curves']=[quotes[t] for t in sorted(quotes)]
    body['quote_curve_stale']=False
    if component(body,'green'):
        green=component(body,'green')['values']
        prior=component(original,'green')['values']
        amounts={r['start']:r['green'] for r in selected['rows']}
        green['green_rows']=[{'start':r['start'],'quantity':amounts.get(r['start'],r['quantity'])} for r in prior['green_rows']]
        green['allocated_mwh']=prior['allocated_mwh']
    return body


def _apply(c,p,d,search,index,actor,why):
    if type(index) is not int or not 0<=index<len(search['candidates']):raise ValueError('请选择本次有效候选')
    selected=search['candidates'][index]
    body=_merge(p,d,search,selected,why)
    body['components']=rebuild(c,p,{'body':body},body)
    if body.get('profile'):body['profile']=body['components'][body['profile']['kind']]
    contract=body['contracts'][0]['record'] if body['contracts'] else None
    changes=lambda b:([dict((k,x) for k,x in r.items() if k!='reason') for r in b['rows']],
                       b.get('contracts'),b.get('quote_curves'),component(b,'green').get('values'))
    if changes(body)==changes(d['body']):raise ValueError('报量、报价、合同和权益均未变化')
    body['optimization']={'search_hash':search['hash'],'index':index,'name':selected['name'],
                          'worst':selected['worst'],'center':selected['center'],'reason':why,
                          'pricing_version':2,'selection':search['parameters'].get('selection'),'fill_assumption':search['parameters']['fill_assumption'],
                          'deviation_terms':search['parameters'].get('deviation_terms'),
                          'fee_items':search['parameters']['fee_items'],
                          'center_rows':{r['start']:dict(quantity=r['quantity'],segments=r['segments'],
                              target=r['supply'][1],day=r['prices'][1],rt=r['prices'][1]+r['spread'][1])
                              for r in selected['rows']}}
    updated=dict(id=ident('business_draft'),revision=d['revision']+1,body=body,contract=contract,
                 site_binding=d.get('site_binding'),created_at=now(),reason=why,
                 content_hash=_content(p,body,contract,d.get('site_binding')))
    check(c,p,updated)
    action(c,actor,DRAFT,p['id'],updated)
    allocation_state(c,p,updated,'reserved',actor,why)
    calculation=calculate(c,p,{'draft':updated},{'phase':'expected','business_draft_id':updated['id'],
                                               'fee_items':search['parameters']['fee_items']})
    net=calculation['totals']['net_reference']
    if net is None or not math.isclose(net,selected['center'],rel_tol=1e-12,abs_tol=1e-7):
        raise ValueError('另存后的受理量、合同或费用与候选预估不一致，请重新寻优')
    calculation.update(id=ident('calculation'),created_at=now(),reason=why)
    calculation['input_hash']=digest({k:calculation[k] for k in ('program','phase','observed_until','parameters','rows','business_hash','source_hash')})
    calculation['content_hash']=digest(calculation)
    action(c,actor,CALC,p['id'],calculation)
    result=dict(search_hash=search['hash'],candidate=index,revision=updated['revision'],draft_hash=updated['content_hash'],
                name=selected['name'],reason=why,requires_reassessment=True,market_submission_performed=False)
    action(c,actor,APPLIED,p['id'],result)
    return result


def _replay(c,p,search,until):
    from .energy_business_calculation import _observations
    from .energy_contracts import instant
    until=instant(until)
    if until<=p['cutoff_at'] or until>p['coverage_end'] or (p.get('simulation') and until>p['simulation']['current_business_time']):
        raise ValueError('回放截止须处于方案截止之后且不越过当前揭示时刻')
    common=[];skipped=[]
    for i,s in enumerate(search['candidates'][0]['rows']):
        v=_observations(c,p,until,s)
        if not v or any(number(v.get(k)) is None for k in ('power','day_price','rt_price')) or v['power']<0:
            skipped.append(s['start']);continue
        hours=(datetime.fromisoformat(s['end'])-datetime.fromisoformat(s['start'])).total_seconds()/3600
        common.append((i,v['power']*hours,v['day_price'],v['rt_price']))
    if not common:raise ValueError('没有已结束且原始功率非负的完整共同样本')
    params=search['parameters'];costs=allocate(params['fee_items'],[x[1] for x in common])
    if any(x is None for x in costs):raise ValueError('共同样本缺明确费用依据')
    if skipped and any(x['basis']=='fixed' and x['rate'] for x in params['fee_items']):
        raise ValueError('样本范围改变，不能对部分区间重复分配整期固定费')
    values=[]
    for index,entry in enumerate(search['candidates']):
        points=[]
        for (i,A,D,R),fee in zip(common,costs):
            row=entry['rows'][i]
            points.append(dict(start=row['start'],end=row['end'],actual=A,day_price=D,rt_price=R,
                               **_cash(search['material'],row,A,D,R,params,fee)))
        values.append(dict(index=index,name=entry['name'],scale=entry['scale'],mode=entry['mode'],
                           net=math.fsum(x['net'] for x in points),rows=points))
    return dict(plan_id=p['id'],observed_until=until,source_id=p['source_id'],search_hash=search['hash'],
                count=len(common),excluded=skipped,values=values,scope='固定成交假设下的事后复算',formal_money=False)


def _owner(c,p,d):
    """A reassessed copy retains the specific proposal that was actually selected."""
    data=(d or {}).get('body',{}).get('optimization')
    if not data:return p['id']
    if _stored(c,p['id'],SEARCH):return p['id']
    row=c.execute("""SELECT a.object_id FROM energy_action a JOIN energy_plan q ON q.id=a.object_id
        WHERE a.kind=? AND q.source_id=? AND q.family_id=? AND q.version<? AND json_extract(a.detail,'$.hash')=?
        ORDER BY a.id DESC LIMIT 1""",(SEARCH,p['source_id'],p['family_id'],p['version'],data['search_hash'])).fetchone()
    return row[0] if row else p['id']


def _stored_by_id(c,pid,oid):
    row=c.execute("SELECT detail FROM energy_action WHERE kind=? AND object_id=? AND json_extract(detail,'$.id')=?",
                  (STRATEGY,pid,oid)).fetchone()
    if not row:raise ValueError('冻结策略已缺失')
    s=json.loads(row[0])
    if source(c,s['source_id'])['content_hash']!=s['source_hash'] or digest({k:v for k,v in s.items() if k!='content_hash'})!=s['content_hash']:
        raise ValueError('原策略或来源已变化，请按原版本回放')
    return s


def _search(c,pid,token):
    for r in c.execute('SELECT detail FROM energy_action WHERE kind=? AND object_id=? ORDER BY id DESC',(SEARCH,pid)):
        x=json.loads(r[0])
        if token and x.get('hash')==token and digest({k:v for k,v in x.items() if k not in ('hash','created_at','trigger')})==token:
            return x
    raise ValueError('优化快照不存在或已变化')


def execute(path,pid,body,actor,key):
    if not isinstance(body,dict) or not isinstance(body.get('reason'),str) or not 3<=len(body['reason'].strip())<=1200:
        raise ValueError('请填写调整或回放依据')
    why=body['reason'].strip();op=body.get('operation')
    request={'kind':SEARCH,'pid':pid,'body':body}
    with opened(path,write=True) as c:
        old=command_result(c,key,actor,request)
        if old:return old
        p=_plan(c,pid);d=_last(c,DRAFT,pid)
        if op=='replay':
            owner=_owner(c,p,d)
            s=_search(c,owner,body.get('hash'))
            if (s['source_id']!=p['source_id'] or s['strategy_hash']!=_stored_by_id(c,owner,s['strategy_id'])['content_hash']
                    or s['forecast_hash']!=digest(p['points'])):raise ValueError('本方案预测原值已改变')
            v=_replay(c,p,s,body.get('observed_until'))
            chosen=(d or {}).get('body',{}).get('optimization') or {}
            v.update(id=ident('strategy_replay'),reason=why,created_at=now(),search_plan_id=owner,
                     applied_index=chosen.get('index') if chosen.get('search_hash')==s['hash'] else None)
            v['hash']=digest(v);action(c,actor,REPLAY,pid,v)
            result={'count':v['count'],'id':v['id']}
        else:
            _guard(c,p,d)
            if d['id']!=body.get('draft_id'):raise ValueError('业务版本已变化，请核对原方案')
            if op=='search':
                s=refresh(c,pid,actor,why)
                if s.get('error'):raise ValueError(s['error'])
                result={'hash':s['hash'],'count':len(s['candidates'])}
            elif op=='apply' and body.get('confirmed') is True:
                s=_search(c,pid,body.get('hash'))
                current=solve(c,p,d,_stored(c,pid,STRATEGY))
                if current['hash']!=s['hash']:raise ValueError('合同、报价、权益或有效期已变化，须重新寻优')
                result=_apply(c,p,d,s,body.get('index'),actor,why)
            else:raise ValueError('请明确确认另存选定策略')
        remember(c,key,actor,request,result)
        return result


def view(c,pid):
    p=_plan(c,pid);d=_last(c,DRAFT,pid)
    owner=_owner(c,p,d)
    s=_stored(c,owner,SEARCH) or {}
    replay=_stored(c,pid,REPLAY) or _stored(c,owner,REPLAY)
    candidates=[]
    for entry in s.get('candidates',[]):
        rows=[{k:x[k] for k in ('start','quantity','price','segments','physical','green','cap')} for x in entry['rows']]
        candidates.append({**entry,'rows':rows})
    latest=_stored(c,pid,IMPACT) or _stored(c,owner,IMPACT)
    problem=s.get('error')
    active=bool(d and d['content_hash']==s.get('business_hash') and candidates)
    if active and not p['archive']:
        try:
            _guard(c,p,d)
            if s.get('pricing_version')!=2 or s.get('criterion') not in ('feasible','mean_then_worst','worst_then_mean'):raise ValueError('计价程序已更新，原候选只读，请重新寻优')
            if s['hash']!=solve(c,p,d,_stored(c,pid,STRATEGY))['hash']:
                raise ValueError('时段、合同或策略依据已变化，请重新寻优')
        except ValueError as exc:
            active=False
            problem=str(exc)
    return dict(plan_id=pid,impact=latest,criterion=s.get('criterion'),constraints=s.get('parameters',{}).get('selection'),
                gaps=s.get('gaps',[]),trigger=s.get('trigger'),problem=problem,hash=s.get('hash'),
                candidates=candidates,applied=_stored(c,owner,APPLIED),draft_id=d and d['id'],current=active,
                observed_limit=(p.get('simulation') or {}).get('current_business_time',p['coverage_end']),
                strategy_trial=s.get('strategy_trial'),scenario_count=s.get('scenario_count'),eligible=p['purpose']=='day_ahead' and bool(d),
                editable=bool(not p['archive'] and p['versions'][-1]['id']==pid),
                replay={**replay,'values':[{k:r[k] for k in ('name','net','index')} for r in replay['values']]}
                       if replay and replay['search_hash']==s.get('hash') else None)
