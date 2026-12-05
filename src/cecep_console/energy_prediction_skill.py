"""Use the existing prediction skill and typed tools inside a timed event.

The private invocation is an in-process object, never an HTTP or LLM argument.
The event has already fixed its model, inputs and baseline. Public prediction
requests continue using the existing persistent model-service delegation.
"""
from dataclasses import dataclass,field
import json

from .energy_store import opened,action,encoded,digest,ident,now
from .energy_contracts import MODULES


@dataclass
class NativeInvocation:
    path:object
    job:dict
    lease:str
    session:dict
    model:dict
    prepared:dict
    root:str
    caller:object
    result:list|None=field(default=None,init=False)

    def validate(self,tools):
        from .energy_core_call_contract import require_core_route
        require_core_route(self.model)
        from .energy_runtime import task_access
        from .energy_simulation import _lease,get_session,get_state
        granted=task_access(self.job['actor'])
        if tools.access.principal!=self.job['actor'] or 'internal' not in granted.visibilities or not ({'*','energy_project',self.session['source_id']}&set(granted.scopes)):
            raise PermissionError('定时预测工具的身份或来源权限已变化')
        request=json.loads(self.job['payload_json'])
        with opened(self.path) as c:
            _lease(c,self.job,self.lease)
            session=get_session(c,request['session_id']);state=get_state(c,session['id'])
            if state['revision']!=request['revision'] or session['model_ids'].get(self.model['module'])!=self.model['id']:
                raise ValueError('预测工具未绑定当前事件的原模型版本')
            if (tools.ctx['source_id'],tools.ctx['day'],tools.ctx['cutoff'])!=(session['source_id'],session['day'],request['at']):
                raise ValueError('模型工具的来源、目标日或信息截止失配')
        return granted

    def tool(self,tools,name):
        self.validate(tools)
        if name=='inspect_prediction':
            return [tools.fact('timed-model-ready','本轮原模型执行条件',text='原模型、原生窗口、输入截止与事件租期已经固定。',kind='model_qualification',can_execute=True,module=self.model['module'])]
        if name=='prepare_prediction_inputs':
            return [tools.fact('timed-input-ready','本轮固定模型输入',len(self.prepared['snapshots']),'点',text='使用当前揭示范围内的固定输入，不读取原D日预测曲线。',kind='model_input')]
        if name=='execute_prediction':
            if self.result is None:
                self.result=self.caller(self.model,self.root,self.prepared['matrix'])
            self.validate(tools)
            return [tools.fact('timed-native-call','专业模型本轮真实调用',len(self.result),'点',text='原模型已经返回本次目标窗口的数值。',kind='model_execution',executed=True,module=self.model['module'])]
        if self.result is None:raise ValueError('本轮专业模型尚未返回，不能改读其他运行回执')
        return [tools.fact('timed-native-receipt','本轮专业模型回执',len(self.result),'点',text='回执绑定本事件的模型、信息截止和基线；未执行人工确认或申报。',kind='model_execution_receipt',executed=True,module=self.model['module'])]


def execute_timed_skill(path,job,lease,session,model,prepared,root,references,caller):
    from .energy_simulation import _lease
    from .energy_context import bundle_context
    from .energy_agent_tools import Tools
    from .energy_runtime import task_access
    from .energy_skills import spec
    from .energy_simulation_effects import BINDING
    request=json.loads(job['payload_json']);purpose=MODULES[model['module']]['stage'];at=request['at']
    key='prediction-tool-scope:'+digest([job['id'],model['id'],prepared['input_hash']])
    with opened(path,write=True) as c:
        _lease(c,job,lease)
        for rid in references.values():
            if not rid:continue
            row=c.execute('SELECT input_json FROM energy_run WHERE id=?',(rid,)).fetchone()
            from .energy_intraday_forecaster import fixed_reference
            full=c.execute('SELECT * FROM energy_run WHERE id=?',(rid,)).fetchone()
            if not row or json.loads(row['input_json']).get('session_id')!=session['id'] and not fixed_reference(session,full):
                raise ValueError('定时预测工具不能借用旧日曲线或另一轮结果')
        existing=c.execute('SELECT id FROM energy_bundle WHERE request_hash=?',(key,)).fetchone();bid=existing['id'] if existing else ident('bundle')
        if not existing:
            c.execute('INSERT INTO energy_bundle VALUES(?,?,?,?,?,?,?,?,?)',(bid,now(),job['actor'],session['source_id'],session['day'],at,'reconstruction',purpose,key))
            for module in MODULES:
                rid=references.get(module)
                c.execute('INSERT INTO energy_bundle_module VALUES(?,?,?,?,?)',(bid,module,rid,'succeeded' if rid else 'missing','本轮已生成结果' if rid else '本次模型尚未返回'))
            action(c,job['actor'],BINDING,bid,{'session_id':session['id'],'cutoff':at,'phase':request['phase'],'state':'predicting','revision':request['revision'],
                                           'actual_processed_at':now(),'successful_model_calls':len(references),'prediction_complete':False,'model_results':{}})
        ctx=bundle_context(c,bid)
    scope={k:ctx[k] for k in ('source_id','day','cutoff','mode','context_key','bundle_id')};scope.update(purpose=purpose,selected_start=prepared['snapshots'][0]['start'])
    tools=Tools(path,scope,task_access(job['actor']))
    invocation=NativeInvocation(path,job,lease,session,model,prepared,root,caller);tools._native_prediction=invocation
    skill=spec('prediction_execution');trace=[]
    for name in ('inspect_context','source_quality','search_documents','inspect_prediction','prepare_prediction_inputs','execute_prediction','read_prediction_receipt'):
        args={'question':'当前CAISO NP15公开数据量价预测的业务依据与适用范围'} if name=='search_documents' else {}
        try:
            tools.execute(name,args,skill);trace.append({'tool':name,'state':'succeeded'})
        except (ValueError,OSError) as exc:
            if name!='search_documents':raise
            trace.append({'tool':name,'state':'missing','reason':'当前业务原文检索尚无可用资料；不阻断数值预测'})
    invocation.validate(tools)
    with opened(path,write=True) as c:
        _lease(c,job,lease)
        action(c,job['actor'],'scheduled_prediction_skill_executed',job['id'],
               {'skill':'prediction_execution','skill_version':skill.version,'module':model['module'],'model_id':model['id'],
                'input_hash':prepared['input_hash'],'bundle_id':bid,'tools':trace,'workflow_tool_calls':len(trace),
                'physical_model_calls':1,'provider_calls':0,'native_points':len(invocation.result),'human_writes':False})
    return invocation.result
