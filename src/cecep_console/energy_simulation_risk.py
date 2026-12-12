"""Current-round deterministic risk; no database, archive lookup or trading action."""
from __future__ import annotations

from copy import deepcopy
import math
import re

from .energy_contracts import MODULES, digest, instant
from .energy_plan_risk import evaluate as evaluate_adopted

PROTOCOL='simulation_risk_v1'


def _number(value):
    return float(value) if isinstance(value,(int,float)) and not isinstance(value,bool) and math.isfinite(value) else None


def _same(a,b):
    return a is not None and b is not None and math.isclose(a,b,rel_tol=1e-9,abs_tol=1e-9)


def _business_text(value,default):
    if not isinstance(value,str) or not value.strip():return default
    text=value[:240]
    for key,spec in MODULES.items():text=text.replace(key,spec['name'])
    text=re.sub(r'[A-Za-z][A-Za-z0-9]*_[A-Za-z0-9_]+','相关输入项',text)
    text=re.sub(r'(?:/[A-Za-z0-9_.-]+){2,}','原输入资产',text)
    return text


def _prediction(point,module):
    row=(point.get('predictions') or {}).get(module)
    return row if isinstance(row,dict) else {}


def _known(point,field):
    proof=(point.get('field_availability') or {}).get(field) or {}
    if proof.get('available') is not True:return None
    # Both containers belong to the disclosed context. The per-field proof is
    # mandatory even when another observation made actual_visible true.
    values=point.get('observation_values')
    value=_number(values.get(field)) if isinstance(values,dict) else None
    return value if value is not None else _number((point.get('values') or {}).get(field))


def _anchor(point,purpose):
    clearing=_known(point,'dam_lmp') if purpose=='intraday' else None
    if clearing is not None:
        return {'kind':'known_day_ahead_clearing','value':clearing,'name':'本轮已揭示日前出清价','qualification':'simulation_disclosure'}
    return {'kind':'day_ahead_model','value':_number(_prediction(point,'price_day').get('value')),'name':'日前模型价格参考','qualification':'model_reference'}


def _scope(ctx,purpose):
    if not isinstance(ctx,dict) or purpose not in ('day_ahead','intraday'):raise ValueError('请选择日前或日内风险用途')
    sim=ctx.get('simulation') or {}
    if not isinstance(sim,dict):raise ValueError('本轮仿真范围不完整')
    cutoff=instant(sim.get('business_time') or ctx.get('cutoff'))
    return {'simulation_id':sim.get('id'),'round':sim.get('round'),'revision':sim.get('revision'),
            'source_id':ctx.get('source_id'),'day':ctx.get('day'),'cutoff':cutoff,'business_time':cutoff,
            'purpose':purpose,'context_key':ctx.get('context_key')},sim


def _rows(ctx,purpose,points):
    source=ctx.get('points') or []
    if not isinstance(source,list):raise ValueError('本轮目标区间格式不正确')
    original={}
    for p in source:
        if not isinstance(p,dict):raise ValueError('本轮目标区间缺项')
        start,end=instant(p.get('start')),instant(p.get('end'))
        if start in original or start>=end or start[:10]!=ctx.get('day'):raise ValueError('目标区间重复或不属于本轮业务日')
        original[start]=p
    supplied=points is not None
    if supplied and not isinstance(points,list):raise ValueError('采用参考须为固定区间列表')
    chosen=points if supplied else source
    seen=set();result=[]
    for candidate in chosen:
        if not isinstance(candidate,dict):raise ValueError('采用参考区间不完整')
        start=instant(candidate.get('start'));base=original.get(start)
        if not base or start in seen or instant(candidate.get('end'))!=instant(base['end']):raise ValueError('采用区间重复或与本轮原生区间不同')
        seen.add(start)
        pvday,pvupdate,dayprice,spread=(_prediction(base,m) for m in ('pv_day','pv_update','price_day','price_update'))
        baseline_pv=_number(pvday.get('value'));baseline_price=_number(dayprice.get('value'))
        model_pv=_number(pvupdate.get('value')) if purpose=='intraday' else baseline_pv
        if model_pv is None:model_pv=baseline_pv
        raw_spread=_number(spread.get('correction'))
        if raw_spread is None:raw_spread=_number(spread.get('raw'))
        anchor=_anchor(base,purpose)
        original_rt=_number(spread.get('value'))
        business_rt=anchor['value']+raw_spread if anchor['kind']=='known_day_ahead_clearing' and raw_spread is not None else None
        model_price=original_rt if purpose=='intraday' and original_rt is not None else baseline_price
        p={'start':start,'end':instant(base['end']),'baseline_pv':baseline_pv,'baseline_price':baseline_price,
           'model_pv':model_pv,'model_price':model_price,'pv':model_pv,'price':business_rt if purpose=='intraday' and business_rt is not None else model_price,'manual':{},
           'spread':raw_spread if purpose=='intraday' or (ctx.get('simulation') or {}).get('pre_declaration_spread',{}).get('qualified') is True else None,'price_anchor':anchor,
           'original_model_rt':original_rt if purpose=='intraday' else None,'business_rt':business_rt if purpose=='intraday' else None}
        if supplied:
            for key in ('baseline_pv','baseline_price','model_pv','model_price','pv','price','spread'):
                if key in candidate:p[key]=_number(candidate[key])
            p['manual']=deepcopy(candidate.get('manual') or {})
        result.append(p)
    return sorted(result,key=lambda p:p['start']),original


def _ranges(warnings):
    ordered=sorted({(w['start'],w['end']) for w in warnings if w.get('start')})
    ranges=[]
    for start,end in ordered:
        if ranges and ranges[-1]['end']==start:
            ranges[-1]['end']=end;ranges[-1]['points']+=1
        else:ranges.append({'start':start,'end':end,'points':1})
    return ranges


def _groups(warnings):
    found={}
    for w in warnings:
        key=(w['rule'],w.get('module'),w['state'],w.get('temporal','future'))
        found.setdefault(key,[]).append(w)
    groups=[]
    for key,items in found.items():
        first=items[0];starts=sorted({w['start'] for w in items if w.get('start')})
        groups.append({'key':digest(key),'rule':key[0],'module':key[1],'state':key[2],'temporal':key[3],
                       'name':first['name'],'text':first['text'],'keys':[w['key'] for w in items],
                       'ranges':_ranges(items),'starts':starts,'affected_points':len(starts),
                       'representative_start':starts[0] if starts else None,'transition':'resolved' if all(w['transition']=='resolved' for w in items) else 'new' if any(w['transition']=='new' for w in items) else 'continuing'})
    return sorted(groups,key=lambda g:(g['temporal']=='past_unresolved',g['state']!='missing',g['name']))


def _interval(prediction,module,start):
    details=prediction.get('interval') or {}
    if not isinstance(details,dict):return None
    target=details.get('target') or prediction.get('interval_target')
    if not target and module.endswith('day'):target='adopted'
    low=_number(details.get('lower',prediction.get('lower')));high=_number(details.get('upper',prediction.get('upper')))
    if target not in ('raw','adopted') or low is None or high is None:return None
    if low>high:return {'module':module,'start':start,'state':'invalid','name':'模型分位区间次序无效'}
    return {'module':module,'start':start,'state':'available','name':'模型原始目标分位' if target=='raw' else '模型采用目标区间',
            'target':target,'lower':low,'upper':high,'unit':MODULES[module]['unit'],'confidence':None,
            'notice':'原生模型区间不是历史误差范围，不据此填造风险概率'}


def _can_resolve(w,p,modules,source_rows,intervals):
    rule=w.get('rule','');module=w.get('module')
    if rule=='input_details_partial':return all(m['input_issues_complete'] for m in modules.values() if m['required_now'])
    if rule.startswith('input_'):
        return module in modules and modules[module]['input_issue_count']==0 and modules[module]['input_issues_complete']
    if w.get('start') is None:return module in modules and modules[module]['execution_state']=='succeeded' and modules[module]['prediction_count']>0
    if not p:return False
    if rule.startswith('missing_model_'):return p.get('model_pv') is not None if module and module.startswith('pv') else p.get('model_price') is not None
    if rule in ('negative_power','power_adopted_changed'):return p.get('pv') is not None and p.get('model_pv') is not None
    if rule in ('negative_price','generation_at_negative_price'):return p.get('price') is not None and p.get('model_price') is not None and (rule!='generation_at_negative_price' or p.get('pv') is not None)
    if rule in ('lower_power_higher_price','higher_power_lower_price','missing_reference'):
        return all(p.get(k) is not None for k in ('pv','price','baseline_pv','model_pv','model_price')) and p.get('price_anchor',{}).get('value') is not None
    if rule=='clearing_anchor_missing':return p.get('price_anchor',{}).get('kind')=='known_day_ahead_clearing'
    if rule=='price_reference_gap':return p.get('price_anchor',{}).get('kind')=='known_day_ahead_clearing' and all(p.get(k) is not None for k in ('spread','original_model_rt','business_rt'))
    if rule.startswith('native_'):return any(i['module']==module and i['start']==p['start'] and i['state']=='available' for i in intervals)
    if rule.startswith(('baseline_version_mismatch_','addback_mismatch_')):
        q=_prediction(source_rows[p['start']],module)
        return all(_number(q.get(k)) is not None for k in ('baseline','correction','value'))
    if rule=='negative_spread_with_generation':return p.get('spread') is not None and p.get('pv') is not None
    return all(p.get(k) is not None for k in ('model_pv','model_price'))


def report(ctx,purpose,previous=None,points=None):
    scope,sim=_scope(ctx,purpose);rows,source_rows=_rows(ctx,purpose,points)
    cutoff=scope['cutoff'];active=[p for p in rows if p['start']>=cutoff];warnings=[]
    models={};native_intervals=[];safe_history=None
    fingerprint=digest(points if points is not None else rows)
    manual=any(p['manual'] for p in rows)
    analysis_current=ctx.get('analysis_current') is not False and (not manual or ctx.get('analysis_reference_digest')==fingerprint)
    same_previous=bool(isinstance(previous,dict) and previous.get('protocol')==PROTOCOL and all((previous.get('scope') or {}).get(k)==scope.get(k) for k in ('simulation_id','round','source_id','day','purpose')))
    prior={w['key']:w for w in (previous.get('warnings',[]) if same_previous else [])}
    def add(point,rule,name,text,*,module=None,state='attention',values=None,clear_condition=None):
        start=point['start'] if point else None;end=point['end'] if point else None
        warnings.append({'key':digest([scope['simulation_id'],scope['round'],scope['source_id'],purpose,start,rule,module]),
                         'rule':rule,'module':module,'quantity':'pv' if module and module.startswith('pv') else 'price' if module and module.startswith('price') else None,
                         'start':start,'end':end,'name':name,'text':text,'state':state,'requires_human':True,
                         'values':values or {},'clear_condition':clear_condition or '相同固定范围的新结果或采用值经工具重算后，此条件不再成立。',
                         'temporal':'future' if point else 'scope','condition_text':text,'evaluated_at':cutoff,'condition_reference_digest':fingerprint})
        if warnings[-1]['quantity'] is None:warnings[-1].pop('quantity')
    round_ok=bool(sim.get('id') and (sim.get('historical_outputs_used') is False or sim.get('fixed_day_ahead_references') is True and sim.get('historical_intraday_outputs_used') is False))
    if not round_ok:add(None,'round_not_qualified','本轮结果范围待核验','尚无明确的当前仿真轮次和结果来源，不能拿原D日曲线作本轮预测。',state='missing')
    required=('pv_day','price_day') if purpose=='day_ahead' else tuple(MODULES)
    outcomes=sim.get('model_results') or {}
    active_phase=sim.get('phase')
    for module in MODULES:
        state=outcomes.get(module) or {};state=state if isinstance(state,dict) else {};execution=state.get('state','missing')
        issues=state.get('input_issues') if isinstance(state.get('input_issues'),list) else []
        issue_count=state.get('input_issue_count')
        if not isinstance(issue_count,int) or isinstance(issue_count,bool) or issue_count<0:issue_count=len(issues) if 'input_issues' in state else None
        total=sum(_number(_prediction(p,module).get('value')) is not None for p in source_rows.values()) if round_ok else 0
        future=sum(_number(_prediction(source_rows[p['start']],module).get('value')) is not None for p in active) if round_ok else 0
        models[module]={'module':module,'name':MODULES[module]['name'],'unit':MODULES[module]['unit'],'prediction_count':total,'future_count':future,'expected_future':len(active),'execution_state':execution,'required_now':module in required,
                        'coverage_state':'complete' if active and future==len(active) else 'partial' if future else 'missing' if active else 'no_future_window',
                        'input_issue_count':issue_count,'input_issues_provided':len(issues),'input_issues_complete':issue_count is not None and issue_count==len(issues)}
        if module not in required:continue
        for issue in issues:
            if not isinstance(issue,dict):continue
            target=issue.get('target_start');point=None
            if isinstance(target,str):
                try:point=next((p for p in active if p['start']==instant(target)),None)
                except ValueError:pass
            temporal=issue.get('future_information_withheld') is True
            blocking=issue.get('blocking') is not False
            label=_business_text(issue.get('name'),'对应模型输入')
            explanation=_business_text(issue.get('reason'),'来源、窗口或输入条件尚未核验')
            add(point,'input_unrevealed' if temporal else 'input_qualification_missing' if blocking else 'input_native_missing',MODULES[module]['name']+'输入尚未揭示' if temporal else MODULES[module]['name']+'输入资格缺项' if blocking else MODULES[module]['name']+'原生缺值仍需留意',label+'：'+explanation+'。不补造数值或静默替换来源。',module=module,state='missing' if blocking else 'attention')
            warnings[-1]['key']=digest([warnings[-1]['key'],issue.get('feature'),issue.get('name'),issue.get('reason')])
            warnings[-1]['input_issue']={k:deepcopy(issue.get(k)) for k in ('feature','name','target_start','reason','blocking','future_information_withheld','native_missing_allowed')}
        if execution!='succeeded' or not total:
            add(None,'execution_unfinished_'+module,MODULES[module]['name']+'尚未完成','本阶段尚无完整成功的当前轮次模型回执；已有原值和其他有效任务仍可核对。',module=module,state='missing',clear_condition='当前轮次对应模型真实返回并保存支持窗口结果，输入和执行缺项已经核验。')
        for p in active:
            value=_number(_prediction(source_rows[p['start']],module).get('value')) if round_ok else None
            if value is None:add(p,'missing_model_'+module,MODULES[module]['name']+'覆盖缺项','此小时尚无本轮对应结果；已发基线可以保留，但不称已完成修订或借历史曲线补齐。',module=module,state='missing')
    if any(m['required_now'] and m['input_issue_count'] is not None and m['input_issue_count']>m['input_issues_provided'] for m in models.values()):
        add(None,'input_details_partial','部分输入问题明细尚未完整提供','已保存当前上下文给出的全部问题与总数；未提供的底层明细不假装已核对，可进入固定输入记录继续查看。',state='missing')
    if not round_ok:
        for p in rows:
            for k in ('baseline_pv','baseline_price','model_pv','model_price','pv','price','original_model_rt','business_rt','spread'):p[k]=None
            p['price_anchor']={**p['price_anchor'],'value':None}
    if purpose=='day_ahead':
        capability=sim.get('pre_declaration_spread') or {}
        if capability.get('qualified') is not True or capability.get('state')!='succeeded' or not capability.get('forecast_count'):add(None,'pre_declaration_spread_missing','申报前价差资格或结果缺项','当前日内价差结果不自动具备申报前资格；日前功率和价格分析继续。',module='price_update',state='missing')
        elif round_ok and len(active)>1 and all(p['spread'] is not None for p in active):
            signals=[p['spread'] for p in active]
            if max(signals)<0 or min(signals)>0:
                direction='低于' if max(signals)<0 else '高于'
                add(None,'one_sided_predeclaration','申报前价差方向集中',
                    '全部可用时段的预测实时价均'+direction+'日前价。请核对统一增减报量的风险和维持原报量的备选。',
                    module='price_update',values={'同向时段':{'value':len(signals),'unit':'段'}})
    for p in active:
        base=source_rows[p['start']]
        if p['pv'] is not None and p['pv']<0:add(p,'negative_power','功率参考为负','模型及采用功率须按已登记的非负约束核对；原始观测保留，不用缺容量资料编上限。',module='pv_update' if purpose=='intraday' else 'pv_day',values={'采用功率':{'value':p['pv'],'unit':'MW'}})
        if p['price'] is not None and p['price']<0:
            add(p,'negative_price','负价格参考','当前价格参考为负，需核对采用目的和适用条件；不直接据此声称应交易或已经亏损。',module='price_update' if purpose=='intraday' else 'price_day',values={'价格参考':{'value':p['price'],'unit':'美元/MWh'}})
            if p['pv'] is not None and p['pv']>0:add(p,'generation_at_negative_price','正出力与负价格同点','同一小时存在正功率参考与负价格参考，应核对量价采用及约束，不能只看价格或直接换算收益。',module='combined',values={'功率参考':{'value':p['pv'],'unit':'MW'},'价格参考':{'value':p['price'],'unit':'美元/MWh'}})
        if purpose=='intraday' and p['original_model_rt'] is not None and p['business_rt'] is not None and not _same(p['original_model_rt'],p['business_rt']):
            add(p,'price_reference_gap','两种价格加回参考不同','已知出清价加价差的业务参考，与原模型日前价加价差的原采用值分别保留；差异不是独立模型逻辑冲突。',module='price_update',values={'原模型实时采用值':{'value':p['original_model_rt'],'unit':'美元/MWh'},'业务锚定参考':{'value':p['business_rt'],'unit':'美元/MWh'},'两者差量':{'value':p['business_rt']-p['original_model_rt'],'unit':'美元/MWh'}})
        if p['spread'] is not None and p['spread']<0 and p['pv'] is not None and p['pv']>0:
            add(p,'negative_spread_with_generation','正出力对应负向价差','同一小时有正功率参考和负向实时减日前价差，应核对采用目的与交易权益，不直接推断收益或损失。',module='price_update',values={'功率参考':{'value':p['pv'],'unit':'MW'},'预测价差':{'value':p['spread'],'unit':'美元/MWh'}})
        for module in required:
            prediction=_prediction(base,module)
            if not round_ok:continue
            interval=_interval(prediction,module,p['start'])
            if interval:
                native_intervals.append(interval)
                if interval['state']=='invalid':add(p,'native_interval_invalid','模型区间次序无效','当前原生区间上下沿不一致，不能画作有效的不确定性范围。',module=module,state='missing')
                elif interval['lower']<0<interval['upper'] and module.startswith('price'):
                    add(p,'native_spread_crosses_zero' if module=='price_update' and interval['target']=='raw' else 'native_price_contains_negative','模型原生价差区间跨零' if module=='price_update' and interval['target']=='raw' else '模型原生价格区间含负价','该范围是已给模型目标的原生区间线索，不是历史误差带或风险概率。',module=module,values={'区间下沿':{'value':interval['lower'],'unit':interval['unit']},'区间上沿':{'value':interval['upper'],'unit':interval['unit']}})
        for module,baseline_key in (('pv_update','baseline_pv'),('price_update','baseline_price')):
            q=_prediction(base,module);own_base=_number(q.get('baseline'));raw=_number(q.get('correction'));value=_number(q.get('value'))
            if not round_ok or purpose!='intraday' or own_base is None:continue
            if p[baseline_key] is not None and not _same(own_base,p[baseline_key]):add(p,'baseline_version_mismatch_'+module,'修订与日前基线不一致','修订保留的基线值与当前对应日前值不同，应回到原运行核对，不能直接拼接。',module=module,state='missing')
            expected=max(0,own_base+raw) if module=='pv_update' and raw is not None else own_base+raw if raw is not None else None
            if expected is not None and value is not None and not _same(expected,value):add(p,'addback_mismatch_'+module,'修正量加回待核验','原基线、模型原始修正量与采用输出不满足当前已声明合成关系；原值不修改。',module=module,state='missing')
    # The existing adopted-risk program supplies the shared quantity/price
    # conditions. Filter the future window here, including the interval starting
    # exactly at the clock; pass retrospective only to prevent its > cutoff filter.
    assessed=evaluate_adopted(active,purpose=purpose,cutoff=cutoff,intent='retrospective',analysis_current=analysis_current)
    for item in assessed['warnings']:
        p=next(p for p in active if p['start']==item['start'])
        values={name:{'value':value,'unit':unit} for name,value,unit in [('日前功率基线',p['baseline_pv'],'MW'),('当前功率采用',p['pv'],'MW'),('价格锚点',p['price_anchor'].get('value'),'美元/MWh'),('当前价格采用',p['price'],'美元/MWh')] if value is not None}
        add(p,item['rule'],item['name'],item['text'],module='combined' if item['rule'] in ('missing_reference','lower_power_higher_price','higher_power_lower_price') else 'price_update' if item['rule']=='clearing_anchor_missing' else 'adopted',state=item['state'],values=values)
    # Record intervals without claiming that a completed interval's old trigger
    # disappeared. Missing new evidence also cannot resolve an earlier warning.
    current={w['key']:w for w in warnings};by_start={p['start']:p for p in rows};resolved=[]
    for key,old in prior.items():
        if key in current:continue
        point=by_start.get(old.get('start'))
        original_text=old.get('condition_text',old['text'])
        if old.get('start') and (old['start']<cutoff or not point):
            warnings.append({**deepcopy(old),'temporal':'past_unresolved' if old['start']<cutoff else 'not_reassessed','transition':'continuing','condition_text':original_text,'text':original_text+' 原区间已过去或不在当前采用范围，保留原条件记录，不按时间推进自动解除。','evidence_current':False});continue
        if _can_resolve(old,point,models,source_rows,native_intervals):resolved.append({**deepcopy(old),'transition':'resolved','resolution':'相同轮次与范围的新数值已重算，此触发条件当前不再成立；原记录保留。'})
        else:warnings.append({**deepcopy(old),'transition':'continuing','condition_text':original_text,'text':original_text+' 当前证据不足，尚不能判断原条件解除。','evidence_current':False})
    for w in warnings:w['transition']='continuing' if w['key'] in prior else 'new'
    for w in warnings:w.setdefault('evidence_current',True)
    groups=_groups(warnings)
    markers=[{'start':p['start'],'end':p['end'],'count':sum(w.get('start')==p['start'] for w in warnings),'missing':any(w.get('start')==p['start'] and w['state']=='missing' for w in warnings),'resolved':sum(w.get('start')==p['start'] for w in resolved),'representative_keys':[g['key'] for g in groups if g['representative_start']==p['start']]} for p in rows]
    prices=[p for p in active if p['price'] is not None];powers=[p for p in active if p['pv'] is not None]
    extrema={'minimum_price':min(prices,key=lambda p:p['price']) if prices else None,'maximum_price':max(prices,key=lambda p:p['price']) if prices else None,'maximum_power':max(powers,key=lambda p:p['pv']) if powers else None}
    history=ctx.get('history_risk_reference')
    try:
        if isinstance(history,dict) and history.get('source_id')==scope['source_id'] and history.get('end') and instant(history['end'])<=scope['day']+'T00:00:00+00:00' and history.get('fixed_model_versions') is True:safe_history=deepcopy(history)
    except ValueError:pass
    return {'protocol':PROTOCOL,'reference_digest':fingerprint,'purpose':purpose,'cutoff':cutoff,'intent':'decision','scope':scope,
            'evaluated_points':len(active),'warnings':warnings,'resolved':resolved,'groups':groups,'resolved_groups':_groups(resolved),'markers':markers,
            'analysis_current':analysis_current,'requires_review':bool(warnings),'automatic_actions':[],
            'metrics':{'modules':list(models.values()),'current_points':rows,'affected_points':len({w['start'] for w in warnings if w.get('start')}),'raw_warning_count':len(warnings),'group_count':len(groups),'native_intervals':native_intervals,'history_reference':safe_history,'extrema':extrema,
                       'numeric_state':'incomplete' if any(w['state']=='missing' for w in warnings) else 'conditions_triggered' if warnings else 'checked_conditions_only','probability':None,'capacity_limit_applied':False,'previous_comparable':same_previous},
            'notice':'当前条件、模型原生区间与历史误差分开；缺资料不等于低风险，处理意见不自动解除条件。'}


def facts(risk):
    return [{'id':'simulation-risk-'+w['key'],'kind':'adopted_risk','name':w['name'],'text':w['text'],'value':None,'unit':'','start':w.get('start'),
             'risk_protocol':risk['protocol'],'reference_digest':risk['reference_digest'],'simulation_scope':risk['scope'],
             'condition_values':deepcopy(w.get('values') or {}),'condition_current':w.get('evidence_current',True),
             'condition_evaluated_at':w.get('evaluated_at'),'condition_reference_digest':w.get('condition_reference_digest'),
             **({'input_issue':deepcopy(w['input_issue'])} if 'input_issue' in w else {})} for w in risk['warnings']]
