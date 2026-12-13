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
    from .energy_business_evidence import eligible_execution
    eligible_execution(c,state['executions'],observed,p['mode'],boundary,require_all=True)
    starts=_adopted_starts(c,p,boundary)
    rows=reconcile(p,state['draft'],state['executions'],observed,starts);issues=[]
    from .energy_business_calculation import saved,PROGRAM
    calculation=next((r for r in saved(c,p['id'],boundary) if r['phase']=='execution' and r['program']==PROGRAM and r.get('intent','current')=='current'
                      and r['observed_until']==observed and r.get('business_hash')==(state['draft'] or {}).get('content_hash')
                      and r.get('execution_record_hash')==digest(state['executions'])),None)
    calculated={r['start']:r for r in calculation['rows']} if calculation else {}
    group_rounding=bool(calculation and (calculation.get('rounded_amounts') or {}).get('policy',{}).get('scope') in ('day','period'))
    for row in rows:
        if set(row.get('submission_quantities',{})) & {'rejected','cancelled'}:
            issues.append({'start':row['start'],'field':'submission_status','kind':'process','name':'申报原件为拒绝或撤销状态，须核对后续执行关联'})
        for key,label in [('submitted_quantity','申报电量'),('day_ahead_cleared_quantity','日前出清电量'),('metered_quantity','计量电量'),('original_bill_amount','账单金额')]:
            if row[key] is None:issues.append({'start':row['start'],'field':key,'kind':'missing','name':'缺'+label})
        for key,label in [('submission_difference','计划与申报电量'),('clearing_difference','申报与出清电量'),('metering_difference','出清与计量电量')]:
            if row[key] is not None and abs(row[key])>1e-8:issues.append({'start':row['start'],'field':key,'kind':'difference','name':label+'存在差异','difference':row[key],'unit':'MWh'})
        if row.get('ambiguous_records'):issues.append({'start':row['start'],'field':'record_versions','kind':'ambiguous','name':'同环节存在多个原件，不能任选一个'})
        bill=calculated.get(row['start'],{}).get('bill_comparison',{})
        row['bill_difference']=bill.get('difference')
        short=calculated.get(row['start'],{}).get('inputs',{}).get('attribute_shortfall')
        if short and short>1e-8:
            issues.append(dict(start=row['start'],field='attribute_shortfall',kind='difference',name='绿电分配超过同点上网量，超出部分不能核销',difference=short,unit='MWh'))
        if row['original_bill_amount'] is not None and not group_rounding:
            if row['bill_difference'] is None:issues.append({'start':row['start'],'field':'bill_difference','kind':'missing','name':'缺同版本同截止、同币种同口径的账单核对计算'})
            elif abs(row['bill_difference'])>1e-8:issues.append({'start':row['start'],'field':'bill_difference','kind':'difference','name':'账单声明金额与研究核算存在差异','difference':row['bill_difference'],'unit':row['bill_currency']})
    if group_rounding:
        for group in calculation.get('rounded_bill_comparisons',[]):
            if group['difference'] is None:
                issues.append(dict(start=group['start'],starts=group['starts'],field='bill_difference',kind='missing',name='汇总舍入组缺同币种同口径的完整账单'))
            elif abs(group['difference'])>1e-8:
                issues.append(dict(start=group['start'],starts=group['starts'],field='bill_difference',kind='difference',name='账单与已声明汇总舍入口径存在差异',difference=group['difference'],unit=group['currency']))
    ended=[x for x in p['points'] if x['start'] in starts and x['end']<=observed]
    if len(ended)!=len(rows):issues.append({'start':None,'field':'coverage','kind':'missing','name':'已结束采用时段缺完整计划或执行关联'})
    if not rows:issues.append({'start':None,'field':'coverage','kind':'missing','name':'尚无已结束的采用时段与执行原件'})
    for issue in issues:issue.update(id=digest(issue),state='open')
    return {'rows':rows,'issues':issues,'observed_until':observed,'captured_event_id':boundary,
            'business_hash':(state['draft'] or {}).get('content_hash'),'record_ids':sorted({rid for r in rows for rid in r['record_ids']}),
            'record_hash':digest(state['executions']),'calculation_id':calculation['id'] if calculation else None,'rounded_bill_comparisons':calculation.get('rounded_bill_comparisons',[]) if calculation else [],'archive_hash':p['archive']['snapshot_hash'],
            'adopted_starts':starts,'all_adopted_ended':bool(starts) and all(x['end']<=observed for x in p['points'] if x['start'] in starts)}


def execute(path,pid,body,actor,key):
    if not isinstance(body,dict) or set(body)-{'action','expected_revision','observed_until','reason','issue_id','confirmed','evidence'} or body.get('action') not in ('evaluate','acknowledge','close'):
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
            old_issues={x['id']:x for x in old['issues']} if old else {}
            same=bool(old and old['record_hash']==result['record_hash'] and old.get('calculation_id')==result.get('calculation_id') and old.get('adopted_starts')==result['adopted_starts'])
            for issue in result['issues']:
                if same and issue['id'] in old_issues and old_issues[issue['id']]['state']=='acknowledged':issue.update(old_issues[issue['id']])
            result['resolved_history']=(old.get('resolved_history',[]) if old else [])+[
                {**x,'state':'resolved_by_correction','resolved_at':now(),'prior_revision':old['revision']}
                for x in old_issues.values() if x['id'] not in {i['id'] for i in result['issues']}]
            result['review']=None
        else:
            if not old or body.get('confirmed') is not True:raise ValueError('请明确确认当前差异处理结果')
            fresh=evaluate(c,p,state,old['observed_until'])
            if old['record_hash']!=fresh['record_hash'] or old.get('calculation_id')!=fresh.get('calculation_id') or old.get('adopted_starts')!=fresh['adopted_starts']:raise ValueError('执行原件、采用范围或核算已变化，请先重新核对')
            if old.get('status')=='closed':raise ValueError('本版已复核销项；补正原件后请重新核对，旧版保留')
            result={k:v for k,v in old.items() if k not in ('id','event_id','revision','created_at','reason')}
            if body['action']=='acknowledge':
                issue=next((x for x in result['issues'] if x['id']==body.get('issue_id')),None)
                if not issue or issue['kind']!='difference' or issue['state']!='open':raise ValueError('只有明确的数值差异可登记处理说明；缺项须补原件后重新核对')
                issue.update(state='acknowledged',reason=why.strip(),actor=actor,at=now())
            else:
                evidence=body.get('evidence')
                if not isinstance(evidence,str) or not 3<=len(evidence.strip())<=1200:raise ValueError('请填写复核销项依据')
                if not result.get('all_adopted_ended') or any(x['state']=='open' for x in result['issues']):raise ValueError('采用范围尚未全部结束或仍有缺项及未处理差异，不能销项')
                result['review']={'actor':actor,'reason':why.strip(),'evidence':evidence.strip(),'at':now()}
        result.update(id=ident('reconciliation'),revision=(old['revision'] if old else 0)+1,created_at=now(),reason=why.strip(),
                      research_only=True,formal_settlement=False)
        result['open_count']=sum(x['state']=='open' for x in result['issues'])
        result['status']='closed' if body['action']=='close' else 'needs_attention' if result['open_count'] else 'awaiting_review'
        result['fulfilment']='research_reconciled' if result['status']=='closed' else 'in_progress'
        result['content_hash']=digest(result)
        action(c,actor,KIND,pid,result)
        if state['draft']:
            from .energy_contract_ledger import allocation_state
            allocation_state(c,p,state['draft'],'fulfilled' if result['status']=='closed' else 'adopted',actor,why.strip())
        remember(c,key,actor,payload,result);return result
