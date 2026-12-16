"""Typed business task cards, fixed inputs and reviewable missing requirements."""
import json,math
from datetime import datetime
from .energy_store import opened,action,command_result,remember,ident,now,digest
from .energy_contracts import instant

KIND='business_task_profile_v1'
SCHEMAS={
 'generation':('发电参考计划',[('available_capacity','可用容量 · MW','number'),('dispatch_limit','调度上限 · MW','number'),('constraint_basis','设备及调度依据','text'),('capacity_periods','分时容量与调度限制','capacity')]),
 'quotation':('报量报价计划',[('quantity_basis','报量来源与约束','text'),('quote_floor','报价下限 / MWh','number'),('quote_cap','报价上限 / MWh','number'),('deadline','申报截止 · UTC','time'),('alternative','未受理时的备选','text')]),
 'contract':('中长期合同分解',[('delivery_basis','交割曲线依据','text'),('rights_basis','电量权益依据','text')]),
 'green':('绿电与环境属性',[('attribute_batch','环境属性批次','text'),('rights_owner','属性权益主体','text'),('entitled_mwh','批次可售属性电量 · MWh','number'),('allocated_mwh','本方案属性电量 · MWh','number'),('attribute_price','属性单价 / MWh','number'),('ownership_basis','属性归属与核验依据','text'),('green_rows','分时属性电量','curve')]),
 'intraday':('日内调整与偏差处置',[('execution_deadline','处置截止 · UTC','time'),('quantity_limit','最大可调整电量 · MWh','number'),('action','拟采取的业务动作','text'),('fallback','未执行时的处理','text')]),
 'settlement':('核算与对账',[('bill_period','核算账期','text'),('tax_basis','税费口径','text'),('included_charges','账单已含费用项目','text')]),
 'improvement':('复盘改进计划',[('target_version','拟改进对象及版本','text'),('acceptance','接收条件和保护指标','text'),('owner','处理负责人','text')])}
COMMON=[('legal_entity','交易主体','text'),('site','场站','text'),('dispatch_unit','调度单元','text'),('metering_point','计量点','text'),('market_node','市场节点','text'),('mapping_basis','对象映射依据','text')]


def schema():return [{'key':k,'name':v[0],'fields':[{'key':key,'name':name,'kind':kind} for key,name,kind in COMMON+v[1]]} for k,v in SCHEMAS.items()]

def components(body):
    if 'components' in body:return dict(body['components'])
    legacy=body.get('profile')
    return {legacy['kind']:legacy} if legacy else {}

def component(body,kind):
    return components(body).get(kind,{})

def common_values(body):
    values={k:v for k,v in body.get('object_mapping',{}).get('values',{}).items() if k in {x[0] for x in COMMON}}
    for item in components(body).values():
        for key,_,_ in COMMON:
            value=item['values'].get(key)
            if value is not None:
                if key in values and values[key]!=value:raise ValueError('同版业务分项的对象映射不一致')
                values[key]=value
    return values

def rebuild(c,p,d,previous):
    result={}
    for kind,item in components(previous).items():
        context={'body':{**d['body'],'components':components(previous)}}
        values,missing=validate(c,p,context,kind,item['values'])
        result[kind]={**item,'values':values,'derived':derived(p,d,kind,values),'missing':missing,'state':'needs_information' if missing else 'ready_for_review'}
    return result

def derived(p,d,kind,values):
    rows=[]
    from .energy_business_terms import position
    for point in p['points']:
        hours=(datetime.fromisoformat(point['end'])-datetime.fromisoformat(point['start'])).total_seconds()/3600
        if kind=='generation':
            from .energy_capacity import values_at
            original=point.get('model_pv');specific=values_at(values,point['start'])
            limits=[specific.get('available_capacity'),specific.get('dispatch_limit')]
            planned=min([original]+limits) if original is not None and all(v is not None for v in limits) else None
            rows.append({'start':point['start'],'end':point['end'],'physical_reference':original,'planned_power':planned,'reduction':original-planned if planned is not None else None,
                         'estimated_energy':planned*hours if planned is not None and d['body']['average_power_assumption'] else None})
        elif kind=='intraday':
            fixed=position(d,point);forecast=point.get('pv');q=fixed['quantity'];delta=forecast*hours-q if forecast is not None and q is not None and d['body']['average_power_assumption'] else None
            rows.append({'start':point['start'],'end':point['end'],'committed_quantity':q,'forecast_energy':forecast*hours if forecast is not None and d['body']['average_power_assumption'] else None,'quantity_exposure':delta,
                         'uncovered_after_declared_limit':max(0,abs(delta)-values['quantity_limit']) if delta is not None and values.get('quantity_limit') is not None else None})
    return rows


def view(c,pid):
    from .energy_plan_business import current,_plan
    p=_plan(c,pid);s=current(c,pid);d=s['draft'];profile=d['body'].get('profile') if d else None
    return {'business_draft_id':d['id'] if d else None,'business_revision':d['revision'] if d else 0,'schemas':schema(),'profile':profile,'components':list(components(d['body']).values()) if d else [],'common_values':common_values(d['body']) if d else {},'editable':s['editable'],'requires_business_draft':not d,'facts':{
       'day':p['day'],'purpose':p['purpose'],'cutoff':p['cutoff_at'],'scope':s['scope'],'contract_count':len((d or {}).get('body',{}).get('contracts',[])),
       'calculation':s['calculation'],'reconciliation':s['reconciliation']},'history':[json.loads(r['detail']) for r in c.execute('SELECT detail FROM energy_action WHERE kind=? AND object_id=? ORDER BY id DESC',(KIND,pid))]}


def validate(c,p,d,kind,values):
    allowed={k:t for k,_,t in COMMON+SCHEMAS[kind][1]}
    if not isinstance(values,dict) or set(values)-set(allowed):raise ValueError('任务字段不属于所选业务类型')
    clean={}
    for k,v in values.items():
        if v is None or v=='':continue
        if allowed[k]=='capacity':
            from .energy_capacity import validate as validate_capacity
            clean[k]=validate_capacity(values,p,d)
        elif allowed[k]=='curve':
            if not isinstance(v,list) or len(v)>len(d['body']['rows']):raise ValueError('属性分时曲线超出草案范围')
            starts={r['start']:r for r in d['body']['rows']};seen=set();curve=[]
            for row in v:
                if not isinstance(row,dict) or set(row)!={'start','quantity'}:raise ValueError('属性分时量须明确时段与电量')
                start=instant(row['start']);q=row['quantity']
                if start not in starts or start in seen or type(q) not in (float,int) or not math.isfinite(q) or q<0:raise ValueError('属性时段或电量无效')
                if starts[start].get('quantity') is None or q>starts[start]['quantity']+1e-8:raise ValueError('属性分时电量不得超过同小时草案电量')
                previous=component(d['body'],'green').get('values',{}).get('green_rows',[])
                if p.get('simulation') and start<=p['simulation']['current_business_time'] and not any(x['start']==start and x['quantity']==q for x in previous):raise ValueError('已经开始的属性交割时段不能修改')
                seen.add(start);curve.append({'start':start,'quantity':q})
            clean[k]=sorted(curve,key=lambda x:x['start'])
        elif allowed[k]=='number':
            if type(v) not in (int,float) or not math.isfinite(v):raise ValueError('请填写有效数值，缺项保持为空')
            if k not in ('quote_floor','quote_cap','attribute_price') and v<0:raise ValueError('容量和电量不可为负数')
            clean[k]=v
        elif allowed[k]=='time':clean[k]=instant(v)
        else:
            if not isinstance(v,str) or len(v.strip())>1200:raise ValueError('业务字段文字过长或无效')
            clean[k]=v.strip()
    if 'quote_floor' in clean and 'quote_cap' in clean and clean['quote_floor']>clean['quote_cap']:raise ValueError('报价下限不能高于上限')
    for k in ('deadline','execution_deadline'):
        if k in clean and clean[k]<=p['cutoff_at']:raise ValueError('执行截止须晚于所选信息截止')
    if kind=='green' and 'allocated_mwh' in clean and 'entitled_mwh' in clean:
        if 'green_rows' in clean and abs(sum(r['quantity'] for r in clean['green_rows'])-clean['allocated_mwh'])>1e-8:raise ValueError('分时属性电量合计须与本方案属性总量一致')
        if clean['allocated_mwh']>clean['entitled_mwh']:raise ValueError('本方案环境属性分配超过批次可售权益')
        if clean.get('attribute_batch') and clean.get('rights_owner'):
            prior_values=component(d['body'],'green').get('values',{})
            if prior_values.get('attribute_batch')==clean['attribute_batch'] and prior_values.get('rights_owner')==clean['rights_owner'] and prior_values.get('entitled_mwh')!=clean['entitled_mwh']:raise ValueError('同一属性批次的权益总量不能由方案改大，请先补正权益原件')
            latest={}
            for row in c.execute("SELECT a.detail,p.family_id,p.source_id FROM energy_action a JOIN energy_plan p ON p.id=a.object_id WHERE a.kind='plan_business_draft_v1' ORDER BY a.id DESC"):
                latest.setdefault(row['family_id'],json.loads(row['detail']))
            used=0
            fork=c.execute("SELECT detail FROM energy_action WHERE kind='simulation_plan_forked_from_archive' AND object_id IN (SELECT id FROM energy_plan WHERE family_id=?) ORDER BY id LIMIT 1",(p['family_id'],)).fetchone()
            fork_data=json.loads(fork['detail']) if fork else {}
            for family,other in latest.items():
                if family==p['family_id']:continue
                entry=component(other['body'],'green');v=entry.get('values',{})
                if entry.get('kind')=='green' and v.get('attribute_batch')==clean['attribute_batch'] and v.get('rights_owner')==clean['rights_owner']:
                    if v.get('entitled_mwh')!=clean['entitled_mwh']:raise ValueError('同一属性批次的可售权益口径不一致')
                    from .energy_contract_ledger import STATE,last
                    allocation=last(c,STATE,family)
                    if allocation and allocation['state']=='released' and allocation.get('business_hash')==other['content_hash']:continue
                    amount=v.get('allocated_mwh',0)
                    original_plan=c.execute('SELECT id FROM energy_plan WHERE family_id=? ORDER BY version DESC LIMIT 1',(family,)).fetchone()
                    if original_plan and c.execute('SELECT 1 FROM energy_archive WHERE plan_id=?',(original_plan['id'],)).fetchone():
                        from .energy_plan_business import _plan,_adopted_starts
                        active=_adopted_starts(c,_plan(c,original_plan['id']),2**63-1)
                        amount=sum(r['quantity'] for r in v.get('green_rows',[]) if r['start'] in active)
                    else:
                        other_fork=c.execute("SELECT detail FROM energy_action WHERE kind='simulation_plan_forked_from_archive' AND object_id IN (SELECT id FROM energy_plan WHERE family_id=?) ORDER BY id LIMIT 1",(family,)).fetchone()
                        if other_fork:
                            begin=json.loads(other_fork['detail'])['decision_time'];amount=sum(r['quantity'] for r in v.get('green_rows',[]) if r['start']>=begin)
                    if fork_data.get('archived_plan_id'):
                        previous=c.execute('SELECT family_id FROM energy_plan WHERE id=?',(fork_data['archived_plan_id'],)).fetchone()
                        if previous and previous['family_id']==family and original_plan and original_plan['id']==fork_data['archived_plan_id']:
                            replaced={r['start'] for r in clean.get('green_rows',[]) if r['start']>=fork_data['decision_time']}
                            proposed_by_hour={x['start']:x['quantity'] for x in clean.get('green_rows',[])}
                            amount-=sum(min(r['quantity'],proposed_by_hour[r['start']]) for r in v.get('green_rows',[])
                                        if r['start'] in replaced and r['start'] in active)
                    used+=max(0,amount)
            proposed=sum(r['quantity'] for r in clean.get('green_rows',[]) if r['start']>=fork_data['decision_time']) if fork_data else clean['allocated_mwh']
            if used+proposed>clean['entitled_mwh']:raise ValueError('同一环境属性批次在其他方案已分配，不能重复出售')
    missing=[name for key,name,_ in COMMON+SCHEMAS[kind][1] if key not in clean and key!='capacity_periods']
    if kind=='green' and 'green_rows' in clean:
        specified={r['start'] for r in clean['green_rows']}
        if any(r['start'] not in specified for r in d['body']['rows']):missing.append('各交付时段属性量，未分配也须明确零值')
    if kind in ('contract','green') and not d['body'].get('contracts'):missing.append('已绑定合同原件版本')
    if kind=='intraday' and not d['body'].get('commitments'):missing.append('固定日前成交持仓')
    return clean,missing


def save(path,pid,body,actor,key):
    if set(body)-{'kind','values','business_draft_id','reason','operation'} or body.get('kind') not in SCHEMAS or body.get('operation','save') not in ('save','retire'):raise ValueError('请选择已登记业务任务')
    if not isinstance(body.get('reason'),str) or not 3<=len(body['reason'].strip())<=1200:raise ValueError('请填写任务保存依据')
    payload={'operation':KIND,'plan_id':pid,'body':body}
    with opened(path,write=True) as c:
        prior=command_result(c,key,actor,payload)
        if prior:return prior
        from .energy_plan_business import current,_plan,DRAFT,_content
        p=_plan(c,pid);s=current(c,pid);d=s['draft']
        if not s['editable'] or not d or d['id']!=body.get('business_draft_id'):raise ValueError('请保存当前未归档的业务草案并核对版本')
        if body.get('operation')=='retire':
            saved=components(d['body'])
            if body['kind'] not in saved:raise ValueError('本分项尚未登记')
            del saved[body['kind']]
            normalized={**d['body'],'components':saved}
            normalized.pop('optimization',None)
            if normalized.get('profile',{}).get('kind')==body['kind']:normalized['profile']=next(iter(saved.values()),None)
            copy={k:v for k,v in d.items() if k not in ('event_id','at')}
            copy.update(id=ident('business_draft'),revision=d['revision']+1,body=normalized,created_at=now(),reason=body['reason'],content_hash=_content(p,normalized,d['contract'],d.get('site_binding')))
            from .energy_contract_ledger import check,allocation_state
            check(c,p,copy);action(c,actor,DRAFT,pid,copy);allocation_state(c,p,copy,'reserved',actor,body['reason'])
            result={'business_revision':copy['revision'],'business_draft_id':copy['id'],'retired':body['kind'],'requires_reassessment':True}
            action(c,actor,'business_component_retired_v1',pid,{'kind':body['kind'],'draft_id':copy['id'],'reason':body['reason']});remember(c,key,actor,payload,result);return result
        values,missing=validate(c,p,d,body['kind'],body.get('values'))
        previous=component(d['body'],body['kind'])
        if previous.get('kind')==body['kind'] and previous.get('values')==values:raise ValueError('任务内容未变化')
        profile={'kind':body['kind'],'name':SCHEMAS[body['kind']][0],'values':values,'derived':derived(p,d,body['kind'],values),'missing':missing,'state':'needs_information' if missing else 'ready_for_review','revision':previous.get('revision',0)+1,'reason':body['reason'].strip(),'at':now()}
        normalized={**d['body'],'profile':profile,'components':{**components(d['body']),body['kind']:profile}}
        normalized.pop('optimization',None)
        common_values(normalized)
        copy={k:v for k,v in d.items() if k not in ('event_id','at')}
        copy.update(id=ident('business_draft'),revision=d['revision']+1,body=normalized,created_at=now(),reason=profile['reason'],content_hash=_content(p,normalized,d['contract'],d.get('site_binding')))
        from .energy_contract_ledger import check,allocation_state
        check(c,p,copy);action(c,actor,DRAFT,pid,copy);allocation_state(c,p,copy,'reserved',actor,profile['reason']);action(c,actor,KIND,pid,profile)
        result={'profile':profile,'components':list(normalized['components'].values()),'business_revision':copy['revision'],'business_draft_id':copy['id'],'requires_reassessment':True};remember(c,key,actor,payload,result);return result
