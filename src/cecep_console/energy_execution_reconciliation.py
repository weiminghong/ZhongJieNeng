"""Frozen plan-to-document reconciliation and append-only issue dispositions."""
import json
from .energy_store import opened,action,command_result,remember,ident,now,digest
from .energy_contracts import instant

KIND='business_reconciliation_v1'


def latest(c,pid,boundary=None):
    row=c.execute('SELECT id,detail FROM energy_action WHERE kind=? AND object_id=? AND id<=? ORDER BY id DESC LIMIT 1',
                  (KIND,pid,boundary if boundary is not None else 2**63-1)).fetchone()
    return {**json.loads(row['detail']),'event_id':row['id']} if row else None


def evaluate(c,p,state,observed):
    from .energy_plan_business import reconcile,_adopted_starts
    boundary=c.execute('SELECT coalesce(max(id),0) FROM energy_action').fetchone()[0]
    starts=_adopted_starts(c,p,boundary)
    rows=reconcile(p,state['draft'],state['executions'],observed,starts);issues=[]
    from .energy_business_calculation import saved,PROGRAM
    calculation=next((r for r in saved(c,p['id'],boundary) if r['phase']=='execution' and r['program']==PROGRAM
                      and r['observed_until']==observed and r.get('business_hash')==(state['draft'] or {}).get('content_hash')
                      and r.get('execution_record_hash')==digest(state['executions'])),None)
    calculated={r['start']:r for r in calculation['rows']} if calculation else {}
    for row in rows:
        if row.get('submission_status') in ('rejected','cancelled'):
            issues.append({'start':row['start'],'field':'submission_status','kind':'process','name':'申报原件为拒绝或撤销状态，须核对后续执行关联'})
        for key,label in [('submitted_quantity','申报电量'),('day_ahead_cleared_quantity','日前出清电量'),('metered_quantity','计量电量'),('original_bill_amount','账单金额')]:
            if row[key] is None:issues.append({'start':row['start'],'field':key,'kind':'missing','name':'缺'+label})
        for key,label in [('submission_difference','计划与申报电量'),('clearing_difference','申报与出清电量'),('metering_difference','出清与计量电量')]:
            if row[key] is not None and abs(row[key])>1e-8:issues.append({'start':row['start'],'field':key,'kind':'difference','name':label+'存在差异','difference':row[key],'unit':'MWh'})
        if row.get('ambiguous_records'):issues.append({'start':row['start'],'field':'record_versions','kind':'ambiguous','name':'同环节存在多个原件，不能任选一个'})
        bill=calculated.get(row['start'],{}).get('bill_comparison',{})
        row['bill_difference']=bill.get('difference')
        if row['original_bill_amount'] is not None:
            if row['bill_difference'] is None:issues.append({'start':row['start'],'field':'bill_difference','kind':'missing','name':'缺同版本同截止、同币种同口径的账单核对计算'})
            elif abs(row['bill_difference'])>1e-8:issues.append({'start':row['start'],'field':'bill_difference','kind':'difference','name':'账单声明金额与研究核算存在差异','difference':row['bill_difference'],'unit':row['bill_currency']})
    if not rows:issues.append({'start':None,'field':'coverage','kind':'missing','name':'尚无已结束的采用时段与执行原件'})
    for issue in issues:issue.update(id=digest(issue),state='open')
    return {'rows':rows,'issues':issues,'observed_until':observed,'captured_event_id':boundary,
            'business_hash':(state['draft'] or {}).get('content_hash'),'record_ids':sorted({rid for r in rows for rid in r['record_ids']}),
            'record_hash':digest(state['executions']),'calculation_id':calculation['id'] if calculation else None,'archive_hash':p['archive']['snapshot_hash']}


def execute(path,pid,body,actor,key):
    if not isinstance(body,dict) or set(body)-{'action','expected_revision','observed_until','reason','issue_id','confirmed'} or body.get('action') not in ('evaluate','acknowledge'):
        raise ValueError('请选择执行核对或差异处理')
    why=body.get('reason')
    if not isinstance(why,str) or not 3<=len(why.strip())<=1200:raise ValueError('请填写核对依据或差异处理说明')
    payload={'operation':KIND,'plan_id':pid,'body':body}
    with opened(path,write=True) as c:
        prior=command_result(c,key,actor,payload)
        if prior:return prior
        from .energy_plan_business import current,_plan
        p=_plan(c,pid);state=current(c,pid);old=latest(c,pid)
        if not p['archive']:raise ValueError('请先确认采用方案，再进行执行对账')
        if body.get('expected_revision')!=(old['revision'] if old else 0):raise ValueError('对账版本已变化，请核对最新记录')
        if body['action']=='evaluate':
            observed=instant(body.get('observed_until'))
            if p.get('simulation') and observed>p['simulation']['current_business_time']:raise ValueError('执行核对不能越过本轮观察截止')
            result=evaluate(c,p,state,observed)
        else:
            if not old or body.get('confirmed') is not True:raise ValueError('请明确确认当前差异处理结果')
            if old['record_hash']!=digest(state['executions']):raise ValueError('执行原件已变化，请先重新核对')
            result={k:v for k,v in old.items() if k not in ('id','event_id','revision','created_at','reason')}
            issue=next((x for x in result['issues'] if x['id']==body.get('issue_id')),None)
            if not issue or issue['kind']!='difference' or issue['state']!='open':raise ValueError('只有明确的数值差异可登记处理说明；缺项须补原件后重新核对')
            issue.update(state='acknowledged',reason=why.strip(),actor=actor,at=now())
        result.update(id=ident('reconciliation'),revision=(old['revision'] if old else 0)+1,created_at=now(),reason=why.strip(),
                      research_only=True,formal_settlement=False)
        result['open_count']=sum(x['state']=='open' for x in result['issues'])
        result['status']='needs_attention' if result['open_count'] else 'research_reconciled'
        result['content_hash']=digest(result)
        action(c,actor,KIND,pid,result);remember(c,key,actor,payload,result);return result
