"""Typed, scoped, read-only tools. No raw SQL, shell, downloads or approval writes."""
from __future__ import annotations

from datetime import datetime
import json
from pydantic import BaseModel,ConfigDict,Field,ValidationError
from typing import Literal
from .energy_store import opened,source,digest,encoded
from . import energy_views as views
from .energy_workflow import check_context,plan_detail,evidence_for,experience_choices
from .energy_knowledge import retrieve
from .energy_contracts import MODULES


class Arguments(BaseModel):model_config=ConfigDict(extra='forbid')
class Empty(Arguments):pass
class ForecastArgs(Arguments):
    module:Literal['pv_day','pv_update','price_day','price_update']
    hours:list[int]=Field(default_factory=list,max_length=8)
class SeriesArgs(Arguments):
    field:str=Field(min_length=1,max_length=100)
    hours:list[int]=Field(min_length=1,max_length=8)
class InputArgs(Arguments):
    module:Literal['pv_day','pv_update','price_day','price_update']
    hour:int=Field(ge=0,le=23)
    index:int|None=Field(default=None,ge=0,le=500)
class CompareArgs(Arguments):kind:Literal['power','price']
class IntervalArgs(Arguments):
    module:Literal['pv_day','pv_update','price_day','price_update']
    hour:int|None=Field(default=None,ge=0,le=23,strict=True)
    family:Literal['registered_supervised','original_timesfm3']='registered_supervised'
class SearchArgs(Arguments):question:str=Field(min_length=2,max_length=240)


CATALOG={
 'inspect_prediction':('核验当前模型执行条件',Empty,'仅核验当前业务已经固定的专业模型、输入、基线和窗口，不改选版本。'),
 'prepare_prediction_inputs':('准备本轮固定输入',Empty,'按已核验原资料准备当前模型输入，原始缺值不补零，不训练。'),
 'execute_prediction':('调用专业模型执行工具',Empty,'将当前明确授权的固定预测委托交给专业模型服务；返回实际执行回执，提交不等于完成。'),
 'read_prediction_receipt':('读取本轮专业模型回执',Empty,'只读本轮模型工具真正返回的回执，不改读其他模型的历史结果。'),
 'inspect_context':('确认当前范围',Empty,'读取锁定的来源、UTC业务日、观察截止及研究模式，先执行此工具。'),
 'source_quality':('检查资料质量',Empty,'核对当前真实原件的缺值、负值及来源范围，不修改原值。'),
 'model_readiness':('检查模型可调用性',Empty,'分开历史保存结果与可加载权重；无权重不宣称重新推理。'),
 'read_forecasts':('读取固定预测结果',ForecastArgs,'读取本轮已真实计算的预测或明确标识的历史保存值；hours为UTC小时，最多八项，空列表取所选及重点小时。'),
 'read_series':('核对时段数据',SeriesArgs,'读取限定字段与小时；只能使用观察范围内的实际，严格模式不绕过时点。'),
 'model_inputs':('追溯模型输入',InputArgs,'按保存运行绑定原模型输入。index为空时给分组样本，指定index时核对原窗口。'),
 'quantity_price_facts':('计算量价重点',Empty,'确定性计算峰谷同点关系、修订幅度及价差方向，不猜天气因果。'),
 'compare_updates':('比较基线与修订',CompareArgs,'只在共同小时比较基线、修订及同目标实际；不混日前价与实时价的误差。'),
 'assess_risk':('计算数值风险依据',Empty,'按固定预测核对同模型历史误差、负价时段和样本范围；历史误差不是预测置信保证。保存方案只读原风险快照，不替换归档依据。'),
 'model_intervals':('核对原模型分位区间',IntervalArgs,'读取同模块同小时已保存的原模型区间。当前模型缺区间不能套用其他模型；original_timesfm3仅为明确标记的独立原资产研究对照，不作为当前方案区间。'),
 'search_documents':('检索业务原文',SearchArgs,'在当前来源绑定且有权的原文中做全文与语义检索，不访问外网。不检索或引用项目书、申报书及开发演示材料。'),
 'check_rules':('核对规则依据',Empty,'检查当前市场已绑定的官方执行依据及金额缺项；不默认费用或比例。'),
 'read_plan':('读取固定方案',Empty,'只读取用户选中的方案及人工差量，未选择则明确缺项，不自动选另一个对象。'),
 'read_review':('读取实绩复盘',Empty,'读取所选固定方案的真实已存复盘，不代替用户归档或确认。'),
 'read_experiences':('核对参考案例',Empty,'按来源、用途、模式及确认时间引用或排除案例；仍需观察不等于策略有效。'),
}


def definitions(skill):
    return [{'type':'function','function':{'name':k,'description':CATALOG[k][2],'parameters':CATALOG[k][1].model_json_schema()}} for k in skill.tools]


def analysis_start(ctx,purpose):
    if ctx.get('simulation') and purpose=='intraday':
        future=[p for p in ctx['points'] if p['start']>ctx['cutoff'] and (p['predictions'].get('pv_update') or p['predictions'].get('price_update'))]
        if future:return future[0]['start']
    return max(ctx['points'],key=lambda p:(p['predictions'].get('pv_day') or {}).get('value',0))['start']


class Tools:
    def __init__(self,path,scope,access):
        from .knowledge_core import require_role
        require_role(access,'reader')
        if 'internal' not in access.visibilities or 'research' not in access.environments or not ({'*','energy_project',scope.get('source_id')} & set(access.scopes)):
            raise PermissionError('当前身份无权在此来源范围调用内部研究工具')
        self.path=path;self.scope=scope;self.access=access;self.facts={};self.plan=None;self.review=None;self.interval_assets={};self.business=None;self.business_calculation=None
        if scope.get('review_id') and not scope.get('plan_id'):raise ValueError('复盘核查必须同时选择原归档方案')
        with opened(path) as c:
            if '_forecast_runs' in scope and scope.get('bundle_id'):
                from .energy_context import bundle_context
                self.ctx=bundle_context(c,scope['bundle_id'])
                if any(self.ctx[k]!=scope[k] for k in ('source_id','day','cutoff','mode')):raise ValueError('固定预测包与任务来源、日期或截止不同')
            else:
                self.ctx=views.context(c,scope['source_id'],scope['day'],scope['cutoff'],scope['mode']) if '_forecast_runs' in scope else check_context(c,{k:v for k,v in scope.items() if k!='prediction_request'})
            self.ctx['context_key']=scope['context_key'];self.src=source(c,scope['source_id'])
            if scope.get('plan_id'):
                p=plan_detail(c,scope['plan_id'])
                if any(p[k]!=scope[v] for k,v in [('source_id','source_id'),('day','day'),('mode','mode')]) or p['cutoff_at']!=self.ctx['cutoff']:
                    raise ValueError('所选方案与当前来源、日期或观察截止不一致')
                self.plan=p
                from .energy_plan_business import current as business_current
                business_state=business_current(c,p['id']);self.business=business_state['draft']
                self.business_calculation=scope.get('_business_calculation') if '_business_calculation' in scope else business_state['expected_calculation'] if not p['archive'] else business_state['calculation']
                if self.business_calculation and (not self.business or self.business_calculation['business_hash']!=self.business['content_hash']):
                    raise ValueError('固定核算回执与所选业务草案不同，未换用另一版计算')
                self.review=next((r for r in p['reviews'] if r['id']==scope.get('review_id')),None) if scope.get('review_id') else p['reviews'][0] if p['reviews'] else None
                if scope.get('review_id') and not self.review:raise ValueError('所选复盘不属于当前归档方案，未改用最新记录')
            frozen=self.plan['runs'] if self.plan else scope.get('_forecast_runs')
            if frozen is not None:
                for module,rid in frozen.items():
                    if rid:
                        r=c.execute('SELECT * FROM energy_run WHERE id=?',(rid,)).fetchone()
                        if not r or (r['source_id'],r['day'],r['mode'],r['module'])!=(scope['source_id'],scope['day'],scope['mode'],module):raise ValueError('固定预测引用与任务范围不一致')
                        if module in ('pv_update','price_update') and r['baseline_id']!=frozen.get('pv_day' if module=='pv_update' else 'price_day'):raise ValueError('固定修订与原基线版本不匹配')
                        if scope['mode']=='strict':
                            from .energy_prediction_qualification import qualified_run
                            if not qualified_run(c,r,scope['cutoff']):raise ValueError('固定模型记录的实际输入或产生时点未通过当前决策截止，不能绕过核验进入智能体')
                for point in self.ctx['points']:
                    point['predictions']={k:None for k in MODULES}
                    for module,rid in frozen.items():
                        if not rid:continue
                        row=c.execute('SELECT * FROM energy_prediction WHERE run_id=? AND start_at=?',(rid,point['start'])).fetchone()
                        if row:point['predictions'][module]={'value':row['predicted'],'raw':row['raw_prediction'],'baseline':row['baseline_value'],'correction':row['correction']}
                for coverage in self.ctx['coverage']:
                    coverage['run_id']=frozen.get(coverage['key'])
                    coverage['count']=sum(p['predictions'][coverage['key']] is not None for p in self.ctx['points'])
            self.ctx['purpose']=p['purpose'] if self.plan else scope['purpose']
        self.selected=scope.get('selected_start') or (analysis_start(self.ctx,self.ctx['purpose']) if self.ctx.get('simulation') and not self.plan else self.ctx['points'][12]['start'])
        from .energy_time_policy import restrict_stage
        restrict_stage(self.ctx,self.ctx['purpose'])
        if self.selected not in {p['start'] for p in self.ctx['points']}:raise ValueError('选中小时不属于当前业务日')

    def inspect_prediction(self):
        from .energy_business_agent import prediction_tool
        return prediction_tool(self,'inspect_prediction')

    def prepare_prediction_inputs(self):
        from .energy_business_agent import prediction_tool
        return prediction_tool(self,'prepare_prediction_inputs')

    def execute_prediction(self):
        from .energy_business_agent import prediction_tool
        return prediction_tool(self,'execute_prediction')

    def read_prediction_receipt(self):
        from .energy_business_agent import prediction_tool
        return prediction_tool(self,'read_prediction_receipt')

    def fact(self,key,name,value=None,unit='',text='',start=None,kind='tool_fact',**extra):
        identity=[self.ctx['context_key'],self.scope.get('plan_id'),key]
        if self.review:identity.append(self.review['id'])
        oid='agent-fact-'+digest(identity)[:20]
        f={'id':oid,'kind':kind,'name':name,'value':value,'unit':unit,'text':text,'start':start,**extra};self.facts[oid]=f;return f

    def original_facts(self,items):
        result=[]
        from .energy_business_materials import business_facts
        for f in business_facts(items):
            # Keep the exact origin IDs where a stored document or case is referenced.
            self.facts[f['id']]=f;result.append(f)
        return result

    def assess_risk(self):
        if self.ctx.get('simulation'):
            from .energy_simulation_risk import report,facts,PROTOCOL
            if self.plan:
                points=self.plan['points']
                risk=self.plan['analysis'].get('adopted_risk')
            else:
                points=[x for x in self.ctx['points'] if x['start']>self.ctx['cutoff'] or
                        (self.ctx['purpose']=='day_ahead' and x['start']==self.ctx['cutoff'])]
                risk=report(self.ctx,self.ctx['purpose'])
            starts={x['start'] for x in points}
            if risk:
                from .energy_plan_risk import facts as plan_facts
                if risk.get('protocol')=='adopted_plan_risk_v1':
                    evidence=plan_facts(risk)
                elif risk.get('protocol')==PROTOCOL and risk.get('scope'):
                    evidence=facts(risk)
                else:
                    raise ValueError('本版风险缺少对应的范围或版本，无法引用')
                return self.original_facts([f for f in evidence if f.get('condition_current') is not False
                                            and (not f.get('start') or f['start'] in starts)])
            return [self.fact('sim-risk-missing','本版风险快照缺项',text='未用其他版本替换原风险快照。',kind='gap')]
        from .energy_risk import context_report,evidence_facts
        adopted=[]
        if self.plan:
            from .energy_plan_risk import facts as adopted_facts
            adopted=adopted_facts(self.plan['analysis'].get('adopted_risk') or {'warnings':[]})
            report=self.plan['analysis'].get('risk_snapshot')
            if not report:
                return self.original_facts(adopted)+[self.fact('missing-risk','原风险快照缺项',text='此旧方案未保存数值风险快照，不用新历史结果改写原依据。',kind='gap')]
        else:
            with opened(self.path) as c:
                report=context_report(c,self.ctx['source_id'],self.ctx['day'],self.ctx['cutoff'],self.ctx['mode'],run_ids=self.scope.get('_forecast_runs'))
        facts=self.original_facts(adopted+evidence_facts(report))
        if not facts:
            return [self.fact('missing-risk-history','可配对历史样本不足',text='当前固定任务没有截止内的同模型历史误差样本，不推断零风险或置信区间。',kind='gap')]
        # Full run references stay in persisted evidence; the model receives a
        # bounded numeric summary rather than hundreds of internal references.
        return [{k:v for k,v in f.items() if k!='run_refs'} for f in facts]

    def model_intervals(self,module,hour=None,family='registered_supervised'):
        from .energy_time_policy import stage_modules
        if module not in stage_modules(self.ctx['purpose'],self.ctx):raise PermissionError('当前业务阶段不能借用日内任务的区间')
        if self.plan and family=='original_timesfm3':
            return [self.fact('interval-unbound:'+module,'该方案未绑定共享模型区间',text='不能把另一模型或新查到的原资产区间贴到当前固定方案；独立预测研究可另作对照。',kind='gap')]
        from . import energy_model_services as services
        point=self.choose_hours([hour])[0] if hour is not None else next(p for p in self.ctx['points'] if p['start']==self.selected)
        request={k:self.ctx[k] for k in ('source_id','day','cutoff','mode','context_key')}
        if self.scope.get('bundle_id'):request['bundle_id']=self.scope['bundle_id']
        request.update(module=module,family=family,selected_start=point['start'])
        if family=='original_timesfm3':
            if family not in self.interval_assets:
                registered=services.catalog(self.path,self.ctx['source_id'],access=self.access)['shared_family']
                if not registered.get('asset_version'):return [self.fact('interval-asset-missing:'+module,'原共享模型区间资产未核验',text=registered['reason'],kind='gap')]
                self.interval_assets[family]=registered['asset_version']
            request['asset_version']=self.interval_assets[family]
        elif self.scope.get('_forecast_runs',{}).get(module):request['run_id']=self.scope['_forecast_runs'][module]
        report=services.read_results(self.path,request,self.access)
        saved=next((p for p in report.get('points',[]) if p['start']==point['start']),None)
        interval=(saved or {}).get('display_interval') or {}
        if not interval.get('available'):
            return [self.fact('interval-missing:'+module,'当前所选模型没有可用原分位区间',text=report.get('reason') or interval.get('reason') or '没有标明目标及分位水平的保存区间，不以历史误差或其他模型补齐。',kind='gap')]
        label=('原共享模型独立对照 · ' if family=='original_timesfm3' else '当前模型 · ')+interval['target']
        return [self.fact('interval:'+family+':'+str(request.get('asset_version','fixed-run'))+':'+module+':'+point['start']+':'+key,label+' · '+name,interval[key],MODULES[module]['unit'],
            text='读取原保存分位，未执行新推理，不保证未来覆盖；'+('独立模型对照，不是当前监督变体或方案的区间。' if family=='original_timesfm3' else '仅限此固定运行。'),start=point['start'],kind='model_interval',asset_version=request.get('asset_version')) for key,name in [('q10','10%分位'),('q50','50%分位'),('q90','90%分位')]]

    def choose_hours(self,hours):
        if any(type(h) is not int or not 0<=h<=23 for h in hours):raise ValueError('小时必须为UTC零至二十三时')
        return [p for p in self.ctx['points'] if int(p['hour'][:2]) in set(hours)]

    def execute(self,name,arguments,skill):
        if name not in skill.tools or name not in CATALOG:raise PermissionError('此业务任务未授权该工具')
        try:a=CATALOG[name][1].model_validate(arguments).model_dump()
        except ValidationError:raise ValueError('工具参数不符合该业务动作要求，未执行') from None
        fn=getattr(self,name);result=fn(**a)
        output={'facts':result,'scope':{'day':self.ctx['day'],'mode':self.ctx['mode'],'cutoff':self.ctx['cutoff']},'human_writes_performed':False}
        if name=='inspect_context':output['available_fields']=[{'field':f['key'],'name':f['name'],'unit':f['unit']} for f in self.src['metadata']['fields'] if f['role'] not in ('timestamp','identity','location')]
        return output

    def inspect_context(self):
        rolling=[]
        if self.ctx.get('simulation') and self.ctx.get('bundle_id'):
            from .energy_rolling_business import recorded,description
            if self.plan:
                frozen=(self.plan.get('analysis',{}).get('rolling_reference') or {}).get('receipt')
                snapshots=[frozen] if frozen else []
            else:
                with opened(self.path) as c:
                    snapshots=[x for x in recorded(c,self.ctx['bundle_id'])['items'] if x['source_adopted']]
            for change in snapshots:
                rolling.append(self.fact('rolling:'+change['hash'],'原采用方案与本次修订对照',
                                         text=description(change),kind='relationship',rolling_hash=change['hash']))
        return rolling+[self.fact('scope','当前研究范围',text=self.src['metadata']['name']+'；UTC小时与美元；'+('后验研究，原发布时点未知' if self.ctx['mode']=='reconstruction' else '严格时点核验，不使用未证实可得的数据'),kind='scope'),self.fact('hours','原始小时数',len(self.ctx['points']),'小时',kind='coverage'),self.fact('money','正式金额依据缺项',text='主体权益、适用核算规则与费用未齐，仅限制金额，不阻断已有量价研究。',kind='gap')]

    def source_quality(self):
        if self.ctx.get('simulation'):
            from .energy_simulation_views import raw_detail
            with opened(self.path) as c:
                data=raw_detail(c,self.ctx['simulation']['id'],self.ctx['points'][0]['start'],self.ctx['cutoff'])
            selected=sorted(data['quality'],key=lambda q:q['missing']+q['invalid'],reverse=True)[:6]
            return [self.fact('sim-quality:'+str(i),q['name']+' · 已揭示缺值',q['missing'],'小时',
                      text='仅本轮信息截止已揭示资料；未揭示不等于真实缺测。',kind='quality') for i,q in enumerate(selected)]
        fields=[f for f in self.src['metadata']['fields'] if isinstance(f.get('quality'),dict)]
        problematic=sorted(fields,key=lambda f:f['quality'].get('missing',0)+f['quality'].get('invalid',0),reverse=True)[:6]
        return ([self.fact('quality:'+f['key'],f['name']+' · 全来源缺失',f['quality'].get('missing',0),'个小时',text='统计全来源，不是所选日；有效数字不等于生产测量边界已核验。',kind='quality') for f in problematic] if problematic else [self.fact('quality-missing','原件质量统计缺项',text='尚无可引用的完整质量统计，不推断所有字段有效。',kind='gap')])+[self.fact('weather','气象范围',text='旧金山单点历史再分析代理，不是NP15全区场站实测或提前发布预报。',kind='scope')]

    def model_readiness(self):
        with opened(self.path) as c:ms=views.models(c,self.ctx['source_id'])
        return [self.fact('model:'+m['module'],MODULES[m['module']]['name']+' · 可加载冻结权重',int(m['status']=='callable_verified'),'个',text='历史保存结果与新推理分开。未提供权重不得执行新推理；输入时点仍需独立核验。',kind='model') for m in ms]

    def read_forecasts(self,module,hours):
        from .energy_time_policy import stage_modules
        if module not in stage_modules(self.ctx['purpose'],self.ctx):raise PermissionError('日前任务不能读取日内修订；请进入对应日内范围核查')
        rows=self.choose_hours(hours) if hours else []
        if not rows:
            valid=[p for p in self.ctx['points'] if p['predictions'][module] and (not self.ctx.get('simulation') or self.plan or self.ctx['purpose']!='intraday' or p['start']>self.ctx['cutoff'])]
            if not valid:return [self.fact('forecast-gap:'+module,MODULES[module]['name']+' · 当前缺项',text='没有符合当前模式的保存结果；严格模式缺时点证明，不用源预报或真实值冒充模型输出。',kind='gap')]
            selected=next((p for p in valid if p['start']==self.selected),valid[0]);rows=list({p['start']:p for p in [selected,max(valid,key=lambda p:p['predictions'][module]['value']),min(valid,key=lambda p:p['predictions'][module]['value'])]}.values())
        result=[]
        with opened(self.path) as c:
            rid=next((x['run_id'] for x in self.ctx['coverage'] if x['key']==module),None)
            execution=c.execute('SELECT r.origin,r.input_json,m.manifest FROM energy_run r JOIN energy_model m ON m.id=r.model_id WHERE r.id=?',(rid,)).fetchone() if rid else None
        fresh=bool(execution and execution['origin']=='inference')
        description='本轮已真实调用固定模型生成，输入截止及模型版本可追溯。' if fresh else '原保存结果用于当前研究，不代表本次重新推理或当时可得。'
        retained_targets=None
        if fresh and (json.loads(execution['manifest']).get('original_multivariate_protocol') or json.loads(execution['manifest']).get('joint_protocol')):
            inputs=json.loads(execution['input_json']);retained_targets={x['start'] for x in inputs.get('snapshots',[]) if x.get('start')}
        level_difference=bool(execution and json.loads(execution['manifest']).get('output',{}).get('kind')=='native_absolute_level_difference')
        for p in rows:
            pred=p['predictions'][module]
            if not pred:continue
            point_description='本轮保留的较早预测，不是此次新增预测；原截止和输入仍沿原记录核对。' if retained_targets is not None and p['start'] not in retained_targets else description
            pre=module=='price_update' and any(x['key']==module and x.get('stage')=='pre_declaration' for x in self.ctx['coverage'])
            result.append(self.fact(module+':'+p['start'],p['hour']+' UTC · '+('申报前价差加回参考' if pre else '日内采用功率（绝对值）' if module=='pv_update' else MODULES[module]['name']),pred['value'],MODULES[module]['unit'],text=point_description,start=p['start'],kind='prediction',module=module))
            if module.endswith('update') and pred.get('baseline') is not None:
                result.append(self.fact(module+':baseline:'+p['start'],p['hour']+' UTC · 绑定的日前'+('功率' if module=='pv_update' else '价格')+'基线',pred['baseline'],MODULES[module]['unit'],text='该修订实际绑定的同小时基线；不以源预报或当前实际值替代。',start=p['start'],kind='prediction',module=module))
            if pred['correction'] is not None:result.append(self.fact(module+':correction:'+p['start'],p['hour']+' UTC · '+('新预测减本轮日前基线' if module=='pv_update' and level_difference else '原始功率残差' if module=='pv_update' else '价差模型输出'),pred['correction'],MODULES[module]['unit'],start=p['start'],kind='prediction',module=module))
        if execution and json.loads(execution['manifest']).get('joint_protocol'):
            data=json.loads(execution['input_json']);role=data.get('joint_role');native=data.get('native_input',{})
            relation={'pv_day':('coupled_day_ahead_price','日前价格新预测已作为出力预测的协同输入'),
                      'price_day':('coupled_solar_supply_mw','日前出力新预测已作为电价预测的协同输入'),
                      'price_update':('coupled_power_revision_mw','本轮出力修订已作为价差预测的协同输入')}.get(role)
            if relation and relation[0] in native.get('future_names',[]) and data.get('dependencies'):
                result.append(self.fact('coupling:'+module,'本轮模型间实际传递',text=relation[1]+'；依赖绑定同源、同截止的新推理，未改变原市场源字段。',kind='relationship'))
        return result or [self.fact('forecast-empty:'+module,'对应小时没有保存预测',text='不补造预测点。',kind='gap')]

    def read_series(self,field,hours):
        f=next((f for f in self.src['metadata']['fields'] if f['key']==field),None)
        if not f:raise ValueError('此字段不属于当前来源')
        if field in ('timestamp_utc','hub','node'):raise ValueError('此工具只读数值字段；时间与范围请用范围核对工具')
        result=[]
        for p in self.choose_hours(hours):
            value=p['values'].get(field)
            visible=(p.get('field_availability',{}).get(field,{}).get('available') is True) if self.ctx.get('simulation') else p['actual_visible']
            if not visible:value=None
            result.append(self.fact('series:'+field+':'+p['start'],p['hour']+' UTC · '+f['name'],value if isinstance(value,(int,float)) else None,f['unit'],text='观察范围内原值。' if p['actual_visible'] else '超出当前观察范围，不向智能体提供该值；完整原件可由用户单独核对。',start=p['start'],kind='observation' if p['actual_visible'] else 'gap'))
        return result

    def model_inputs(self,module,hour,index):
        from .energy_time_policy import stage_modules
        if module not in stage_modules(self.ctx['purpose'],self.ctx):raise PermissionError('此阶段不能读取日内模型输入')
        if self.ctx['mode']=='strict':
            return [self.fact('input-time-unverified:'+module,'输入时点证据未具备',text='原矩阵是事后重建；未通过逐值可得性核验，不向事前任务提供其数值。',kind='gap')]
        p=next(p for p in self.ctx['points'] if int(p['hour'][:2])==hour)
        if not p['actual_visible'] and not self.ctx.get('simulation'):return [self.fact('input-block:'+module+str(hour),'输入可得性未通过',text='目标小时超出当前观察范围；不通过原矩阵调阅绕过截止。',kind='gap')]
        rid=self.plan['runs'].get(module) if self.plan else next((x['run_id'] for x in self.ctx['coverage'] if x['key']==module),None)
        with opened(self.path) as c:
            if self.ctx.get('simulation'):
                from .energy_simulation_views import input_detail
                d=input_detail(c,self.ctx['simulation']['id'],module,p['start'],rid,index)
            else:d=views.inputs(c,self.ctx['source_id'],module,p['start'],index,rid)
        items=[d['window']['item']] if d['window'] else d['items'][:6]
        return [self.fact('input:'+module+':'+str(x['index'])+':'+p['start'],p['hour']+' UTC · '+x['name'],x['value'],x['unit'],text=(x.get('formula') or '')+'；'+d['status']+'，不声称单点贡献或原历史冻结快照。',start=p['start'],kind='model_input') for x in items]

    def quantity_price_facts(self):
        points=[]
        for p in self.ctx['points']:
            ps=p['predictions'];v=lambda k,col='value':(ps[k] or {}).get(col)
            points.append({'start':p['start'],'baseline_pv':v('pv_day'),'baseline_price':v('price_day'),'updated_pv':v('pv_update'),'updated_price':v('price_update'),'pv':v('pv_update') if v('pv_update') is not None else v('pv_day'),'price':v('price_update') if v('price_update') is not None else v('price_day'),'spread':v('price_update','correction')})
        facts=evidence_for(self.ctx,points,[])
        return self.original_facts([f for f in facts if f['kind'] in ('relationship','background')]) or [self.fact('relationships-empty','量价关系缺项',text='缺合格模型结果，不根据原始实际反填预测。',kind='gap')]

    def compare_updates(self,kind):
        base,updated=('pv_day','pv_update') if kind=='power' else ('price_day','price_update');unit='MW' if kind=='power' else '美元/MWh'
        common=[p for p in self.ctx['points'] if p['predictions'][base] and p['predictions'][updated]]
        result=[self.fact('compare-count:'+kind,'基线与修订共同覆盖',len(common),'小时',text='只按相同目标时段配对，不跨运行补齐。',kind='coverage')]
        paired=[p for p in common if p['actual_visible'] and (p['pv_comparison'] is not None if kind=='power' else p.get('observation_values',{}).get('rt_lmp') is not None)]
        if paired:
            actual=lambda p:p['pv_comparison'] if kind=='power' else p['observation_values']['rt_lmp']
            for key,label in ((base,'日前基线对照'),(updated,'日内采用值对照')):
                mae=sum(abs(p['predictions'][key]['value']-actual(p)) for p in paired)/len(paired)
                result.append(self.fact('compare-mae:'+key,label+' · 同目标平均绝对误差',mae,unit,text='两者都对'+('同点原模型截零光伏实际' if kind=='power' else '同点实时实际价格')+'比较；仅当前后验观察范围。',kind='metric'))
        return result

    def search_documents(self,question):
        r=retrieve(self.path,self.ctx['source_id'],question,mode=self.ctx['mode'],cutoff=self.ctx['cutoff'],access=self.access)
        items=[]
        for f in r['facts'][:4]:items.append({**f,'text':f['text'][:600]})
        return self.original_facts(items) or [self.fact('documents-empty','适用原文未命中',text='没有当前权限、资料范围与时点都符合的原文；不拿研究材料冒充官方规则。',kind='gap')]

    def check_rules(self):
        with opened(self.path) as c:n=c.execute("SELECT count(*) FROM energy_document WHERE source_id=? AND market='CAISO' AND purpose='official_rule'",(self.ctx['source_id'],)).fetchone()[0]
        return [self.fact('rule-count','当前绑定的官方规则资料',n,'份',text='绑定也不等于已适用或可执行；仍需主体、品种、日期和真实业务输入。',kind='rule_check'),self.fact('rule-money','正式金额暂不计算',text='缺真实适用依据，不使用默认费率或申报比例；量价研究继续。',kind='gap')]

    def read_plan(self):
        if not self.plan:return [self.fact('plan-missing','尚未选择固定方案',text='不自动选择另一个方案，也不替用户确认归档。',kind='gap')]
        p=self.plan;result=[self.fact('plan-version','所选研究方案版本',p['version'],'版',text='已归档只读。' if p['archive'] else '待人工核对，未归档。',kind='plan',archived=bool(p['archive']),plan_id=p['id'])]
        if self.business:
            from .energy_plan_business import grounding
            result.append(self.fact('plan-business:'+self.business['content_hash'],'所选合同与申报草案',text=grounding(self.business),kind='plan_business',business_hash=self.business['content_hash']))
            linked=(p['analysis'].get('rolling_reference') or {}).get('receipt')
            if linked:
                from .energy_rolling_business import description
                result.append(self.fact('rolling:'+linked['hash'],'原采用方案与本次修订对照',
                                        text=description(linked),kind='relationship',rolling_hash=linked['hash']))
            rows=sorted(self.business['body']['rows'],key=lambda r:r['start']!=self.selected)
            for row in rows[:6]:result.append(self.fact('business-slot:'+self.business['content_hash']+':'+row['start'],row['start'][11:16]+' UTC · 合同与申报草案',row.get('quantity'),'MWh',text='计划报价 '+str(row.get('price','未填'))+' '+self.business['body']['quote_currency']+'/MWh；合同分解 '+str(row.get('contract_quantity','未填'))+' MWh；填写依据 '+row['reason'],start=row['start'],kind='plan_business'))
            from .energy_business_evidence import points as record_points
            positions=[r for item in self.business['body'].get('commitments',[]) for r in record_points(item['record'])]
            for position in sorted(positions,key=lambda r:r['start']!=self.selected)[:6]:
                values=position['values'];currency={'USD':'美元','CNY':'人民币'}.get(values.get('currency'),'原币种')
                result.append(self.fact('business-position:'+position['id']+':'+position['start'],position['start'][11:16]+' UTC · 固定日前成交量依据',values.get('quantity'),'MWh',
                    text='本草案已绑定此原件版本；日前成交价 '+format(values['price'],'.5g')+' '+currency+'/MWh；'+('研究声明，非企业正式原件' if position['origin']=='research' else '外部原件声明，真实性另行核验')+'。仅代表此覆盖区间，不推定全日齐备。',
                    start=position['start'],kind='day_ahead_position',price=values['price'],available_at=position.get('available_at')))
        if self.business_calculation:
            calculation=self.business_calculation
            facts={
                'program':calculation['program'],'phase':calculation['phase'],'totals':calculation['totals'],
                'parameters':calculation['parameters'],'qualification':calculation['qualification'],'formal_net':None}
            currency_name='人民币' if calculation.get('currency')=='CNY' else '美元'
            totals=calculation['totals'];number=lambda v:'缺项' if v is None else format(v,'.5g')
            text='核算环节：'+{'expected':'方案预估','observed':'已揭示研究核对','execution':'执行原件核对'}[calculation['phase']]+'；完整区间 '+str(totals['covered'])+' / '+str(totals['expected'])+'；研究毛额 '+number(totals['gross'])+' '+currency_name+'；明确费用 '+number(totals['cost'])+' '+currency_name+'；扣除已填费用后的参考 '+number(totals['net_reference'])+' '+currency_name+'。'+calculation['qualification']
            result.append(self.fact('business-calculation:'+calculation['id'],'所选业务核算回执',text=text,
                calculation=facts,kind='research_calculation',calculation_id=calculation['id'],business_hash=calculation['business_hash']))
        point=next((x for x in p['points'] if x['start']==self.selected),p['points'][0])
        if point.get('constraint_reference'):
            v=point['constraint_reference']
            result.append(self.fact('capacity-reference:'+point['start'],'登记容量与调度限制后的功率参考',v['adopted'],'MW',start=point['start'],kind='relationship',text='按本版登记约束确定；物理模型原值保留为 '+format(point['model_pv'],'.5g')+' MW，尚待人工审核。'))
        for key,unit in (('pv','MW'),('price','美元/MWh')):
            result.append(self.fact('plan-value:'+key,point['start'][11:16]+' UTC · 当前'+('功率' if key=='pv' else '价格')+'参考',point[key],unit,text='模型原值与人工参考分开；读取不代表重新批准。',start=point['start'],kind='plan'))
        for changed in p['points']:
            for field,manual in changed.get('manual',{}).items():
                result.append(self.fact('manual-current:'+field+':'+changed['start'],changed['start'][11:16]+' UTC · 当前人工'+('功率' if field=='pv' else '价格')+'采用值',changed[field],'MW' if field=='pv' else '美元/MWh',text=manual['reason'],start=changed['start'],kind='manual'))
                result.append(self.fact('manual-delta:'+field+':'+changed['start'],changed['start'][11:16]+' UTC · 人工'+('功率' if field=='pv' else '价格')+'相对原模型差量',manual['delta'],'MW' if field=='pv' else '美元/MWh',text='当前采用值减原模型值；非零表示确有人工改动，不能声称与原模型完全一致。',start=changed['start'],kind='manual_delta'))
        return result

    def read_review(self):
        if not self.plan or not self.plan['reviews']:return [self.fact('review-missing','尚无已存固定版本复盘',text='需由用户在方案页确认归档并生成同点复盘，智能体不代做确认。',kind='gap')]
        r=self.review;result=[]
        if not r:return [self.fact('review-selection-missing','所选复盘不可用',text='请明确选择对应归档的复盘记录。',kind='gap')]
        for key,unit in (('pv','MW'),('price','美元/MWh')):
            m=r['metrics'][key]
            result += [self.fact('review-count:'+key,('功率' if key=='pv' else '价格')+'共同样本',m['count'],'小时',kind='metric'),self.fact('review-model:'+key,'模型参考平均绝对误差',m['model_mae'],unit,kind='metric'),self.fact('review-human:'+key,'人工参考平均绝对误差',m['reference_mae'],unit,kind='metric')]
        for key,m in r['metrics'].get('targets',{}).items():
            result.append(self.fact('review-target:'+key,m['name']+'平均绝对误差',m['mae'],m['unit'],text='固定复盘内有效配对'+str(m['count'])+'点；目标与加回口径分别核对。',kind='metric'))
        return result

    def read_experiences(self):
        with opened(self.path) as c:
            uses=self.scope['_experience_choices'] if '_experience_choices' in self.scope else experience_choices(c,self.ctx)
            from .energy_report_experiences import choices
            report_cases=self.scope['_report_experience_choices'] if '_report_experience_choices' in self.scope else choices(c,self.ctx)
        result=[]
        for case in report_cases[:4]:
            result.append(self.fact('report-case:'+case['id'],'已排除复盘经验' if case['decision']=='excluded' else '复盘经验 · '+{'supported':'本期样本支持','counterexample':'反例','uncertain':'仍需观察'}[case['conclusion']],
                text=case['reason']+'；适用条件：'+case['conditions']+'；'+case['text'],kind='experience',
                report_experience_id=case['id'],experience_decision=case['decision'],experience_reason=case['reason']))
        for u in uses[:4]:
            life=u.get('current_lifecycle') or u.get('lifecycle') or {}
            status=life.get('state',life.get('current_state','active'))
            prefix='原引用现已'+{'withdrawn':'撤回','needs_review':'列为待复核'}.get(status,'变更')+'，只解释原方案，不用于新建议。' if status!='active' else '可参考，非自动采纳。' if u['decision']=='used' else '排除。'
            body=u['text'][:220] if u['decision']=='used' and status=='active' else '经验正文未带入本次分析。'
            result.append(self.fact('case:'+u['experience_id'],'参考案例 · '+{'supported':'样本支持','counterexample':'反例','uncertain':'仍需观察'}[u['kind']] if u['decision']=='used' and status=='active' else '已排除参考案例',text=prefix+u['reason']+'；'+body,kind='experience'))
        return result or [self.fact('case-empty','当前没有已确认参考案例',text='不生成虚构经验，也不把本次模型文字自动登记为已确认经验。',kind='gap')]
