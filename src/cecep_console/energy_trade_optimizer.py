"""Discrete joint comparison. No account mutation and no automatic approval."""
import json
from itertools import product
from decimal import Decimal, ROUND_HALF_UP
from math import prod
from .energy_trade_scope import context, balance, one, micros, scaled
from .energy_trade_decisions import eligible,current
from .energy_trade_pricing import terms_at
from .energy_store import digest


def optimize(c,scope,access,b):
    ctx=context(c,scope,access,'draft')
    plan,_,allowed=eligible(c,ctx,b['plan_id'])
    objective=b.get('objective')
    if objective not in ('worst_then_mean','mean_then_worst'):
        raise ValueError('请选择最差情景优先或平均差额优先')
    points={micros(x['start']):x for x in plan['points']}
    rows=b.get('rows')
    if not isinstance(rows,list) or not 1<=len(rows)<=24:
        raise ValueError('请选择一至二十四个调整项')
    def cents(v):
        return int((v*100).to_integral_value(rounding=ROUND_HALF_UP))
    seen=set()
    limits={}
    before={}
    caps={}
    options=[]
    frozen=[]
    excluded=[]
    for line in rows:
        pool,slot=line['pool'],line['slot']
        if (pool,slot) in seen:raise ValueError('调整项重复')
        seen.add((pool,slot))
        t=one(c,'SELECT * FROM energy_trade_slot WHERE id=? AND scope_id=?',slot,scope)
        start=t['start_us']
        if start not in allowed:raise ValueError('请仅选择未锁定的未来时段')
        p=points[start]
        limit=balance(c,scope,pool)
        limits[pool]=limit['available_wh']
        doc=one(c,'SELECT original_json FROM energy_trade_doc_rev WHERE id=?',limit['doc_rev_id'])
        contract=json.loads(doc['original_json'])
        terms=terms_at(contract,start,t['end_us'])
        if limit['resource_kind']!='physical' or not terms or terms.get('type')!='fixed':
            raise ValueError('合同替代现货试算仅支持已核定固定价格的实物合同')
        prior=current(c,pool,slot)
        old=prior['quantity_wh'] if prior else 0
        refs=[p.get('model_price'),p.get('price')]
        if None in refs:raise ValueError('量价依据不足，不能比较')
        automatic=line.get('levels')=='auto'
        if not automatic and (not isinstance(line.get('levels'),list) or not 1<=len(line['levels'])<=16):
            raise ValueError('每项须选择一至十六个候选电量')
        cap=scaled(line['cap_mwh'])
        if slot in caps and caps[slot]!=cap:raise ValueError('同一小时的可分配上限相互冲突')
        caps[slot]=cap
        before[slot]=one(c,"""SELECT coalesce(sum(e.quantity_wh),0) q FROM energy_trade_effect e
            JOIN energy_trade_pool p ON p.id=e.pool_id WHERE e.slot_id=? AND p.resource_kind='physical'
            AND NOT EXISTS(SELECT 1 FROM energy_trade_effect n WHERE n.prev_id=e.id)""",slot)['q']
        blocked=contract.get('fixed_schedule') is True or c.execute("""SELECT 1 FROM energy_trade_open o
            JOIN energy_trade_item_line l ON l.group_id=o.group_id WHERE l.slot_id=? AND l.pool_id=?""",
            (slot,pool)).fetchone() or (prior and c.execute("""SELECT 1 FROM energy_trade_allocation
            WHERE effect_id=? GROUP BY line_id HAVING sum(quantity_wh)>0""",(prior['id'],)).fetchone())
        if blocked:excluded.append(p['start'])
        if automatic:
            # Reallocation within the explicit physical ceiling. Never infer MWh from forecast MW.
            ceiling=max(0,cap-before[slot]+old)
            levels={0,ceiling//2,ceiling,min(ceiling,max(0,old+limits[pool]))}
        else:
            levels={scaled(x) for x in line['levels']}
        amounts={old} if blocked else {old,*levels}
        fee=terms.get('allocation_fee_per_mwh')
        frozen.append([pool,slot,limit['id'],old,prior['id'] if prior else None,refs])
        options.append([(q,q-old,tuple(Decimal(q-old).scaleb(-6)*(Decimal(terms['price'])-Decimal(str(ref))) for ref in refs),
                         Decimal(abs(q-old)).scaleb(-6)*Decimal(fee) if fee is not None else None) for q in sorted(amounts)])
    count=prod(map(len,options))
    if count>65536:raise ValueError('候选组合超过 65536 个，请缩小候选范围')
    best=None
    alternatives=[]
    viable=0
    failed={'balance':0,'hour':0,'fee':0}
    sample=None
    for candidate in product(*options):
        hours=before.copy()
        used=dict.fromkeys(limits,0)
        for (pool,slot,*_),(_,delta,_,_) in zip(frozen,candidate):
            used[pool]+=delta
            hours[slot]+=delta
        if any(used[k]>v for k,v in limits.items()):
            failed['balance']+=1
            continue
        if any(hours[k]>v for k,v in caps.items()):
            failed['hour']+=1
            continue
        gross=[sum(x[2][k] for x in candidate) for k in range(2)]
        if any(x[3] is None and x[1] for x in candidate):
            failed['fee']+=1
            example=dict(amounts_wh=[x[0] for x in candidate],gross_minor=list(map(cents,gross)))
            if sample is None:sample=example
            continue
        cost=sum((x[3] for x in candidate if x[1]),Decimal(0))
        values=[cents(v-cost) for v in gross]
        score=(min(values),sum(values),-sum(abs(x[1]) for x in candidate))
        if objective=='mean_then_worst':
            score=(score[1],score[0],score[2])
        viable+=1
        if len(alternatives)<3 or score>alternatives[-1][0]:
            entry=dict(amounts_wh=[x[0] for x in candidate],gross_minor=list(map(cents,gross)),
                       charge_minor=cents(cost),worst_minor=min(values),scenarios_minor=values)
            alternatives.append((score,entry))
            alternatives.sort(key=lambda pair:pair[0],reverse=True)
            del alternatives[3:]
            best=alternatives[0]
    recommend=best[1] if best and not failed['fee'] and best[0][:2]>(0,0) else None
    return dict(count=count,viable=viable,alternatives=[] if failed['fee'] else [x[1] for x in alternatives],rejected=failed,excluded=excluded,proposal=recommend,missing_fee_example=sample,
                original_wh=[x[3] for x in frozen],formal_net=None,scope='隔离演练，保持总出力不变，比较合同替代现货的差额',
                fingerprint=digest([b,ctx['clock_us'],frozen,limits,before,options and [[v[0] for v in choices] for choices in options],recommend]))
