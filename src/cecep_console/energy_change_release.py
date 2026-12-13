"""Publisher approval for a verified candidate, with immutable artifact checks."""
import json
from .energy_store import opened,action,command_result,remember,digest,now
from .energy_candidate_acceptance import current as acceptance
KIND='candidate_release_decision_v1'

def current(c,oid):
    r=c.execute('SELECT detail FROM energy_action WHERE kind=? AND object_id=? ORDER BY id DESC LIMIT 1',(KIND,oid)).fetchone()
    return json.loads(r['detail']) if r else None

def save(path,oid,body,actor,key):
    if set(body)!={'expected_revision','action','reason','confirmed'} or body.get('action') not in ('approve_trial','observe','withdraw') or body['confirmed'] is not True:raise ValueError('请明确试运行批准、观察或撤回')
    if not isinstance(body['reason'],str) or len(body['reason'].strip())<3:raise ValueError('请记录发布处理依据')
    payload={'operation':KIND,'improvement_id':oid,'body':body}
    with opened(path,write=True) as c:
        old=command_result(c,key,actor,payload)
        if old:return old
        accepted=acceptance(c,oid);prior=current(c,oid)
        if body['expected_revision']!=(prior or {}).get('revision',0):raise ValueError('发布处理版本已变化')
        withdrawing=body['action']=='withdraw'
        if withdrawing and (not prior or prior['state']!='trial_approved'):raise ValueError('尚无可撤回的试运行批准')
        if not withdrawing and prior and prior['state']=='trial_approved':raise ValueError('已有试运行批准，请先撤回再变更')
        if not withdrawing and (not accepted or accepted['decision']!='accept' or not accepted.get('candidate_versions')):raise ValueError('须先按实际验证范围接收候选，观察中的候选不能批准试运行')
        for model in [] if withdrawing else accepted['candidate_versions']:
            if model.get('artifact_kind')=='period_report':
                from .energy_period_report import detail,report_evidence
                r=detail(c,model['id'])
                if r['content_hash']!=model['manifest_hash'] or report_evidence(c,r)['status']!='verified':raise ValueError('候选业务依据与验证时版本不同')
            else:
                r=c.execute('SELECT manifest FROM energy_model WHERE id=?',(model['id'],)).fetchone()
                if not r or digest(json.loads(r['manifest']))!=model['manifest_hash']:raise ValueError('候选模型构件与验证时版本不同')
        result={'revision':(prior or {}).get('revision',0)+1,'state':{'approve_trial':'trial_approved','observe':'observing','withdraw':'withdrawn'}[body['action']],
                'acceptance_hash':prior['acceptance_hash'] if withdrawing else digest(accepted),
                'artifacts':prior['artifacts'] if withdrawing else accepted['candidate_versions'],
                'scope_hash':prior['scope_hash'] if withdrawing else accepted['scope_hash'],'at':now(),'actor':actor,'reason':body['reason'],
                'training_started':False,'service_started':False,'model_activation':'requires_matching_native_qualification','rollback_artifacts':(prior or {}).get('artifacts',[])}
        action(c,actor,KIND,oid,result);remember(c,key,actor,payload,result);return result

