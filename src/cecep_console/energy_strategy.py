"""Frozen pre-declaration strategies and matched, conditional market replay."""
import json,math
from datetime import datetime
from decimal import Decimal
from .energy_store import opened,action,command_result,remember,ident,now,digest,source
from .energy_business_calculation import number
from .energy_decision_scope import round_id, same_round
KIND='business_strategy_set_v1'
REPLAY='business_strategy_evaluation_v1'

def history(c,pid,kind=KIND):
    return [json.loads(r['detail']) for r in c.execute('SELECT detail FROM energy_action WHERE kind=? AND object_id=? ORDER BY id DESC',(kind,pid))]

def applicable(c,pid,replay,sets=None):
    if sets is None:sets=history(c,pid)
    frozen=next((s for s in sets if s['id']==replay.get('strategy_id')),None)
    return bool(frozen and frozen.get('baseline_plan_id') and frozen.get('content_hash')==replay.get('strategy_hash')
                and digest({k:v for k,v in frozen.items() if k!='content_hash'})==frozen['content_hash']
                and round_id(c,pid)==round_id(c,frozen['baseline_plan_id']))

def capture(c,scope):
    rows=c.execute("""SELECT a.detail,p.id FROM energy_action a JOIN energy_plan p ON p.id=a.object_id
        WHERE a.kind=? AND p.source_id=? AND p.mode=? AND p.day>=? AND p.day<?
        AND (SELECT json_extract(b.detail,'$.session_id') FROM energy_action b
             WHERE b.kind='simulation_bundle_bound' AND b.object_id=p.bundle_id ORDER BY b.id LIMIT 1) IS ?
        ORDER BY a.id DESC""",(REPLAY,scope['source_id'],scope['mode'],scope['period_start'][:10],
                              scope['period_end'][:10],scope.get('simulation_id')))
    return [v for row in rows if (v:=json.loads(row['detail']))['observed_until']<=scope['observed_until'] and applicable(c,row['id'],v)]

def catalog(c,pid):
    from .energy_plan_business import _plan
    p=_plan(c,pid);rows=c.execute('SELECT id,version,created_at FROM energy_plan WHERE source_id=? AND day=? AND cutoff_at=? AND purpose=? AND mode=? ORDER BY rowid DESC',(p['source_id'],p['day'],p['cutoff_at'],'day_ahead',p['mode']))
    selected=round_id(c,pid)
    rows=[r for r in rows if round_id(c,r['id'])==selected]
    sets=history(c,pid)
    for entry in sets:entry['same_round']=round_id(c,entry['baseline_plan_id'])==selected
    return {'plans':[{'id':r['id'],'name':'日前第'+str(r['version'])+'版 · '+r['created_at'][:19].replace('T',' ')} for r in rows],
            'sets':sets,'evaluations':history(c,pid,REPLAY),'eligible':p['purpose']=='day_ahead'}

def deviation_cost(q,actual,day,rt,terms):
    """Group application §666. Research parameters must be set before replay."""
    if terms is None:return None
    q,a,d,r,t,m=(Decimal(str(x)) for x in (q,actual,day,rt,terms['tolerance'],terms['multiplier']))
    excess=max(Decimal(0),abs(q-a)-t*q)
    return float(excess*abs(d-r)*m) if (q-a)*(d-r)>0 else 0.


def _validate_terms(terms):
    if (not isinstance(terms,dict) or set(terms)!={'tolerance','multiplier','fees_exclude_penalty'}
            or terms['fees_exclude_penalty'] is not True
            or any(number(terms[k]) is None or terms[k]<0 for k in ('tolerance','multiplier'))
            or terms['tolerance']>1):
        raise ValueError('请明确偏差容忍比例、扣款乘数，并确认费用未重复包含扣款')

def save(path,pid,body,actor,key):
    required={'baseline_plan_id','business_draft_id','base_ratio','adjustment_ratio','quantity_cap','fee_items','fill_assumption','basis'}
    if 'selection' in body:
        spec=body['selection']
        if not isinstance(spec,dict) or set(spec)-{'objective','confirmed','min_cash','max_total','max_change','price_step'}:
            raise ValueError('请确认本版排序和跨时段约束')
        if spec.get('objective') not in ('feasible','worst_then_mean','mean_then_worst') or spec.get('confirmed') is not True:
            raise ValueError('请确认候选评价口径')
        for k in ('min_cash','max_total','max_change','price_step'):
            if k in spec and (number(spec[k]) is None or k!='min_cash' and spec[k]<0 or k=='price_step' and spec[k]==0):
                raise ValueError('电量及变化上限须为非负数，报价步长须为正数')
        required.add('selection')
    if 'deviation_terms' in body:
        _validate_terms(body['deviation_terms'])
        required.add('deviation_terms')
    if set(body)!=required or body.get('fill_assumption') not in ('all_accepted','price_taker'):raise ValueError('请明确基准方案、报量策略、费用和成交假设')
    if not isinstance(body.get('basis'),str) or not 3<=len(body['basis'].strip())<=1200:raise ValueError('请说明策略来源和成交假设依据')
    for field in ('base_ratio','adjustment_ratio','quantity_cap'):
        if number(body.get(field)) is None or body[field]<0:raise ValueError('报量比例、调整幅度和每段上限须明确非负数值')
    if body['base_ratio']>1 or body['adjustment_ratio']>1:raise ValueError('研究报量及调整比例须在零至一之间')
    payload={'operation':KIND,'plan_id':pid,'body':body}
    with opened(path,write=True) as c:
        old=command_result(c,key,actor,payload)
        if old:return old
        from .energy_plan_business import _plan,current
        from .energy_business_profiles import components,component
        p=_plan(c,pid);baseline=_plan(c,body['baseline_plan_id']);state=current(c,pid);d=state['draft']
        if not d or d['id']!=body['business_draft_id'] or not state['editable']:raise ValueError('请选择当前可编辑的业务方案版本')
        if p['purpose']!='day_ahead' or baseline['purpose']!='day_ahead':raise ValueError('成交后持仓固定，策略报量生成仅用于申报前方案')
        if any(p[k]!=baseline[k] for k in ('source_id','day','cutoff_at','mode')):raise ValueError('基准与项目方案须同来源、目标日、信息截止及模式')
        same_round(c,pid,baseline['id'])
        late=bool(p.get('simulation') and p['simulation']['current_business_time']>=p['coverage_start'])
        if late and p['mode']=='strict':raise ValueError('已进入交付日，不能追认申报前策略')
        from .energy_business_costs import fees
        items=fees({'fee_items':body['fee_items']},d['body']['quote_currency'])
        if body['fill_assumption']=='price_taker' and d['body'].get('quote_curve_stale'):
            raise ValueError('分段报价与当前报量不一致，请先保存匹配的曲线')
        if not items:raise ValueError('比较须明确费用，零费用也须有依据')
        if d['body']['average_power_assumption'] is not True:raise ValueError('请明确区间平均功率的电量换算假设')
        if d['body']['quote_currency']!='USD':raise ValueError('公开源价格使用美元，策略回放不得跨币种混算')
        oldpoints={r['start']:r for r in baseline['points']};planned={r['start']:r for r in d['body']['rows']};rows=[];excluded=[]
        from .energy_delivery_contract import boundary, validate_offers
        validate_offers(p,d,adopting=True)
        limit_values=component(d['body'],'generation').get('values',{})
        for point in p['points']:
            if point['start']<p['cutoff_at']:
                excluded.append({'start':point['start'],'reason':'目标时段早于策略信息截止'});continue
            oldpoint=oldpoints.get(point['start']);planrow=planned.get(point['start'],{});spread=point.get('pre_declaration_price_reference')
            if not oldpoint or any(number(v) is None for v in (oldpoint.get('model_pv'),point.get('model_pv'),point.get('baseline_price'),spread,planrow.get('entitled_quantity'))):
                excluded.append({'start':point['start'],'reason':'缺原预测、项目预测、申报前价格或明确可交易权益'});continue
            hours=(datetime.fromisoformat(point['end'])-datetime.fromisoformat(point['start'])).total_seconds()/3600
            cap=min(body['quantity_cap'],planrow['entitled_quantity'])
            from .energy_capacity import values_at
            limit_values=values_at(component(d['body'],'generation').get('values',{}),point['start'])
            caps=[limit_values.get(k) for k in ('available_capacity','dispatch_limit')]
            for limit in caps:
                if number(limit) is not None:cap=min(cap,limit*hours)
            bound=boundary(d['body'],planrow,point)
            reserve=bound['reserved']
            if bound['cap'] is not None:cap=min(cap,bound['cap'])
            original=max(0,oldpoint['model_pv']*hours-reserve)
            project=max(0,point['model_pv']*hours-reserve)
            base_q=min(cap,original*body['base_ratio']);model_q=min(cap,project*body['base_ratio'])
            direction=1 if point['baseline_price']>spread else -1 if point['baseline_price']<spread else 0
            coupled=min(cap,max(0,model_q+direction*project*body['adjustment_ratio']))
            curve=next((r['segments'] for r in d['body'].get('quote_curves',[]) if r['start']==point['start']),[])
            if body['fill_assumption']=='price_taker' and not curve:
                excluded.append({'start':point['start'],'reason':'按价格受理假设须有本时段分段报价'});continue
            rows.append({'start':point['start'],'end':point['end'],'hours':hours,'baseline':base_q,'power_only':model_q,'coupled':coupled,
                         'forecast_day_price':point['baseline_price'],'forecast_rt_price':spread,'cap':cap,'physical_delivery':reserve,'contract_limits':bound['items'],'quote_segments':curve})
        if not rows:raise ValueError('没有完整且可核验的申报前策略区间')
        result={'id':ident('strategy_set'),'created_at':now(),'plan_id':pid,'baseline_plan_id':baseline['id'],'source_id':p['source_id'],'source_hash':source(c,p['source_id'])['content_hash'],'day':p['day'],'cutoff':p['cutoff_at'],
                'baseline_hash':digest(baseline['points']),'project_hash':digest(p['points']),'business_hash':d['content_hash'],'business_snapshot':d,
                'parameters':body,'rows':rows,'excluded':excluded,'currency':d['body']['quote_currency'],'scope':'现行、仅更换功率、加入电价策略；固定成交假设','formal_money':False,'training_started':False}
        result['decision_protocol']='frozen_offer_v3'
        result['generation_qualification']='retrospective_frozen_input_replay' if late else 'frozen_predeclaration_inputs'
        result['content_hash']=digest(result);action(c,actor,KIND,pid,result)
        from .energy_dispatch_search import refresh
        refresh(c,pid,actor,'策略假设冻结')
        remember(c,key,actor,payload,result);return result

def evaluate(path,pid,body,actor,key):
    if set(body)-{'sensitivity_terms'}!={'strategy_id','observed_until','reason'} or not isinstance(body.get('reason'),str) or len(body['reason'].strip())<3:raise ValueError('请固定策略、观察截止与评价依据')
    from .energy_contracts import instant
    observed=instant(body['observed_until']);payload={'operation':REPLAY,'plan_id':pid,'body':body}
    with opened(path,write=True) as c:
        old=command_result(c,key,actor,payload)
        if old:return old
        from .energy_plan_business import _plan
        from .energy_business_calculation import _observations,ledger
        from .energy_business_terms import contract_difference
        from .energy_business_costs import allocate
        p=_plan(c,pid);frozen=next((s for s in history(c,pid) if s['id']==body['strategy_id']),None)
        if not frozen:raise ValueError('策略不属于当前方案')
        same_round(c,pid,frozen['baseline_plan_id'])
        if digest(_plan(c,frozen['baseline_plan_id'])['points'])!=frozen['baseline_hash']:
            raise ValueError('冻结基准与原保存方案不匹配')
        if digest({k:v for k,v in frozen.items() if k!='content_hash'})!=frozen['content_hash'] or frozen['project_hash']!=digest(p['points']):
            raise ValueError('冻结决策与当前方案原值不一致，请核对原版本')
        terms=frozen['parameters'].get('deviation_terms')
        if 'sensitivity_terms' in body:
            if terms is not None or p['mode']=='strict':raise ValueError('不得替换已冻结的扣款条件或改写严格评价')
            terms=body['sensitivity_terms']
            _validate_terms(terms)
        if frozen['source_hash']!=source(c,p['source_id'])['content_hash']:raise ValueError('来源版本改变，不能复用旧策略作为同样本结果')
        if p.get('simulation') and observed>p['simulation']['current_business_time']:raise ValueError('评价观察截止超过本轮已揭示时刻')
        points={r['start']:r for r in p['points']};d=frozen['business_snapshot'];planned={r['start']:r for r in d['body']['rows']};rows=[];excluded=[]
        for r in frozen['rows']:
            values=_observations(c,p,observed,points[r['start']])
            if not values or any(number(values[k]) is None for k in ('power','day_price','rt_price')):
                excluded.append({'start':r['start'],'reason':'缺已结束同目标实绩或价格'});continue
            if values['power']<0:
                excluded.append({'start':r['start'],'reason':'原始功率为负，不能视为零上网电量','raw_power':values['power']});continue
            actual=values['power']*r['hours'];D,R=values['day_price'],values['rt_price']
            contract=contract_difference(d,{**planned.get(r['start'],{}),'delivery_end':r['end']},D,R)
            if contract['amount'] is None:
                excluded.append({'start':r['start'],'reason':'合同价格或分时量缺项'});continue
            from .energy_business_profiles import component
            green=component(d['body'],'green')
            attribute=0.
            if green:
                v=green['values'];q=next((x['quantity'] for x in v.get('green_rows',[]) if x['start']==r['start']),None)
                if number(q) is None or number(v.get('attribute_price')) is None or q>actual:
                    excluded.append({'start':r['start'],'reason':'属性分时量或价格缺项，或超过实际电量'});continue
                from .energy_business_terms import separate_attribute,attribute_volume
                assigned=q
            arms={}
            for arm in ('baseline','power_only','coupled'):
                q=r[arm];ratio=1.
                if frozen['parameters']['fill_assumption']=='price_taker':
                    curve=r['quote_segments'];total=sum(x['quantity'] for x in curve);ratio=sum(x['quantity'] for x in curve if x['price']<=D)/total if total else 0.
                accepted=q*ratio;result=ledger(accepted,actual,D,R)
                if green:
                    attribute=attribute_volume(d,assigned,actual,accepted)*v['attribute_price'] if separate_attribute(d) else 0.
                penalty=deviation_cost(accepted,max(0.,actual-r.get('physical_delivery',0)),D,R,terms)
                arms[arm]={'deviation_cost':penalty,'offered':q,'assumed_cleared':accepted,'gross':result['gross']+contract['amount']+attribute,'day_ahead':result['day_ahead'],'real_time_difference':result['real_time_difference'],'contract_difference':contract['amount'],'green_attribute':attribute}
            rows.append({'start':r['start'],'end':r['end'],'actual_quantity':actual,'day_price':D,'rt_price':R,'arms':arms})
        if not rows:raise ValueError('尚无同实绩同价格的完整共同样本')
        costs=allocate(frozen['parameters']['fee_items'],[r['actual_quantity'] for r in rows])
        if any(x is None for x in costs):raise ValueError('共同样本缺完整费用或费用分配依据')
        for row,cost in zip(rows,costs):
            for arm in row['arms'].values():
                arm.update(cost=cost,net=arm['gross']-cost-(arm['deviation_cost'] or 0.))
        totals={arm:math.fsum(r['arms'][arm]['net'] for r in rows) for arm in ('baseline','power_only','coupled')}
        actual=math.fsum(r['actual_quantity'] for r in rows)
        diff={'power':totals['power_only']-totals['baseline'],'price_strategy':totals['coupled']-totals['power_only'],'total':totals['coupled']-totals['baseline']}
        assert math.isclose(diff['power']+diff['price_strategy'],diff['total'],abs_tol=1e-8)
        breakdown={arm:{k:math.fsum(r['arms'][arm][k] for r in rows) if k!='deviation_cost' or terms else None
                        for k in ('day_ahead','real_time_difference','contract_difference','green_attribute','cost','deviation_cost','gross')}
                   for arm in totals}
        result={'id':ident('strategy_evaluation'),'strategy_id':frozen['id'],'strategy_hash':frozen['content_hash'],'created_at':now(),'observed_until':observed,'currency':frozen['currency'],'count':len(rows),'rows':rows,'excluded':excluded,'totals':totals,'differences':diff,
                'replay_protocol':'paired_public_energy_v2','breakdown':breakdown,'deviation_terms':terms,'sensitivity_only':'sensitivity_terms' in body,
                'generation_qualification':frozen['generation_qualification'],'decision_excluded':frozen['excluded'],
                'fill_assumption':frozen['parameters']['fill_assumption'],'actual_quantity':actual,'per_mwh':{k:v/actual if actual else None for k,v in totals.items()},'formal_money':False,'causal_claim':False,
                'qualification':('事后扣款敏感性测算，' if 'sensitivity_terms' in body else '')+('事后重建，' if frozen['generation_qualification']=='retrospective_frozen_input_replay' else '')+('按研究假设分列偏差扣款，' if terms else '未计偏差扣款，')+'按冻结报量和明确成交假设回放，未形成实际成交或正式净收益','reason':body['reason'].strip()}
        base=totals['baseline']
        result['per_mwh_change']={'difference':diff['total']/actual if actual else None,
            'relative_signed':diff['total']/base if base and actual else None,
            'relative_absolute':diff['total']/abs(base) if base and actual else None}
        result['content_hash']=digest(result);action(c,actor,REPLAY,pid,result);remember(c,key,actor,payload,result);return result

