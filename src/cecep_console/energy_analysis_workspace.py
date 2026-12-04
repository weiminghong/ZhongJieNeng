"""Open advice for a fixed forecast selection, independently of model execution."""
import json

from .energy_contracts import MODULES,require_actor
from .energy_context import bundle_context
from .energy_store import action,command_result,digest,encoded,ident,now,opened,remember
from .energy_time_policy import stage_modules
from .energy_workflow import check_context

PROTOCOL='forecast_advice_workspace_v1'
FIELDS={'source_id','day','cutoff','mode','context_key','bundle_id','module','retry'}


def open_workspace(path,body,actor,key,*,allow_create=True):
    actor=require_actor(actor)
    if not isinstance(body,dict) or set(body)-FIELDS or not isinstance(body.get('module'),str) or body['module'] not in MODULES:
        raise ValueError('请选择明确的核心预测任务与当前结果；分析用途由任务确定')
    if body.get('bundle_id') is not None and (not isinstance(body['bundle_id'],str) or not body['bundle_id'].strip()):
        raise ValueError('请选择有效的固定结果范围')
    if 'retry' in body and type(body['retry']) is not bool:
        raise ValueError('重试选项格式不正确')
    request={'operation':PROTOCOL,'body':body}
    purpose=MODULES[body['module']]['stage']
    phase='日前量价分析' if purpose=='day_ahead' else '日内量价分析'
    with opened(path,write=True) as c:
        prior=command_result(c,key,actor,request)
        if prior:return prior
        ctx=check_context(c,body)
        refs={x['key']:x['run_id'] if x['key'] in stage_modules(purpose) and x['count'] else None for x in ctx['coverage']}
        scope={k:ctx[k] for k in ('source_id','day','cutoff','mode')}
        signature=digest({**scope,'purpose':purpose,'runs':refs})
        result={'scope':{**scope,'purpose':purpose,'module':body['module']},'phase_name':phase,
                'requested_context_key':body['context_key'],'selection_signature':signature,
                'prediction_executed':False,'human_confirmation_performed':False}
        if not any(refs.values()):
            result.update(state='missing_predictions',message='当前范围没有合格的保存预测，先核对模型结果与输入条件；没有发起空方案或替代模型推理。')
            if allow_create:remember(c,key,actor,request,result)
            return result
        # A plan's own immutable references determine reuse, including its newest
        # human version. A new intraday run does not invalidate a DA selection.
        for row in c.execute('SELECT p.id,p.runs_json,p.bundle_id,a.plan_id AS archived FROM energy_plan p LEFT JOIN energy_archive a ON a.plan_id=p.id WHERE p.source_id=? AND p.day=? AND p.cutoff_at=? AND p.mode=? AND p.purpose=? ORDER BY p.rowid DESC',
                             (ctx['source_id'],ctx['day'],ctx['cutoff'],ctx['mode'],purpose)):
            saved=json.loads(row['runs_json'])
            if {m:saved.get(m) for m in MODULES}==refs:
                result.update(state='ready',plan_id=row['id'],bundle_id=row['bundle_id'],archived=bool(row['archived']),message='已打开这组预测对应的保存分析；原版本与人工记录保留。')
                if allow_create:remember(c,key,actor,request,result)
                return result
        jobs=c.execute("SELECT * FROM energy_job WHERE actor=? AND json_extract(payload_json,'$.workspace.protocol')=? AND json_extract(payload_json,'$.workspace.selection_signature')=? ORDER BY rowid DESC",
                       (actor,PROTOCOL,signature)).fetchall()
        latest=jobs[0] if jobs else None
        if latest and (latest['state']!='failed' or not body.get('retry')):
            payload=json.loads(latest['payload_json']);saved=json.loads(latest['result_json']) if latest['result_json'] else {}
            result.update(saved)
            result.update(state=latest['state'],job_id=latest['id'],bundle_id=payload['body']['bundle_id'],
                          message=latest['error'] or saved.get('message') or '本轮分析任务已存在，沿用固定结果，不重复生成。')
            if allow_create:remember(c,key,actor,request,result)
            return result
        if not allow_create:
            result.update(state='permission_required',message='当前身份可以查看已有分析；本轮尚无分析，需有编辑权限的用户发起。')
            return result
        snapshot_hash=digest({'operation':PROTOCOL,'actor':actor,'selection':signature})
        snapshot=c.execute('SELECT id FROM energy_bundle WHERE request_hash=?',(snapshot_hash,)).fetchone()
        bid=snapshot['id'] if snapshot else ident('bundle')
        if not snapshot:
            c.execute('INSERT INTO energy_bundle VALUES(?,?,?,?,?,?,?,?,?)',(bid,now(),actor,ctx['source_id'],ctx['day'],ctx['cutoff'],ctx['mode'],purpose,snapshot_hash))
            for module,rid in refs.items():
                state='succeeded' if rid else 'blocked' if ctx['mode']=='strict' else 'missing'
                c.execute('INSERT INTO energy_bundle_module VALUES(?,?,?,?,?)',(bid,module,rid,state,'固定本阶段原保存结果' if rid else '此阶段没有合格结果'))
        fixed=bundle_context(c,bid)
        why=('按已保存的日前功率和日前电价形成量价分析。' if purpose=='day_ahead' else '按固定日前基线与已保存日内修订形成量价分析。')
        why+='当前为历史研究，不作为已执行申报。' if ctx['mode']=='reconstruction' else '仅采用通过严格信息截止核验的结果，后续操作另行确认。'
        job_body={k:fixed[k] for k in ('source_id','day','cutoff','mode','context_key','bundle_id')}
        job_body.update(purpose=purpose,reason=why)
        payload={'kind':'report','body':job_body,'workspace':{'protocol':PROTOCOL,'selection_signature':signature,'module':body['module'],'trigger':'forecast_selection_opened'}}
        jid=ident('job');stamp=now()
        c.execute("INSERT INTO energy_job VALUES(?,?,?,?,?,?,'pending',NULL,NULL,0,NULL)",
                  (jid,stamp,stamp,actor,'forecast-advice:'+digest([actor,signature,len(jobs)]),encoded(payload)))
        c.execute('INSERT INTO energy_job_event(job_id,at,state,message) VALUES(?,?,?,?)',(jid,stamp,'pending','已自动固定本阶段量价结果，等待工具核对与建议整理'))
        action(c,actor,'forecast_advice_opened',jid,{'purpose':purpose,'module':body['module'],'bundle_id':bid,'runs':refs,'prediction_executed':False})
        result.update(state='pending',job_id=jid,bundle_id=bid,message='量价结果已固定，正在核对风险和依据并整理建议；可以离开后返回。')
        remember(c,key,actor,request,result)
        return result
