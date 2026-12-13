"""Explicit multi-document allocations; originals never receive invented rows."""
import json,math
from .energy_store import opened,action,remember,command_result,ident,digest,now
from .energy_contracts import instant
KIND='business_document_allocation_v1'

def line_key(ref):
    if not ref.get('document_number'):return ('legacy',digest(ref))
    return tuple(ref.get(k,'').strip() for k in ('institution','document_number','line_number'))


def guard_link(c,p,draft,record,rows=None):
    """A whole receipt and its allocations consume the same versioned balance."""
    from .energy_plan_business import _adopted_starts,LINK
    from .energy_business_records import ACTION
    from .energy_business_evidence import points
    from .energy_business_profiles import common_values
    if c.execute("SELECT 1 FROM energy_action WHERE kind=? AND json_extract(detail,'$.replaces')=?",
                 (ACTION,record['id'])).fetchone():
        raise ValueError('原件已有补正版本，请选择最新原件')
    mapping=(draft or {}).get('body',{})
    binding={**mapping.get('object_mapping',{}).get('values',{}),**common_values(mapping)}
    for field,key in [('trading_unit','trading_unit'),('node','market_node'),('market','market')]:
        value=record.get('market_scope',{}).get(field)
        if value and binding.get(key) and binding[key]!=value:
            raise ValueError('执行单据与方案交易单元、节点或市场不一致')
    starts=set(_adopted_starts(c,p,2**63-1))
    allowed={x['start']:x['end'] for x in p['points'] if x['start'] in starts}
    targets=rows if rows is not None else points(record)
    if not targets or any(allowed.get(x['start'])!=x['end'] for x in targets):
        raise ValueError('请仅关联本版当前有效采用时段，跨段原件须按实际时段分配')
    latest={}
    for ev in c.execute("""SELECT object_id,detail FROM energy_action WHERE kind=?
          AND json_extract(detail,'$.record.id')=? ORDER BY id DESC""",(LINK,record['id'])):
        latest.setdefault(ev['object_id'],json.loads(ev['detail']))
    if latest and (rows is None or any(not x.get('allocation_id') for x in latest.values())):
        raise ValueError('原件已全量关联或分配，请核对原件余额，不能重复占用')
    return [item for pid,entry in latest.items() if pid!=p['id'] for item in entry['record']['intervals']]


def submission_totals(records):
    result={}
    for row in records:
        if row['kind']!='submission':continue
        v=row['values'];key=v.get('status') or 'unknown'
        result[key]=math.fsum([result.get(key,0.),v['quantity']])
    return result


def unambiguous(records,kind,stage=None,*,legacy=False):
    rows=[r for r in records if r['kind']==kind and (stage is None or r['values'].get('stage')==stage)]
    if len(rows)<=1:return True
    refs=[r.get('external') for r in rows]
    if legacy:return all(refs) and len({digest(r) for r in refs})==len(refs)
    if kind=='submission' and len(submission_totals(rows))>1:return False
    return all(refs) and len({line_key(r) for r in refs})==len(refs)

def aggregate(records,kind,key,stage=None,*,legacy=False):
    chosen=[r for r in records if r['kind']==kind and (stage is None or r['values'].get('stage')==stage)]
    if len(chosen)==1:return chosen[0]['values'].get(key)
    if not chosen or not unambiguous(records,kind,stage,legacy=legacy) or any(r['values'].get(key) is None for r in chosen):return None
    if key in ('quantity','amount'):
        currencies={r['values'].get('currency') for r in chosen}
        if len(currencies)>1:return None
        return math.fsum(r['values'][key] for r in chosen)
    if key=='price' and kind=='clearing':
        if len({r['values'].get('currency') for r in chosen})!=1:return None
        total=math.fsum(r['values'].get('quantity',0) for r in chosen)
        if total:return math.fsum(r['values']['price']*r['values'].get('quantity',0) for r in chosen)/total
    unique={r['values'].get(key) for r in chosen}
    return next(iter(unique)) if len(unique)==1 else None

def check_native_balances(native,allocations):
    for start,original in native.items():
        selected=[x for x in allocations if x['start']==start]
        for field in ('quantity','amount'):
            if field not in original['values']:continue
            cap=original['values'][field];values=[x['values'][field] for x in selected]
            total=math.fsum(values)
            if any(x*cap<0 or cap==0 and x!=0 for x in values) or (total>cap+1e-8 if cap>=0 else total<cap-1e-8):
                raise ValueError('该原件同一时段的跨方案分配已超过原始余额')


def save(path,pid,body,actor,key):
    if set(body)!={'record_id','rows','reason'} or not isinstance(body.get('reason'),str) or len(body['reason'].strip())<3:raise ValueError('请明确单据、分配明细及依据')
    payload={'operation':KIND,'plan_id':pid,'body':body}
    with opened(path,write=True) as c:
        old=command_result(c,key,actor,payload)
        if old:return old
        from .energy_plan_business import _plan,current,LINK
        from .energy_business_records import _find
        from .energy_business_evidence import state
        p=_plan(c,pid);bs=current(c,pid);r=_find(c,body['record_id'],p['source_id']);rows=body['rows']
        if not p['archive']:raise ValueError('先确认采用对应方案，再关联执行明细')
        if r['kind']=='contract' or r['object_name']!=bs['execution_object_name']:raise ValueError('单据与采用对象或业务环节不同')
        if state(c,r['id'])['state'] in ('void','needs_correction'):raise ValueError('所选原件已作废或待补正')
        if not isinstance(rows,list) or not 1<=len(rows)<=3000:raise ValueError('请给出明确的有限分时分配，不自动均摊')
        allowed={p['start']:p for p in p['points']};clean=[];seen=set()
        native={x['start']:x for x in r.get('intervals',[])}
        for item in rows:
            if not isinstance(item,dict) or set(item)!={'start','end','quantity','amount'}:raise ValueError('分配行须明确起止、电量和金额，未涉及项填空')
            a,b=instant(item['start']),instant(item['end'])
            if a not in allowed or allowed[a]['end']!=b or not r['start']<=a<b<=r['end'] or a in seen:raise ValueError('分配行必须属于采用方案及原件范围，不得重复')
            seen.add(a)
            original=native.get(a)
            if native and (not original or original['end']!=b):raise ValueError('分配须对应原件已登记的原生明细，不拆造价格')
            original_values=original['values'] if original else r['values']
            v={k:val for k,val in original_values.items() if k not in ('quantity','amount')}
            for k in ('quantity','amount'):
                value=item[k]
                if k in r['values']:
                    if type(value) not in (int,float) or not math.isfinite(value) or k=='quantity' and value<0:raise ValueError('分配数值须明确且电量非负')
                    v[k]=value
                elif value is not None:raise ValueError('原件没有该分项，不能自行填入')
            clean.append({'start':a,'end':b,'values':v})
        # A replacement within this plan supersedes its prior allocation only.
        existing=guard_link(c,p,bs['draft'],r,clean)
        if native:
            check_native_balances(native,existing+clean)
        for k in (() if native else ('quantity','amount')):
            if k not in r['values']:continue
            total=math.fsum(x['values'][k] for x in existing+clean)
            original=r['values'][k]
            if k=='amount' and any(x['values'][k]*original<0 for x in existing+clean):
                if not math.isclose(total,original,abs_tol=1e-8):raise ValueError('含反向调整的原件分配须完整对平总额')
                continue
            if k=='amount' and original<0:
                if total<original-1e-8 or total>1e-8:raise ValueError('分配金额超出原件总额')
            elif total>original+1e-8:raise ValueError('跨方案分配合计超出原件可用总量')
        record={**r,'intervals':clean,'allocation_only':True}
        event={'id':ident('document_allocation'),'record_id':r['id'],'original_hash':digest(r),'rows':clean,'reason':body['reason'],'created_at':now()}
        action(c,actor,KIND,pid,event)
        action(c,actor,LINK,pid,{'business_draft_id':(bs['draft'] or {}).get('id'),'record':record,'allocation_id':event['id'],'check':state(c,r['id'])})
        if bs['draft']:
            from .energy_contract_ledger import allocation_state
            allocation_state(c,p,bs['draft'],'adopted',actor,'单据分配已更新，待重新对账')
        remember(c,key,actor,payload,event);return event

