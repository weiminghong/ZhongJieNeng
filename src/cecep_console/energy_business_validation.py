"""Match business-process changes through immutable report evidence."""
from .energy_store import digest
from .energy_business_calculation import number

NAMES={'execution_integrity':'执行资料与差异闭环','rule_compliance':'已选规则回执完整性'}


def samples(report,target):
    result={}
    for item in report['body'].get('business_plans',[]):
        draft=item['archive'].get('draft')
        if not draft:continue
        body=draft['body'];identity=digest([body['object_name'],body.get('object_mapping',{}).get('values')])
        comparisons={r['start']:r for r in item.get('comparisons',[])}
        recon=item.get('reconciliation')
        stale=item.get('reconciliation_stale',False)
        points={r['start']:r for r in item['points']}
        for start in item['adopted_starts']:
            p=points.get(start)
            if not p or p['end']>report['observed_until']:continue
            row=comparisons.get(start,{})
            if target=='execution_integrity':
                score=sum(number(row.get(k)) is None for k in ('submitted_quantity','day_ahead_cleared_quantity','metered_quantity','original_bill_amount'))
                score+=bool(row.get('ambiguous_records'))+bool(stale)
                # Acknowledged numerical differences are not unresolved work.
                if recon and not stale:
                    score+=sum(x['state']=='open' and (x.get('start')==start or start in x.get('starts',[])) for x in recon['issues'])
                else:score+=1
            else:
                receipts=body.get('rule_receipts',[])
                score=sum(r['report']['execution']['state']!='succeeded' for r in receipts) if receipts else 1
            key=(identity,start)
            value=dict(start=start,end=p['end'],value=score,plan=item['plan_id'],draft_hash=draft['content_hash'],
                       basis=digest([row.get('planned_quantity'),row.get('planned_quote'),p.get('run_refs'),p.get('model_pv'),p.get('model_price')]))
            if key in result:raise ValueError('同一业务对象同一小时存在多份采用，不能任选一份验证')
            result[key]=value
    return result


def evaluate(original,candidate,target):
    left,right=(samples(r,target) for r in (original,candidate));matched=[];excluded=[]
    for key in sorted(set(left)|set(right)):
        a,b=left.get(key),right.get(key)
        if not a or not b or a['end']!=b['end'] or a['basis']!=b['basis']:
            excluded.append(dict(start=key[1],reason='缺同一业务对象、同一分时计划与模型参考，未混合比较'));continue
        matched.append(dict(start=a['start'],end=a['end'],before=a['value'],after=b['value'],
                            before_plan=a['plan'],after_plan=b['plan'],before_hash=a['draft_hash'],after_hash=b['draft_hash']))
    if not matched:raise ValueError('没有相同业务范围的固定过程样本，请先补充改后实际记录')
    a,b=(sum(r[k] for r in matched)/len(matched) for k in ('before','after'))
    return dict(target=target,target_name=NAMES[target],count=len(matched),before_mae=a,after_mae=b,change=b-a,
                result='improved' if b<a else 'degraded' if b>a else 'unchanged',
                max_point_increase=max(r['after']-r['before'] for r in matched),before_max_error=max(r['before'] for r in matched),after_max_error=max(r['after'] for r in matched),
                unit='问题项/时段',matched=matched,excluded=excluded,direction_change=None,
                candidate_versions=[dict(id=candidate['id'],name='固定业务复盘',artifact_kind='period_report',manifest_hash=candidate['content_hash'])],
                validation_protocol='same_business_point_v1',scope_hash=digest([target,[(r['start'],r['end'],r['before_plan'],r['after_plan']) for r in matched]]),
                original_report_id=original['id'],candidate_report_id=candidate['id'],original_report_hash=original['content_hash'],candidate_report_hash=candidate['content_hash'],
                training_started=False,automatic_activation=False,generalization_claimed=False)
