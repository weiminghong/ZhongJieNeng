"""Explicit versioned research price clauses, with no implicit market rates."""
import json,math
from .energy_store import opened,action,command_result,remember,now,digest
from .energy_business_records import _find

KIND='business_contract_price_clause_v1'


def current(c,rid):
    r=c.execute('SELECT detail FROM energy_action WHERE kind=? AND object_id=? ORDER BY id DESC LIMIT 1',(KIND,rid)).fetchone()
    return json.loads(r['detail']) if r else None


def save(path,sid,rid,body,actor,key):
    allowed={'expected_revision','kind','index','multiplier','offset','floor','cap','price','currency','reason','basis','confirmed'}
    if set(body)-allowed or body.get('confirmed') is not True or body.get('kind') not in ('fixed_difference','indexed_difference'):raise ValueError('请选择并确认固定价或指数浮动差额研究条款')
    for field in ('basis','reason'):
        if not isinstance(body.get(field),str) or not 3<=len(body[field].strip())<=1200:raise ValueError('请填写计价条款依据及保存理由')
    if body.get('currency') not in ('USD','CNY'):raise ValueError('请明确计价币种')
    def num(key,required=False):
        v=body.get(key)
        if v is None and not required:return None
        if type(v) not in (int,float) or not math.isfinite(v):raise ValueError('请明确填写计价数值，缺项不得采用默认参数')
        return v
    rule={'kind':body['kind'],'currency':body['currency']}
    if body['kind']=='fixed_difference':rule['price']=num('price',True)
    else:
        if body.get('index') not in ('day_ahead','real_time'):raise ValueError('请选择同小时日前或实时价格基准')
        rule.update(index=body['index'],multiplier=num('multiplier',True),offset=num('offset',True),floor=num('floor'),cap=num('cap'))
        if rule['floor'] is not None and rule['cap'] is not None and rule['floor']>rule['cap']:raise ValueError('价格下限不能高于上限')
    payload={'operation':KIND,'source_id':sid,'record_id':rid,'body':body}
    with opened(path,write=True) as c:
        prior=command_result(c,key,actor,payload)
        if prior:return prior
        r=_find(c,rid,sid);old=current(c,rid)
        if r['kind']!='contract':raise ValueError('计价条款仅用于所选合同')
        if any('price' in t for t in r.get('annex',{}).get('curve',[])):
            raise ValueError('原生曲线已有分时电价，请补正合同原件，不能另设覆盖价')
        from .energy_business_evidence import state
        if state(c,rid)['state'] in ('void','needs_correction'):raise ValueError('作废或待补正合同不能新增计价条款')
        if body.get('expected_revision')!=(old['revision'] if old else 0):raise ValueError('计价条款版本已变化，请核对当前保存内容')
        if old and old['rule']==rule and old['basis']==body['basis'].strip():raise ValueError('计价内容未变化')
        result={'revision':(old['revision'] if old else 0)+1,'rule':rule,'basis':body['basis'].strip(),'reason':body['reason'].strip(),'at':now(),'research_only':True}
        result['content_hash']=digest(result);action(c,actor,KIND,rid,result)
        from .energy_dispatch_search import contract_changed
        contract_changed(c,r,actor,'计价条款更新')
        remember(c,key,actor,payload,result);return result


def resolve(record,clause,day_price,rt_price,currency):
    if clause:
        r=clause['rule']
        if r['currency']!=currency:return None,'合同计价币种与当前核算不一致'
        if r['kind']=='fixed_difference':return r['price'],None
        index=day_price if r['index']=='day_ahead' else rt_price
        if index is None:return None,'缺同小时合同价格基准'
        price=index*r['multiplier']+r['offset']
        if r['floor'] is not None:price=max(price,r['floor'])
        if r['cap'] is not None:price=min(price,r['cap'])
        return price,None
    if record.get('contract_details',{}).get('price_mode')!='fixed' or record['values'].get('currency')!=currency:return None,'未保存可执行的同币种计价条款'
    price=record['values'].get('price')
    if price is not None and record.get('contract_details',{}).get('price_unit')=='kWh':price*=1000
    return price,None if price is not None else '缺合同价格'
