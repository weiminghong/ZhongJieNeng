"""Explicit non-probabilistic quantity/price stress on a saved ledger."""
import math,json
from .energy_store import opened,action,command_result,remember,ident,now,digest
from .energy_business_calculation import ledger
from .energy_business_terms import contract_difference
from .energy_business_costs import allocate
KIND='business_stress_scenario_v1'

def save(path,pid,body,actor,key):
    if set(body)-{'calculation_id','name','energy_delta','price_delta','reason'}:raise ValueError('压力情景含未登记输入')
    for k in ('name','reason'):
        if not isinstance(body.get(k),str) or not 3<=len(body[k].strip())<=1200:raise ValueError('请明确情景名称、假设和用途')
    for k in ('energy_delta','price_delta'):
        if type(body.get(k)) not in (int,float) or not math.isfinite(body[k]):raise ValueError('情景电量和价格差量须明确填写，不设默认幅度')
    payload={'operation':KIND,'plan_id':pid,'body':body}
    with opened(path,write=True) as c:
        old=command_result(c,key,actor,payload)
        if old:return old
        from .energy_plan_business import _plan,current
        from .energy_business_calculation import saved
        p=_plan(c,pid);state=current(c,pid);d=state['draft'];base=next((r for r in saved(c,pid) if r['id']==body.get('calculation_id')),None)
        if not d or not base or base['business_hash']!=d['content_hash']:raise ValueError('请固定当前业务草案的保存核算，不跨版本取数')
        planned={r['start']:r for r in d['body']['rows']};rows=[]
        for original in base['rows']:
            x=original['inputs'];energy=x['target_quantity']+body['energy_delta'] if x['target_quantity'] is not None else None
            price=x['rt_price']+body['price_delta'] if x['rt_price'] is not None else None
            if energy is not None and energy<0:raise ValueError('情景造成负目标电量，请重新选择有依据的范围')
            terms=contract_difference(d,planned.get(original['start'],{}),x['day_price'],price)
            result=ledger(x['quantity'],energy,x['day_price'],price)
            green=original['outputs'].get('green_attribute',0)
            if x.get('green_attribute') and (energy is None or x['green_attribute']['quantity'] is None or x['green_attribute']['quantity']>energy):green=None
            gross=result['gross']+terms['amount']+green if result['gross'] is not None and terms['amount'] is not None and green is not None else None
            rows.append({'start':original['start'],'end':original['end'],'energy':energy,'price':price,'gross':gross,'baseline_gross':original['outputs']['gross']})
        costs=allocate(base['parameters'].get('fee_items'),[r['energy'] for r in rows])
        for r,cost,original in zip(rows,costs,base['rows']):r.update(cost=cost,net_reference=r['gross']-cost if r['gross'] is not None and cost is not None else None,baseline_net=original['outputs']['net_reference'])
        matched=[r for r in rows if r['gross'] is not None and r['baseline_gross'] is not None]
        net=[r for r in matched if r['net_reference'] is not None and r['baseline_net'] is not None]
        result={'id':ident('stress_scenario'),'created_at':now(),'currency':base['currency'],'name':body['name'].strip(),'reason':body['reason'].strip(),'calculation_id':base['id'],'calculation_hash':base['content_hash'],
                'parameters':{'energy_delta':body['energy_delta'],'price_delta':body['price_delta']},'rows':rows,'matched':len(matched),'expected':len(rows),
                'gross_difference':sum(r['gross']-r['baseline_gross'] for r in matched) if matched else None,
                'net_difference':sum(r['net_reference']-r['baseline_net'] for r in net) if net and len(net)==len(rows) else None,
                'probability':None,'joint_calibration_claimed':False,'formal_money':False,'scope':'显式压力假设，不是模型联合概率预测或实际损益'}
        result['content_hash']=digest(result);action(c,actor,KIND,pid,result);remember(c,key,actor,payload,result);return result

def history(c,pid):return [json.loads(r['detail']) for r in c.execute('SELECT detail FROM energy_action WHERE kind=? AND object_id=? ORDER BY id DESC',(KIND,pid))]
