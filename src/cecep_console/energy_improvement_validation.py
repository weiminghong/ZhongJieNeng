"""Match report versions by interval, target actual and forecast cutoff."""
import json
from .energy_store import opened,action,command_result,remember,digest,ident,now
from .energy_business_calculation import number

TARGETS={'baseline_pv':('pv_actual','pv_day','日前出力'),
         'updated_pv':('pv_actual','pv_update','日内出力'),
         'baseline_price':('day_price_actual','price_day','日前电价'),
         'updated_price':('rt_price_actual','price_update','实时价格'),
         'spread':('spread_actual','price_update','日内价差'),
         'predeclaration_spread':('spread_actual','price_predeclaration','申报前价差')}


def _point_run(c,ref,start):
    """Resolve the run that actually predicted a retained rolling point."""
    if not ref or ref.get('origin')!='inference':return ref
    row=c.execute('SELECT * FROM energy_run WHERE id=?',(ref['id'],)).fetchone()
    if not row:return None
    data=json.loads(row['input_json'])
    if not data.get('joint_protocol'):return ref
    from .energy_joint_views import interval
    band=interval(c,row,start)
    rid=band.get('source_run_id')
    if not rid:return None
    result=c.execute('SELECT id,model_id,module,cutoff_at FROM energy_run WHERE id=?',(rid,)).fetchone()
    return dict(result) if result else None


def direction_change(matched, snapshots):
    bands=[(s.get('evaluation_policy') or {}).get('neutral_band') for s in snapshots]
    if bands[0]!=bands[1]:
        raise ValueError('两版中性价差口径不一致，不能判定方向改善')
    band=bands[0]
    rows=[r for r in matched if band is None or abs(r['actual'])>=band]
    a,b=(sum(r[k]*r['actual']>0 for r in rows) for k in ('before','after'))
    return dict(count=len(rows),before=a,after=b,neutral=len(matched)-len(rows),
                neutral_band=band,change=b-a)


def check_direction(result,minimum,*,direction_required=False):
    if result.get('target') not in ('spread','predeclaration_spread'):return
    counts=result.get('direction_change')
    if not counts or not counts['count'] or counts['count']<minimum:
        raise ValueError('扣除中性价差后方向样本不足，请继续观察')
    if counts['change']<0:
        raise ValueError('共同样本价差方向命中减少，不能仅凭绝对误差改善接收')
    if direction_required and not counts['change']:
        raise ValueError('本事项核对方向命中，持平不能作为改善接收')


def evaluate(c,original,candidate,target):
    from .energy_period_report import report_evidence
    from .energy_business_validation import NAMES,evaluate as business_evaluate
    if target not in TARGETS and target not in NAMES:raise ValueError('请选择预测目标或业务过程目标')
    if original['id']==candidate['id']:raise ValueError('请选另一份实际保存的复盘报告')
    if any(original[k]!=candidate[k] for k in ('source_id','period_start','period_end','mode','observed_until')):
        raise ValueError('对照报告须同来源、同期间、同观察截止和同研究模式')
    if any(report_evidence(c,r)['status']!='verified' for r in (original,candidate)):
        raise ValueError('两版报告均须保留可核验的固定输入')
    if target in NAMES:return business_evaluate(original,candidate,target)
    actual,module,name=TARGETS[target]
    snapshots=[r['body'].get('forecast_snapshot',{}) for r in (original,candidate)]
    if not all(snapshots):raise ValueError('原报告缺逐时预测快照，不能只用汇总指标宣称改进')
    refs=[{r['id']:r for r in s['runs']} for s in snapshots]
    rows=[{p['start']:p for p in s['points']} for s in snapshots]
    matched=[];excluded=[]
    for start in sorted(set(rows[0])|set(rows[1])):
        left,right=rows[0].get(start),rows[1].get(start)
        reason=''
        if not left or not right or any(number(r.get(k)) is None for r in (left,right) for k in (target,actual)):
            reason='缺同目标完整预测或实际'
        elif left['end']!=right['end'] or left[actual]!=right[actual]:reason='原生区间或实际版本不同'
        else:
            runs=[_point_run(c,refs[i].get(row.get('prediction_refs',{}).get(module)),start) for i,row in enumerate((left,right))]
            if any(r is None for r in runs) or runs[0]['cutoff_at']!=runs[1]['cutoff_at']:reason='模型输入信息截止不同或缺运行依据'
            elif runs[0]['cutoff_at']>start:reason='原起报晚于目标开始'
            elif target in ('baseline_pv','updated_pv') and any(r.get('raw_pv_actual') is not None and r['raw_pv_actual']<0 for r in (left,right)):
                reason='原始功率为负，不用截零值核准候选'
        if reason:
            excluded.append({'start':start,'reason':reason});continue
        matched.append({'start':start,'end':left['end'],'actual':left[actual],'before':left[target],'after':right[target],
                        'before_run_id':runs[0]['id'],'after_run_id':runs[1]['id'],'cutoff_at':runs[0]['cutoff_at'],
                        'before_model':runs[0]['model_id'],'after_model':runs[1]['model_id']})
    if not matched:raise ValueError('没有同区间、同实际及同信息截止的共同样本')
    before=sum(abs(r['before']-r['actual']) for r in matched)/len(matched)
    after=sum(abs(r['after']-r['actual']) for r in matched)/len(matched)
    versions=[]
    for mid in sorted({row['after_model'] for row in matched}):
        row=c.execute('SELECT id,name,status,manifest FROM energy_model WHERE id=?',(mid,)).fetchone()
        if row:versions.append({'id':mid,'name':row['name'],'status':row['status'],'manifest_hash':digest(json.loads(row['manifest']))})
    direction=direction_change(matched,snapshots) if target in ('spread','predeclaration_spread') else None
    return {'direction_change':direction,'target':target,'target_name':name,'count':len(matched),'before_mae':before,'after_mae':after,'change':after-before,
            'before_max_error':max(abs(r['before']-r['actual']) for r in matched),'after_max_error':max(abs(r['after']-r['actual']) for r in matched),
            'result':'improved' if after<before-1e-9 else 'degraded' if after>before+1e-9 else 'unchanged',
            'max_point_increase':max(abs(r['after']-r['actual'])-abs(r['before']-r['actual']) for r in matched),
            'matched':matched,'excluded':excluded,'candidate_versions':versions,'validation_protocol':'same_target_point_v2',
            'scope_hash':digest([original['source_id'],target,original['mode'],[(r['start'],r['end'],r['actual'],r['cutoff_at']) for r in matched]]),
            'original_report_id':original['id'],'candidate_report_id':candidate['id'],
            'original_report_hash':original['content_hash'],'candidate_report_hash':candidate['content_hash'],
            'training_started':False,'automatic_activation':False,'generalization_claimed':False}


def save(path,oid,body,actor,key):
    if set(body)-{'source_id','candidate_report_id','target','decision','reason','minimum_samples','max_error_increase'} or body.get('decision') not in ('accept_for_scope','reject','observe'):
        raise ValueError('请选择当前样本采用、退回或继续观察，并固定对照报告')
    if not isinstance(body.get('reason'),str) or not 3<=len(body['reason'].strip())<=1200:raise ValueError('请填写验证处理意见')
    payload={'operation':'improvement_matched_validation_v1','id':oid,'body':body}
    with opened(path,write=True) as c:
        prior=command_result(c,key,actor,payload)
        if prior:return prior
        from .energy_lifecycle import improvement_detail
        from .energy_period_report import detail
        item=improvement_detail(c,oid)
        if item['source_id']!=body.get('source_id'):raise PermissionError('改进验证来源不同')
        link=next((x for x in item['links'] if x['kind']=='period_report_instance'),None)
        if not link:raise ValueError('此事项未关联原复盘实例，请从具体报告登记改进')
        result=evaluate(c,detail(c,link['report_id']),detail(c,body.get('candidate_report_id')),body.get('target'))
        if body['decision']=='accept_for_scope' and result['result']!='improved':raise ValueError('当前共同样本未改善，请退回或继续观察')
        if body['decision']=='accept_for_scope':
            minimum=body.get('minimum_samples');limit=number(body.get('max_error_increase'))
            if type(minimum) is not int or minimum<1 or limit is None or limit<0:raise ValueError('接受前须明确最少共同样本和最大单点误差可增加量；不能使用默认阈值')
            required={'direction-0':'predeclaration_spread','direction-1':'spread'}.get(link.get('instance_id'))
            if required and result['target']!=required:
                raise ValueError('方向改进事项须验证原实例的价差目标')
            check_direction(result,minimum,direction_required=bool(required))
            if result['count']<minimum:raise ValueError('共同样本未达到本次明确的最低要求，请继续观察')
            if result['max_point_increase']>limit:raise ValueError('存在单个时段误差增量超过允许退化范围，请退回或继续观察')
            if result['validation_protocol']=='same_target_point_v2' and len(result['candidate_versions'])!=len({r['after_model'] for r in result['matched']}):raise ValueError('候选模型版本缺登记，不能接收')
        result['acceptance_policy']={'minimum_samples':body.get('minimum_samples'),'max_error_increase':body.get('max_error_increase'),'scope':'仅当前共同样本，不自动发布模型或规则'}
        receipt={'id':ident('improvement_validation'),'created_at':now(),'reason':body['reason'].strip(),'decision':body['decision'],**result}
        action(c,actor,'improvement_matched_validation_v1',oid,receipt)
        remember(c,key,actor,payload,receipt)
        return receipt
