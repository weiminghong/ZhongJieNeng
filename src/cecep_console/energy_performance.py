"""Post-reconciliation amounts, certificate retirement and cash collection."""
import json
import math
from decimal import Decimal

from .energy_store import opened, action, now, command_result, remember, digest
from .energy_contracts import instant
from .energy_delivery_contract import nonnegative
from .energy_business_profiles import component

KIND='contract_performance_v1'


def latest(c,pid,at=None):
    row=c.execute('SELECT detail FROM energy_action WHERE kind=? AND object_id=? AND id<=? ORDER BY id DESC LIMIT 1',
                  (KIND,pid,at if at is not None else 2**63-1)).fetchone()
    return json.loads(row[0]) if row else None


def view(c,p,draft,review):
    result=latest(c,p['id'])
    green=component(draft['body'],'green').get('values') if draft else None
    ready=bool(draft and review and review['status']=='closed' and not review.get('stale'))
    stale=bool(result and (not ready or result['review_id']!=review['id']))
    status='待登记'
    if result:
        status=('待重核' if stale else '已核平' if result['matched'] else '待退补' if result['balance']<0
                else '已逾期' if result['due_at']<now() else '部分收款' if result['paid'] else '待收款')
    return {'ready':ready,'green':bool(green),'record':result,'stale':stale,'payment_status':status}


def _text(data,key):
    s=data.get(key)
    if not isinstance(s,str) or not 2<=len(s.strip())<=360:raise ValueError('请填写原件编号、适用依据与处理理由')
    return s.strip()


def _money(v):
    if type(v) not in (int,float) or not math.isfinite(v):raise ValueError('请明确实际金额，未发生也须按凭据填写零值')
    return Decimal(str(v))


def save(path,pid,body,actor,key,operator):
    required={'expected_revision','review_id','payment_reference','due_at','paid_at','paid','recovery','penalty','adjustment','currency','basis','reason','confirmed','charges_separate','green'}
    if isinstance(body,dict) and body.get('reversal'):required.add('reversal')
    if not isinstance(body,dict) or set(body)!=required or body['confirmed'] is not True or body['charges_separate'] is not True:
        raise ValueError('须核对收款依据及费用归属，已计费用不得重复扣除')
    payload={'operation':KIND,'plan_id':pid,'body':body}
    with opened(path,write=True) as c:
        cached=command_result(c,key,actor,payload)
        if cached:return cached
        from .energy_plan_business import current
        from .energy_business_calculation import saved
        state=current(c,pid)
        draft=state['draft']
        review=state['reconciliation']
        if not state['performance']['ready'] or body['review_id']!=review['id']:
            raise ValueError('须先完成当前采用版本的账单复核销项')
        prior=state['performance']['record']
        if type(body['expected_revision']) is not int or body['expected_revision']!=(prior or {}).get('revision',0):
            raise ValueError('履约记录版本已变化')
        calc=next((x for x in saved(c,pid) if x['id']==review['calculation_id']),None)
        if not calc or calc['totals']['net_reference'] is None or calc['currency']!=body['currency']:
            raise ValueError('缺同币种、费用完整的本版核算回执')
        due=instant(body['due_at'])
        paid_at=instant(body['paid_at']) if body['paid_at'] else None
        paid=_money(body['paid'])
        if (paid and not paid_at) or (paid_at and paid_at>now()):raise ValueError('非零实收须有已发生的收付日期')
        recovery=_money(nonnegative(body['recovery']))
        penalty=_money(nonnegative(body['penalty']))
        adjustment=_money(body['adjustment'])
        reference=_text(body,'payment_reference')
        reversal=body.get('reversal')
        if reversal:
            if not prior or not isinstance(reversal,dict) or set(reversal)!={'reference','prior_revision','reason'}:
                raise ValueError('冲正须明确原版次、冲正凭据和依据')
            if reversal['prior_revision']!=prior['revision'] or reference==prior['payment_reference']:
                raise ValueError('请从最新收付记录冲正并填写新收付凭据')
            ref=_text(reversal,'reference')
            if ref in (reference,prior['payment_reference']):raise ValueError('冲正凭据须独立于收付凭据')
            reversal=dict(reference=ref,reason=_text(reversal,'reason'),prior_revision=prior['revision'],previous_hash=prior['hash'])
        if prior and paid<_money(prior['paid']) and not reversal:
            raise ValueError('累计收付减少，请登记冲正凭据')
        previous={}
        for row in c.execute('SELECT object_id, detail FROM energy_action WHERE kind=? ORDER BY id DESC',(KIND,)):
            other=json.loads(row['detail'])
            old_ref=(other.get('reversal') or {}).get('reference')
            if old_ref==reference or reversal and reversal['reference'] in (old_ref,other['payment_reference']):
                raise ValueError('冲正凭据已登记，不能重复使用')
            if row['object_id']==pid:continue
            if other['payment_reference']==reference:raise ValueError('该收付凭据行已用于其他方案')
            previous.setdefault(row['object_id'],other)
        values=component(draft['body'],'green').get('values')
        green=body['green']
        old_attribute=sum((_money(q['outputs']['green_attribute']) for q in calc['rows']),Decimal(0))
        attribute=Decimal(0)
        if values:
            if not isinstance(green,dict) or set(green)!={'count','mwh_per_certificate','unit_price','proof','carry_mwh'}:
                raise ValueError('请按绿电原件填写证书数量、折算依据、单价和结转量')
            count=green['count']
            factor=nonnegative(green['mwh_per_certificate'])
            if type(count) is not int or count<0 or not factor:raise ValueError('核销张数须为非负整数，折算电量须为正')
            proof=_text(green,'proof')
            if any((r.get('green') or {}).get('proof')==proof for r in previous.values()):
                raise ValueError('该绿证核销凭据行已被其他方案使用')
            eligible=sum(q['inputs']['green_attribute']['quantity'] for q in calc['rows'])
            used=count*factor
            if not math.isclose(used+nonnegative(green['carry_mwh']),eligible,abs_tol=1e-8,rel_tol=0):
                raise ValueError('核销折算量与结转量之和必须等于本版已核对属性电量')
            key_pair=(values['attribute_batch'],values['rights_owner'])
            consumed=sum(r['green']['used_mwh'] for r in previous.values() if r.get('green') and
                         (r['green']['batch'],r['green']['owner'])==key_pair)
            if consumed+used>values['entitled_mwh']+1e-8:raise ValueError('绿证累计核销超过原批次权益')
            from .energy_business_terms import separate_attribute
            if not separate_attribute(draft) and green['unit_price']!=0:
                raise ValueError('合同已含环境属性价，核销不得重复收取属性金额')
            attribute=_money(nonnegative(green['unit_price']))*count
            green=dict(green,proof=proof,used_mwh=used,batch=key_pair[0],owner=key_pair[1],amount=float(attribute))
        elif green is not None:raise ValueError('本版未选择绿电权益，不能追加核销量')
        rounded=calc.get('rounded_amounts')
        base_amount=Decimal(rounded['totals']['net_reference']) if rounded else _money(calc['totals']['net_reference'])
        receivable=base_amount-old_attribute+attribute-recovery-penalty+adjustment
        balance=receivable-paid
        record=dict(revision=body['expected_revision']+1,review_id=review['id'],calculation_id=calc['id'],
                    business_hash=draft['content_hash'],ledger_amount=str(base_amount),rounding=rounded['policy'] if rounded else None,payment_reference=reference,paid=float(paid),paid_at=paid_at,due_at=due,
                    recovery=float(recovery),penalty=float(penalty),adjustment=float(adjustment),currency=calc['currency'],
                    prior_attribute=float(old_attribute),green=green,receivable=float(receivable),balance=float(balance),
                    matched=abs(balance)<Decimal('0.00000001'),basis=_text(body,'basis'),reason=_text(body,'reason'),
                    operator_name=operator,created_at=now(),formal_settlement=False)
        if reversal:
            record['reversal']=reversal
            if prior.get('green') and green and green['used_mwh']!=prior['green']['used_mwh'] and green['proof']==prior['green']['proof']:
                raise ValueError('核销量变化须提供新的核销凭据')
        record['payment_delta']=float(paid-_money(prior['paid'])) if prior else float(paid)
        if prior and not reversal and prior['green'] and (not green or green['used_mwh']<prior['green']['used_mwh'] or green['proof']!=prior['green']['proof']):
            raise ValueError('已核销权益不可覆盖或再次释放，请先核对原冲正凭据')
        record['hash']=digest(record)
        action(c,actor,KIND,pid,record)
        remember(c,key,actor,payload,record)
        return record


def contributions(item):
    draft=item.get('archive',{}).get('draft') or {}
    records={x['record']['id']:x['record'] for x in draft.get('body',{}).get('contracts',[])}
    review=item.get('reconciliation') or {}
    calc=next((r for r in item.get('calculations',[]) if r['phase']=='execution' and r['id']==review.get('calculation_id')),None)
    if not calc or item.get('reconciliation_stale'):return []
    rows=[]
    for rid,record in records.items():
        parts=[q for row in calc['rows'] for q in row['inputs']['contract_parts'] if q['record_id']==rid]
        if not parts or any(q.get('difference') is None or q.get('quantity') is None for q in parts):continue
        info=record.get('contract_details',{})
        rows.append({'name':info.get('name') or record['object_name'],'number':info.get('number'),'version':record['version'],
                     'quantity':math.fsum(q['quantity'] for q in parts),'difference':math.fsum(q['difference'] for q in parts),
                     'currency':calc['currency'],'count':len(parts),'closed':review.get('status')=='closed'})
    return rows
