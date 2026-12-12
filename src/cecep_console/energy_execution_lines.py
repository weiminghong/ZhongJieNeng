"""Explicit multi-document allocations; originals never receive invented rows."""
import json,math
from .energy_store import opened,action,remember,command_result,ident,digest,now
from .energy_contracts import instant
KIND='business_document_allocation_v1'

def unambiguous(records,kind,stage=None):
    rows=[r for r in records if r['kind']==kind and (stage is None or r['values'].get('stage')==stage)]
    if len(rows)<=1:return True
    refs=[r.get('external') for r in rows]
    return all(refs) and len({digest(r) for r in refs})==len(refs)

def aggregate(records,kind,key,stage=None):
    chosen=[r for r in records if r['kind']==kind and (stage is None or r['values'].get('stage')==stage)]
    if len(chosen)==1:return chosen[0]['values'].get(key)
    if not chosen or not unambiguous(records,kind,stage) or any(r['values'].get(key) is None for r in chosen):return None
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
        for item in rows:
            if not isinstance(item,dict) or set(item)!={'start','end','quantity','amount'}:raise ValueError('分配行须明确起止、电量和金额，未涉及项填空')
            a,b=instant(item['start']),instant(item['end'])
            if a not in allowed or allowed[a]['end']!=b or not r['start']<=a<b<=r['end'] or a in seen:raise ValueError('分配行必须属于采用方案及原件范围，不得重复')
            seen.add(a);v={k:val for k,val in r['values'].items() if k not in ('quantity','amount')}
            for k in ('quantity','amount'):
                value=item[k]
                if k in r['values']:
                    if type(value) not in (int,float) or not math.isfinite(value) or k=='quantity' and value<0:raise ValueError('分配数值须明确且电量非负')
                    v[k]=value
                elif value is not None:raise ValueError('原件没有该分项，不能自行填入')
            clean.append({'start':a,'end':b,'values':v})
        # A replacement within this plan supersedes its prior allocation only.
        existing=[]
        latest={}
        for event in c.execute('SELECT object_id,detail FROM energy_action WHERE kind=? ORDER BY id DESC',(KIND,)):
            value=json.loads(event['detail'])
            if value['record_id']==r['id']:latest.setdefault(event['object_id'],value)
        for other,entry in latest.items():
            if other!=pid:existing+=entry['rows']
        for k in ('quantity','amount'):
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

