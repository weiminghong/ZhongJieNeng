"""Append-only declarations of business records, never market execution or settlement."""
import json
from datetime import date, datetime, timedelta
from .energy_store import opened, action, command_result, remember, ident, now, source
from .energy_contracts import instant, finite

ACTION='business_record_saved_v1'
KINDS={'submission':'申报记录','clearing':'出清记录','metering':'计量记录','contract':'合同记录','settlement':'结算记录'}


def _all(c,sid):
    return [{**json.loads(r['detail']),'id':r['object_id'],'created_at':r['at']} for r in c.execute("SELECT object_id,at,detail FROM energy_action WHERE kind=? AND json_extract(detail,'$.source_id')=? ORDER BY id DESC",(ACTION,sid))]


def _find(c,rid,sid):
    row=c.execute('SELECT object_id,at,detail FROM energy_action WHERE kind=? AND object_id=?',(ACTION,rid)).fetchone()
    if not row:raise ValueError('业务记录不存在')
    record={**json.loads(row['detail']),'id':row['object_id'],'created_at':row['at']}
    if record['source_id']!=sid:raise PermissionError('业务记录与当前来源不同')
    return record


def _dto(r,rows):
    return {**r,'kind_name':KINDS[r['kind']],'origin_name':'研究记录' if r['origin']=='research' else '原件声明 · 待核验',
        'superseded_by':next((x['id'] for x in rows if x.get('replaces')==r['id']),None)}


def listing(path,sid,day,page=0,kind='',q=''):
    start=datetime.fromisoformat(date.fromisoformat(day).isoformat()+'T00:00:00+00:00');end=start+timedelta(days=1)
    if page<0 or kind and kind not in KINDS:raise ValueError('请选择有效记录类型和页码')
    with opened(path) as c:
        source(c,sid);rows=_all(c,sid)
        selected=[r for r in rows if (not kind or r['kind']==kind) and datetime.fromisoformat(r['start'])<end and datetime.fromisoformat(r['end'])>start]
        if q:selected=[r for r in selected if q.casefold() in ' '.join([r['object_name'],r['basis'],*r.get('contract_details',{}).values()]).casefold()]
        return {'items':[_dto(r,rows) for r in selected[page*5:page*5+5]],'total':len(selected),'page':page,'page_size':5}


def detail(path,sid,rid,page=0):
    with opened(path) as c:
        from .energy_business_evidence import state
        r=_find(c,rid,sid);rows=_all(c,sid);group=[x for x in rows if x['group_id']==r['group_id']]
        from .energy_contract_pricing import current as pricing
        return {**_dto(r,rows),'check':state(c,rid),'pricing':pricing(c,rid) if r['kind']=='contract' else None,'related':[_dto(x,rows) for x in group[page*5:page*5+5]],'related_total':len(group),'related_page':page}


def capture(c,scope,asof=None):
    rows=_all(c,scope['source_id'])
    if asof:rows=[r for r in rows if r['created_at']<=asof]
    if scope['mode']=='strict':rows=[r for r in rows if r['origin']=='document' and r.get('available_at') and r['created_at']<=scope['observed_until']]
    rows=[r for r in rows if not r.get('available_at') or r['available_at']<=scope['observed_until']]
    if scope.get('simulation_id'):
        linked=set()
        for item in scope.get('_plan_business_snapshot',[]):
            linked.update(x['record']['id'] for x in item['executions'])
            draft=(item['archive'].get('draft') or {}).get('body',{})
            linked.update(draft.get('contract_ids',[]))
            linked.update(draft.get('commitment_ids',[]))
            if draft.get('contract_id'):linked.add(draft['contract_id'])
        rows=[r for r in rows if r['id'] in linked]
    replaced={r['replaces'] for r in rows if r.get('replaces')}
    return [_dto(r,rows) for r in rows if r['id'] not in replaced and r['start']<scope['observed_until'] and r['end']>scope['period_start']
            and (r['kind'] not in ('metering','settlement') or r['end']<=scope['observed_until'])]


def save(path,body,actor,key,actor_name):
    allowed={'source_id','object_name','kind','start','end','origin','basis','values','related_id','replaces','reason','contract_details','available_at','intervals','external','market_scope','annex'}
    if not isinstance(body,dict) or set(body)-allowed:raise ValueError('业务记录包含未登记字段')
    if not isinstance(body.get('source_id'),str) or not body['source_id']:raise ValueError('请选择资料来源')
    if not isinstance(body.get('object_name'),str) or not 2<=len(body['object_name'].strip())<=120:raise ValueError('请填写原件中的业务对象名称')
    if body.get('kind') not in KINDS or body.get('origin') not in ('research','document'):raise ValueError('请选择记录类型及资料性质')
    basis=body.get('basis')
    if not isinstance(basis,str) or not 3<=len(basis.strip())<=1200:raise ValueError('请填写原件位置或业务单号，至少三个字')
    start,end=instant(body.get('start')),instant(body.get('end'))
    available=instant(body['available_at']) if body.get('available_at') else None
    if start>=end:raise ValueError('覆盖结束须晚于开始')
    values=body.get('values')
    if not isinstance(values,dict):raise ValueError('请填写本环节对应数值')
    fields={'submission':{'quantity','price','currency','status'},'clearing':{'quantity','price','currency','stage'},'metering':{'quantity'},'contract':{'quantity','price','currency'},'settlement':{'amount','currency','amount_basis'}}[body['kind']]
    if body['kind']=='metering':fields.add('direction')
    if set(values)-fields:raise ValueError('数值字段与所选业务环节不同')
    clean={}
    for name in ('quantity','price','amount'):
        if name in values and values[name] is not None:
            if isinstance(values[name],bool):raise ValueError('请填写有效数值')
            value=finite(values[name])
            if value is None:raise ValueError('数值不可缺失或无效')
            clean[name]=value
    if body['kind'] in ('submission','clearing','metering') and 'quantity' not in clean:raise ValueError('请填写电量，真实零值可保留')
    if 'direction' in values:
        if values['direction'] not in ('import','export'):raise ValueError('计量方向须为正向上网或反向购电')
        clean['direction']=values['direction']
    if clean.get('quantity',0)<0:
        if clean.get('direction')!='import' or not body.get('external'):
            raise ValueError('负电量须为明确反向计量并登记原件版次，冲正请另存补正后电量')
    elif clean.get('direction')=='import' and clean['quantity']>0:raise ValueError('反向计量请保留原件负号')
    if body['kind']=='submission' and values.get('status') is not None:
        if values['status'] not in ('submitted','accepted','rejected','cancelled'):raise ValueError('请按外部原件选择申报送出、受理、拒绝或撤销状态')
        clean['status']=values['status']
    if body['kind']=='clearing':
        if values.get('stage') not in ('day_ahead','real_time') or 'price' not in clean:raise ValueError('请选择日前或实时出清，并填写出清价格')
        clean['stage']=values['stage']
    if body['kind']=='settlement':
        if 'amount' not in clean or values.get('amount_basis') not in ('gross','net','unspecified'):raise ValueError('请填写账单金额及原件金额口径')
        clean['amount_basis']=values['amount_basis']
    if 'price' in clean or 'amount' in clean:
        if values.get('currency') not in ('USD','CNY'):raise ValueError('请明确选择原件币种')
        clean['currency']=values['currency']
    details=body.get('contract_details')
    if details is not None:
        if body['kind']!='contract' or not isinstance(details,dict) or set(details)-{'name','number','counterparty','price_mode','price_basis','rights_holder','allocation_basis','quantity_unit','price_unit','contract_type','delivery_point','settlement_cycle','payment_terms','deviation_terms','termination_terms','clause_reference','external_status','attribute_pricing'}:raise ValueError('合同字段与记录类型不一致')
        if any(not isinstance(v,str) or len(v)>1200 for v in details.values()):raise ValueError('请填写有效合同文字')
        if details.get('attribute_pricing','') not in ('','included','separate','bundled'):raise ValueError('请明确合同价是否已经包含绿电属性')
        if details.get('price_mode','') not in ('','fixed','indexed','undisclosed'):raise ValueError('请选择合同价格方式')
        if details.get('quantity_unit','MWh') not in ('MWh','kWh') or details.get('price_unit','MWh') not in ('MWh','kWh'):raise ValueError('请选择合同原件单位')
        details={k:v.strip() for k,v in details.items() if v.strip()} or None
    from .energy_business_evidence import intervals
    if body.get('annex') is not None:
        from .energy_delivery_contract import validate
        if 'currency' in values:clean['currency']=values['currency']
        annex=validate(body,start,end,clean,details)
    else:annex=None
    granular=intervals(body,clean,start,end)
    payload={'operation':ACTION,'body':body}
    with opened(path,write=True) as c:
        prior=command_result(c,key,actor,payload)
        if prior:return prior
        source(c,body.get('source_id'));rows=_all(c,body['source_id']);previous=None
        if body.get('replaces'):
            previous=_find(c,body['replaces'],body['source_id'])
            if any(x.get('replaces')==previous['id'] for x in rows):raise ValueError('该记录已有补充版本，请先查看最新记录')
            if previous['kind']!=body['kind']:raise ValueError('补充版本须保留原业务环节')
            if body['kind']=='contract':
                from .energy_contract_ledger import root_id,occupied
                cid=root_id(c,previous);used=sum(r['quantity'] for r in occupied(c,body['source_id']) if r['root_id']==cid)
                if used and 'quantity' not in clean:raise ValueError('合同已有占用或履约量，不能删除总量来绕过余额校验')
                limit=clean.get('quantity')
                if limit is not None:limit/=1000 if (details or {}).get('quantity_unit')=='kWh' else 1
                if limit is not None and limit<used-1e-8:raise ValueError('修订合同总量低于跨方案占用与履约量，请先处理占用影响')
            if not isinstance(body.get('reason'),str) or not 3<=len(body['reason'].strip())<=1200:raise ValueError('补充记录请说明修改理由，至少三个字')
            if all(previous[k]==v for k,v in {'start':start,'end':end,'origin':body['origin'],'basis':basis.strip(),'values':clean}.items()) and previous.get('contract_details')==details and previous.get('available_at')==available and previous.get('intervals',[])==granular and previous.get('annex')==annex and previous.get('external')==body.get('external') and previous.get('market_scope')==body.get('market_scope'):raise ValueError('记录内容未变化，无需新增版本')
        external=body.get('external')
        if external is not None:
            if not isinstance(external,dict) or set(external)!={'institution','document_number','line_number','revision'} or any(not isinstance(v,str) or not 1<=len(v.strip())<=160 for v in external.values()):raise ValueError('外部凭据须明确机构、单号、行号和原件版次')
            from .energy_execution_lines import line_key
            external={k:v.strip() for k,v in external.items()}
            matches=[x for x in rows if x['kind']==body['kind'] and x.get('external')
                     and line_key(x['external'])==line_key(external)]
            if any(r['external']['revision'].strip()==external['revision'] for r in matches):
                raise ValueError('相同外部凭据已登记，请选择原记录或补充版本')
            if matches and (not previous or matches[0]['id']!=previous['id']):
                raise ValueError('该单据行已登记，请从最新版本补正，独立分笔须填写不同的行号')
        if previous and previous.get('external') and (not external or line_key(previous['external'])!=line_key(external)):
            raise ValueError('补正须保留原机构、单号和行号，并提供新版次')
        related=_find(c,body['related_id'],body['source_id']) if body.get('related_id') else None
        if (previous or related) and (previous or related)['object_name']!=body['object_name'].strip():raise ValueError('接续或补充记录须属于同一业务对象')
        oid=ident('business_record')
        record={'source_id':body['source_id'],'object_name':body['object_name'].strip(),'kind':body['kind'],'start':start,'end':end,'origin':body['origin'],'basis':basis.strip(),'values':clean,
            'group_id':previous['group_id'] if previous else related['group_id'] if related else oid,
            'related_id':previous.get('related_id') if previous else related['id'] if related else None,
            'replaces':previous['id'] if previous else None,'version':previous['version']+1 if previous else 1,
            'reason':body.get('reason','').strip(),'operator_name':actor_name,'verification':'unverified','market_submission_performed':False,'settlement_calculated':False}
        if annex:
            for item in rows:
                if (item.get('annex',{}).get('confirmation')==annex['confirmation']
                        and (not previous or item['group_id']!=previous['group_id'])):
                    raise ValueError('成交确认单已登记，请在原合同上补正')
            record['annex']=annex
        if details is not None:record['contract_details']=details
        if external is not None:record['external']=external
        market_scope=body.get('market_scope')
        if market_scope is not None:
            if not isinstance(market_scope,dict) or set(market_scope)!={'market','trading_unit','node','product'} or any(not isinstance(v,str) or not 1<=len(v.strip())<=160 for v in market_scope.values()):raise ValueError('请完整登记原件市场、交易单元、节点和产品')
            record['market_scope']=market_scope
        if available:record['available_at']=available
        if granular:record['intervals']=granular
        action(c,actor,ACTION,oid,record)
        if previous and record['kind']=='contract':
            from .energy_dispatch_search import contract_changed
            contract_changed(c,{**record,'id':oid},actor,'合同原件补正')
        result={'id':oid,'message':'记录已保存；原件声明待核验，未执行市场申报或收益核算'}
        remember(c,key,actor,payload,result);return result
