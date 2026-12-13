"""Human acceptance of a verified candidate version; activation is separate."""
import json
from .energy_store import opened,action,command_result,remember,digest,now
KIND='improvement_candidate_acceptance_v1'

def current(c,oid):
    r=c.execute('SELECT detail FROM energy_action WHERE kind=? AND object_id=? ORDER BY id DESC LIMIT 1',(KIND,oid)).fetchone()
    return json.loads(r['detail']) if r else None

def save(path,oid,body,actor,key):
    if set(body)-{'validation_id','expected_revision','decision','target_version','reason','confirmed'} or body.get('decision') not in ('accept','reject','observe','withdraw') or body.get('confirmed') is not True:raise ValueError('请明确确认候选版本的接收、退回、观察或撤回')
    for field in ('target_version','reason'):
        if not isinstance(body.get(field),str) or not 3<=len(body[field].strip())<=1200:raise ValueError('请填写明确的目标版本及处理理由')
    payload={'operation':KIND,'improvement_id':oid,'body':body}
    with opened(path,write=True) as c:
        old=command_result(c,key,actor,payload)
        if old:return old
        prior=current(c,oid)
        if body.get('expected_revision')!=(prior['revision'] if prior else 0):raise ValueError('候选接收状态已变化，请核对最新记录')
        r=c.execute("SELECT detail FROM energy_action WHERE kind='improvement_matched_validation_v1' AND object_id=? AND json_extract(detail,'$.id')=?",(oid,body.get('validation_id'))).fetchone()
        if not r:raise ValueError('请选择本改进事项的实际同样本验证回执')
        validation=json.loads(r['detail'])
        if body['decision']=='accept' and validation['decision']!='accept_for_scope':raise ValueError('验证尚未达到明确接收条件，不能接收候选')
        if body['decision']=='accept' and (not validation.get('candidate_versions') or validation.get('validation_protocol') not in ('same_target_point_v2','same_business_point_v1')):
            raise ValueError('候选缺少逐时退化校验或固定版本，请按相同起报重新验证')
        if body['decision']=='accept' and validation.get('target') in ('spread','predeclaration_spread'):
            from .energy_improvement_validation import check_direction
            check_direction(validation,validation.get('acceptance_policy',{}).get('minimum_samples') or 1)
        if body['decision']=='withdraw' and (not prior or prior['decision']!='accept'):raise ValueError('只有已接收候选可撤回')
        if body['decision']=='withdraw' and (prior['validation_id']!=body['validation_id'] or prior['target_version']!=body['target_version'].strip()):
            raise ValueError('撤回必须对应当前接收的原验证和目标版本')
        from .energy_change_release import current as current_release
        release=current_release(c,oid)
        if release and release['state']=='trial_approved':
            raise ValueError('请先由发布岗撤回当前试运行批准，再变更候选接收记录')
        record={'revision':(prior['revision'] if prior else 0)+1,'decision':body['decision'],'validation_id':validation['id'],'validation_hash':digest(validation),
                'target_version':body['target_version'].strip(),'candidate_report_id':validation['candidate_report_id'],'candidate_versions':validation['candidate_versions'],
                'scope_hash':validation['scope_hash'],'reason':body['reason'].strip(),'actor':actor,'at':now(),'activation_state':'not_activated','training_started':False,
                'release_requirement':'按明确接收范围交独立发布操作；本命令不改变线上模型、规则或任务'}
        action(c,actor,KIND,oid,record);remember(c,key,actor,payload,record);return record
