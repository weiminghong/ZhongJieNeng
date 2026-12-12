"""Bind actual rule execution receipts to the same business draft version."""
import json
from .energy_store import opened,action,command_result,remember,ident,now,digest

def save(path,pid,body,actor,key):
    if set(body)-{'business_draft_id','receipt_ids','reason'} or not isinstance(body.get('reason'),str) or not 3<=len(body['reason'].strip())<=1200:raise ValueError('请明确选择规则检查回执与绑定依据')
    ids=body.get('receipt_ids')
    if not isinstance(ids,list) or len(ids)>30 or any(not isinstance(x,str) for x in ids) or len(set(ids))!=len(ids):raise ValueError('规则回执须有限且不重复')
    payload={'operation':'business_rule_binding_v1','plan_id':pid,'body':body}
    with opened(path,write=True) as c:
        prior=command_result(c,key,actor,payload)
        if prior:return prior
        from .energy_plan_business import _plan,current,_content,DRAFT
        p=_plan(c,pid);state=current(c,pid);d=state['draft']
        if not d or d['id']!=body.get('business_draft_id') or not state['editable']:raise ValueError('请核对当前未归档草案版本')
        records=[]
        for rid in ids:
            r=c.execute('SELECT * FROM energy_rule_receipt WHERE id=?',(rid,)).fetchone()
            if not r or r['source_id']!=p['source_id']:raise ValueError('规则回执不属于当前来源')
            report=json.loads(r['result_json']);scope=json.loads(r['scope_json'])
            if digest(report)!=r['snapshot_hash'] or any(scope.get(k)!=p[v] for k,v in [('day','day'),('cutoff','cutoff_at'),('mode','mode'),('runs','runs')]):raise ValueError('规则回执与方案固定输入、截止或保存内容不一致')
            if r['rule_id'] and c.execute('SELECT 1 FROM energy_rule_event WHERE rule_id=?',(r['rule_id'],)).fetchone():raise ValueError('规则已撤回或替代，不能绑定新的业务草案')
            records.append({'receipt_id':rid,'hash':r['snapshot_hash'],'rule_id':r['rule_id'],'report':report})
        if records==d['body'].get('rule_receipts',[]):raise ValueError('绑定的规则回执未变化')
        normalized={**d['body'],'rule_receipts':records};new={k:v for k,v in d.items() if k not in ('event_id','at')}
        new.update(id=ident('business_draft'),revision=d['revision']+1,body=normalized,created_at=now(),reason=body['reason'].strip(),content_hash=_content(p,normalized,d['contract'],d.get('site_binding')))
        from .energy_contract_ledger import check,allocation_state
        check(c,p,new);action(c,actor,DRAFT,pid,new);allocation_state(c,p,new,'reserved',actor,body['reason'].strip())
        result={'business_draft_id':new['id'],'requires_reassessment':True,'count':len(records)};remember(c,key,actor,payload,result);return result

def issues(c,draft):
    problems=[]
    for r in (draft or {}).get('body',{}).get('rule_receipts',[]):
        if r['report']['execution']['state']!='succeeded':problems.append('已选规则核验未通过')
        if r['rule_id'] and c.execute('SELECT 1 FROM energy_rule_event WHERE rule_id=?',(r['rule_id'],)).fetchone():problems.append('已选规则已撤回或替代')
    return sorted(set(problems))

def bind_current_draft(c,pid,receipt,actor,reason):
    from .energy_plan_business import current,_plan,_content,DRAFT
    p=_plan(c,pid);state=current(c,pid);d=state['draft']
    if not d:return
    if not state['editable']:raise ValueError('业务草案已固定，不能追加新的规则绑定')
    records=d['body'].get('rule_receipts',[])+[{'receipt_id':receipt['id'],'hash':receipt['snapshot_hash'],'rule_id':receipt['rule_id'],'report':json.loads(receipt['result_json'])}]
    normalized={**d['body'],'rule_receipts':records};new={k:v for k,v in d.items() if k not in ('event_id','at')}
    new.update(id=ident('business_draft'),revision=d['revision']+1,body=normalized,reason=reason,created_at=now(),content_hash=_content(p,normalized,d['contract'],d.get('site_binding')))
    from .energy_contract_ledger import check,allocation_state
    check(c,p,new);action(c,actor,DRAFT,pid,new);allocation_state(c,p,new,'reserved',actor,reason)
