"""Human-approved report lessons, bounded reuse and append-only withdrawal."""
import json
from .energy_store import action, opened, now, command_result, remember, digest
from .energy_contracts import instant

CONFIRMED='report_experience_confirmed_v1'
STATE='report_experience_state_v1'
PURPOSES={'day_ahead':'日前量价','intraday':'日内调整','both':'日前与日内'}


def business_now(c,simulation_id):
    from .energy_simulation import get_session,get_state,now as simulation_now
    from .energy_wallclock import metadata
    session=get_session(c,simulation_id);wall=metadata(session,simulation_now())
    return (wall['source_now'] if wall['is_current_cycle'] else session['policy']['end']) if wall else get_state(c,simulation_id)['business_time']


def capture(c,ctx):
    """Freeze knowledge at task creation, separately from model input cutoff."""
    scope={**ctx,'_experience_event_max':c.execute('SELECT COALESCE(max(id),0) FROM energy_action').fetchone()[0],
           '_experience_captured_at':now()}
    if ctx.get('simulation'):scope['_experience_business_cutoff']=business_now(c,ctx['simulation']['id'])
    return choices(c,scope)


def register(c,report,lid,body,actor,actor_name='已登记操作人员'):
    from .energy_experience_conditions import validate
    match_conditions=validate(body.get('match_conditions',[]))
    if body.get('purpose') not in PURPOSES:raise ValueError('请选择经验适用业务')
    model_scope=body.get('model_scope','source_version')
    if model_scope not in ('source_version','same_models'):raise ValueError('请选择同来源版本或相同模型版本的经验复用范围')
    valid_until=instant(body['valid_until']) if body.get('valid_until') else None
    if valid_until and valid_until<=report['observed_until']:raise ValueError('经验有效截止须晚于报告样本截止')
    models=sorted({r['model_id'] for r in report['body'].get('forecast_snapshot',{}).get('runs',[]) if r.get('stage')!='pre_declaration'})
    if model_scope=='same_models' and not models:raise ValueError('原报告缺模型版本，不能声明按同模型复用')
    section=next((s for s in report['body']['sections'] if s['key']==body['section_key']),None)
    if not section:raise ValueError('经验内容不属于该报告')
    from .energy_period_report import report_evidence
    evidence=report_evidence(c,report)
    if evidence.get('status')!='verified' or not report['body']['covered_hours']:raise ValueError('报告缺可核验的共同样本，不能确认可复用经验')
    text=section['name']+'：'+'；'.join(r['label']+'：'+r['text'] for r in section['rows'])
    text+='；'+'；'.join(x['title']+'：'+x['text'] for x in section.get('agent_items',[])) if section.get('agent_items') else ''
    frozen=c.execute("SELECT detail FROM energy_action WHERE kind='period_instance_archive_v1' AND object_id=? ORDER BY id DESC LIMIT 1",(report['id'],)).fetchone()
    if frozen:
        from .energy_report_instances import FIELDS,workspace
        state=workspace(c,report)
        items=[x for x in state['items'] if x['section']==body['section_key'] and x['state']=='approved']
        if body.get('instance_id'):items=[x for x in items if x['id']==body['instance_id']]
        if not items:raise ValueError('所选模块没有已审核实例，不能确认经验')
        if body.get('instance_id') and not items[0]['fields']['conclusion'].strip():raise ValueError('此实例没有可留存结论，请先完成修订和审核')
        text='；'.join(x['title']+'：'+x['fields']['conclusion'] for x in items) if body.get('instance_id') else '；'.join(x['title']+'：'+'；'.join(f['label']+'：'+f['text'] for f in x['facts'])+'；'+'；'.join(FIELDS[k]+'：'+v for k,v in x['fields'].items() if v) for x in items)
        if not text.strip('；： '):raise ValueError('此实例尚无可留存结论，请先完成实例修订和审核')
    if len(text)>4000:raise ValueError('所选模块内容过长，请先形成更具体的复盘结论')
    simulated=None
    if report.get('simulation_id'):
        simulated=max(business_now(c,report['simulation_id']),report['observed_until'])
    from .energy_store import source
    action(c,actor,CONFIRMED,lid,{'report_id':report['id'],'content_hash':report['content_hash'],'source_id':report['source_id'],
        'source_hash':source(c,report['source_id'])['content_hash'],'reuse_protocol':'source_chronology_v3',
        'applicability':{'model_scope':model_scope,'model_ids':models,'valid_after':report['observed_until'],'valid_until':valid_until,'sample_hours':report['body']['covered_hours'],'match_conditions':match_conditions},
        'mode':report['mode'],'purpose':body['purpose'],'section_key':body['section_key'],'text':text,'conditions':body['conditions'].strip(),'reason':body['reason'].strip(),'operator_name':actor_name,
        'conclusion':body['conclusion'],'instance_id':body.get('instance_id'),'known_at':now(),'report_start':report['period_start'],'report_version':report['revision'],
        'observed_until':report['observed_until'],'simulation_id':report.get('simulation_id'),'simulated_confirmed_at':simulated})


def _state(c,lid,ctx=None):
    rows=c.execute('SELECT id,at,detail FROM energy_action WHERE kind=? AND object_id=? ORDER BY id DESC',(STATE,lid))
    for row in rows:
        value=json.loads(row['detail'])
        if ctx and '_experience_event_max' in ctx:
            if row['id']>ctx['_experience_event_max']:continue
        elif ctx and ctx.get('simulation'):
            if value.get('simulation_id')!=ctx['simulation']['id'] or not value.get('simulated_at') or value['simulated_at']>instant(ctx['cutoff']):continue
        elif ctx and ctx['mode']=='strict' and row['at']>instant(ctx['cutoff']):continue
        return value
    return {'state':'active','reason':'已人工确认适用业务及条件'}


def _cases(c,sid):
    if not c.execute("SELECT 1 FROM sqlite_master WHERE name='energy_period_report_lesson'").fetchone():return []
    rows=c.execute('SELECT l.*,r.source_id,r.period_start,r.revision FROM energy_period_report_lesson l JOIN energy_period_report r ON r.id=l.report_id WHERE r.source_id=? ORDER BY l.rowid DESC',(sid,))
    cases=[]
    for row in rows:
        r=dict(row);event=c.execute('SELECT detail FROM energy_action WHERE kind=? AND object_id=?',(CONFIRMED,r['id'])).fetchone()
        content=json.loads(event['detail']) if event else None
        cases.append({**r,'approval':content,'state':_state(c,r['id']) if content else {'state':'unscoped','reason':'尚未确认适用业务，不参与后续分析'}})
    for row in c.execute("SELECT a.at,a.actor,a.detail,r.period_start,r.revision FROM energy_action a JOIN energy_period_report r ON r.id=a.object_id WHERE a.kind='period_instance_lesson_confirmed_v1' AND r.source_id=? ORDER BY a.id DESC",(sid,)):
        d=json.loads(row['detail']);event=c.execute('SELECT detail FROM energy_action WHERE kind=? AND object_id=?',(CONFIRMED,d['lesson_id'])).fetchone()
        if not event:continue
        content=json.loads(event['detail']);cases.append({**d['body'],'id':d['lesson_id'],'report_id':content['report_id'],'source_id':sid,'period_start':row['period_start'],'revision':row['revision'],'created_at':row['at'],'confirmed_at':row['at'],'actor':row['actor'],'approval':content,'state':_state(c,d['lesson_id'])})
    return cases


def choices(c,ctx):
    result=[]
    for case in _cases(c,ctx['source_id']):
        a=case['approval']
        if not a:continue
        same_mode=a['mode']==ctx['mode'];purpose=a['purpose'] in ('both',ctx['purpose']);sim=ctx.get('simulation')
        known=a['known_at']<=instant(ctx['cutoff'])
        cross_round=False
        if sim:
            same_round=a.get('simulation_id')==sim['id']
            known=same_round and bool(a.get('simulated_confirmed_at')) and a['simulated_confirmed_at']<=instant(ctx.get('_experience_business_cutoff',ctx['cutoff'])) and a['observed_until']<=instant(ctx['cutoff'])
            if not same_round and ctx['mode']=='reconstruction' and a.get('reuse_protocol') in ('source_chronology_v2','source_chronology_v3'):
                from .energy_store import source
                from .energy_simulation import get_session
                try:
                    session=get_session(c,sim['id'])
                    valid_session=session['source_id']==ctx['source_id']
                except ValueError:valid_session=False
                # A replay of the last source day is not a new data day. Its
                # later outcomes must never become earlier decision knowledge.
                cross_round=(valid_session and a.get('source_hash')==source(c,ctx['source_id'])['content_hash']
                             and a['observed_until']<=instant(ctx['cutoff'])
                             and a['known_at']<=ctx.get('_experience_captured_at',now()))
                known=known or cross_round
        historical=ctx['mode']=='reconstruction' and not sim
        state=_state(c,case['id'],ctx)
        from .energy_store import source
        same_source=not a.get('source_hash') or a['source_hash']==source(c,ctx['source_id'])['content_hash']
        constraints=a.get('applicability',{});window=not constraints.get('valid_until') or instant(ctx['cutoff'])<constraints['valid_until']
        same_models=True
        if constraints.get('model_scope')=='same_models':
            actual=[]
            for coverage in ctx.get('coverage',[]):
                row=c.execute('SELECT model_id FROM energy_run WHERE id=?',(coverage.get('run_id'),)).fetchone()
                if row:actual.append(row['model_id'])
            same_models=bool(actual) and set(actual)==set(constraints['model_ids'])
        from .energy_experience_conditions import match
        matched,condition_checks=match(constraints.get('match_conditions',[]),ctx)
        eligible=state['state']=='active' and same_mode and purpose and same_source and window and same_models and matched and (known or historical)
        reason='已撤回，后续分析排除，原引用保留' if state['state']=='withdrawn' else '研究模式不匹配' if not same_mode else '适用业务不匹配' if not purpose else '原样本结果晚于本次截止，或来源版本不匹配，未带入正文' if not known and not historical else '同源事后研究案例，非当时已知，仅供参考' if not known else '前轮已确认经验；原样本已结束，供本轮核对适用条件' if cross_round else '同源且截止前已确认，仅供参考'
        if not same_source:reason='来源资料已变化，原经验未带入本次分析'
        elif not window:reason='已超过人工确认的经验有效截止'
        elif not same_models:reason='当前模型版本不符合本条经验确认范围'
        elif not matched:reason='；'.join(x['name']+'：'+x['reason'] for x in condition_checks if not x['matched'])
        result.append({'id':case['id'],'text':a['text'] if eligible else '经验正文未带入本次分析。','conditions':a['conditions'] if eligible else '不适用于本次分析','conclusion':a['conclusion'] if eligible else 'uncertain','decision':'eligible' if eligible else 'excluded','reason':reason})
    return result


def _references(c,lid,sid,page=0):
    legacy=c.execute('SELECT scope_json FROM energy_experience WHERE id=?',(lid,)).fetchone()
    if legacy:
        if json.loads(legacy['scope_json']).get('source_id')!=sid:raise PermissionError('经验来源不匹配')
        rows=c.execute('SELECT p.created_at AS at,p.day,p.purpose,u.decision,u.reason FROM energy_experience_use u JOIN energy_plan p ON p.id=u.plan_id WHERE u.experience_id=? AND p.source_id=? ORDER BY p.rowid DESC',(lid,sid)).fetchall()
        result=[{'at':r['at'],'day':r['day'],'purpose_name':PURPOSES.get(r['purpose'],'业务分析'),'decision_name':'已作为参考输入' if r['decision']=='used' else '已排除','reason':r['reason']} for r in rows]
        return result[page*5:page*5+5],len(result)
    rows=c.execute("SELECT s.run_id,s.created_at,r.context_json,o.result_json,j.value AS fact FROM energy_agent_step s JOIN energy_agent_run r ON r.id=s.run_id LEFT JOIN energy_agent_outcome o ON o.run_id=r.id,json_each(s.payload_json,'$.result.facts') j WHERE s.kind='tool' AND json_extract(j.value,'$.report_experience_id')=? AND json_extract(r.context_json,'$.source_id')=? ORDER BY s.id DESC",(lid,sid)).fetchall()
    result=[];seen=set()
    for r in rows:
        if r['run_id'] in seen:continue
        seen.add(r['run_id']);fact=json.loads(r['fact']);scope=json.loads(r['context_json']);out=json.loads(r['result_json']) if r['result_json'] else {}
        refs={x for key in ('recommendations','risks','counterview') for item in out.get('analysis',{}).get(key,[]) for x in item.get('evidence',[])}
        label='已排除' if fact['experience_decision']=='excluded' else '已引用' if fact['id'] in refs else '已核对，未引用'
        result.append({'at':r['created_at'],'day':scope['day'],'purpose_name':PURPOSES.get(scope.get('purpose'),'业务分析'),'decision_name':label,'reason':fact['experience_reason']})
    return result[page*5:page*5+5],len(result)


def listing(path,sid,page=0):
    with opened(path) as c:
        cases=_cases(c,sid)
        from .energy_lifecycle import case_detail
        for row in c.execute("SELECT id FROM energy_experience WHERE json_extract(scope_json,'$.source_id')=?",(sid,)):
            case=case_detail(c,row['id']);case['legacy']=True;case['created_at']=case['known_at'];cases.append(case)
        cases.sort(key=lambda x:x['created_at'],reverse=True);items=[]
        for x in cases[page*5:page*5+5]:
            refs,count=_references(c,x['id'],sid)
            if x.get('legacy'):
                record=c.execute("SELECT detail FROM energy_action WHERE kind='experience_confirmed' AND object_id=? ORDER BY id DESC LIMIT 1",(x['id'],)).fetchone()
                why=json.loads(record['detail']).get('reason','') if record else ''
                items.append({'id':x['id'],'report_name':'原方案复盘 · '+x['known_at'][:10],'section_key':'experience','text':x['text'],'conditions':'以原确认内容及已登记适用条件为准','confirmation_reason':why,'conclusion':x['kind'],'purpose':x['scope'].get('purpose',''),'purpose_name':PURPOSES.get(x['scope'].get('purpose'),'原确认业务范围'),'state':x['lifecycle']['state'],'state_reason':x['lifecycle']['name'],'confirmed_at':x['known_at'],'operator_name':'原确认人员已留痕','references':refs,'reference_total':count});continue
            a=x['approval']
            items.append({'id':x['id'],'report_name':x['period_start'][:10]+' · 第'+str(x['revision'])+'版报告','section_key':x['section_key'],
                'text':a['text'] if a else '原报告已留存结论，尚未确认复用范围','conditions':x['conditions'],'confirmation_reason':a.get('reason',x['reason']) if a else x['reason'],'conclusion':x['conclusion'],
                'purpose':a['purpose'] if a else '', 'purpose_name':PURPOSES.get(a['purpose'],'未指定') if a else '未指定',
                'state':x['state']['state'],'state_reason':x['state']['reason'],'confirmed_at':a['known_at'] if a else x['created_at'],'operator_name':a.get('operator_name','已登记操作人员') if a else '原确认人员已留痕','references':refs,'reference_total':count})
        return {'items':items,'total':len(cases),'page':page,'page_size':5}


def references(path,sid,lid,page=0):
    with opened(path) as c:
        if not any(x['id']==lid for x in _cases(c,sid)) and not c.execute("SELECT 1 FROM energy_experience WHERE id=? AND json_extract(scope_json,'$.source_id')=?",(lid,sid)).fetchone():raise PermissionError('经验不属于当前来源')
        rows,total=_references(c,lid,sid,page);return {'items':rows,'total':total,'page':page}


def change(path,sid,lid,body,actor,key,actor_name='已登记操作人员'):
    if set(body)-{'action','reason','confirmed','purpose'} or body.get('confirmed') is not True or body.get('action') not in ('withdraw','reinstate','activate'):raise ValueError('请选择并明确确认经验操作')
    if not isinstance(body.get('reason'),str) or not 3<=len(body['reason'].strip())<=1200:raise ValueError('请填写至少三个字的操作理由')
    with opened(path) as c:legacy=c.execute('SELECT scope_json FROM energy_experience WHERE id=?',(lid,)).fetchone()
    if legacy:
        if json.loads(legacy['scope_json']).get('source_id')!=sid:raise PermissionError('经验来源不匹配')
        if body['action']=='activate':raise ValueError('原方案经验请通过原条件复核入口管理')
        from .energy_lifecycle import case_event
        return case_event(path,lid,{'source_id':sid,'action':body['action'],'reason':body['reason'],'confirmed':True},actor,key)
    payload={'operation':STATE,'source_id':sid,'id':lid,'body':body}
    with opened(path,write=True) as c:
        prior=command_result(c,key,actor,payload)
        if prior:return prior
        case=next((x for x in _cases(c,sid) if x['id']==lid),None)
        if not case:raise PermissionError('该经验不属于当前来源')
        if body['action']=='activate':
            if case['approval']:raise ValueError('此经验已声明适用范围')
            from .energy_period_report import detail
            register(c,detail(c,case['report_id']),lid,{**case,'purpose':body.get('purpose'),'reason':body['reason']},actor,actor_name)
        else:
            if not case['approval']:raise ValueError('请先确认经验适用范围')
            expected='active' if body['action']=='withdraw' else 'withdrawn'
            if case['state']['state']!=expected:raise ValueError('经验状态已变化，请核对后再操作')
            extra={}
            if case['approval'].get('simulation_id'):
                extra={'simulation_id':case['approval']['simulation_id'],'simulated_at':business_now(c,case['approval']['simulation_id'])}
            action(c,actor,STATE,lid,{'state':'withdrawn' if body['action']=='withdraw' else 'active','reason':body['reason'].strip(),**extra})
        result={'message':'经验状态已保存；只影响后续核对，旧分析引用保留'}
        remember(c,key,actor,payload,result);return result
