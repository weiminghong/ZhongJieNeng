"""Versioned business drafts bound to saved predictions, contracts and receipts."""
import json
from datetime import datetime
from .energy_store import opened,action,command_result,remember,ident,now,digest,encoded
from .energy_contracts import finite,instant
from .energy_business_records import _find

DRAFT='plan_business_draft_v1'
ARCHIVE='plan_business_archive_v1'
LINK='plan_business_execution_v1'
_UNSET=object()

def _last(c,kind,pid):
    r=c.execute('SELECT id,at,detail FROM energy_action WHERE kind=? AND object_id=? ORDER BY id DESC LIMIT 1',(kind,pid)).fetchone()
    return {**json.loads(r['detail']),'event_id':r['id'],'at':r['at']} if r else None

def _plan(c,pid):
    from .energy_workflow import plan_detail
    return plan_detail(c,pid)

def _number(v,nonnegative=False):
    if isinstance(v,bool):raise ValueError('请填写有效数值')
    n=finite(v)
    if n is None or nonnegative and n<0:raise ValueError('请填写有效非负电量' if nonnegative else '请填写有效数值')
    return n

def _site_binding(c,p):
    sid=(p.get('simulation') or {}).get('id')
    if not sid:return None
    row=c.execute('SELECT b.* FROM energy_site_cycle t JOIN energy_site_source_binding b ON b.id=t.source_binding_id WHERE t.session_id=?',(sid,)).fetchone()
    if not row:return None
    from .energy_site_bindings import _site
    site=_site(c,row['site_id'],row['archive_version'])
    return {'site_id':row['site_id'],'archive_version':row['archive_version'],'source_binding_id':row['id'],'source_id':row['source_id'],'session_id':sid,'site_name':site['name'],'purpose':row['purpose']}

def _content(p,body,contract,binding=None):
    return digest({'source_id':p['source_id'],'bundle_id':p['bundle_id'],'points':p['points'],'body':body,'contract':contract,'site_binding':binding})

def _links(c,pid):
    result={}
    for row in c.execute('SELECT id,at,detail FROM energy_action WHERE kind=? AND object_id=? ORDER BY id',(LINK,pid)):
        d=json.loads(row['detail']);record=d['record'];root=record
        while root.get('replaces'):root=_find(c,root['replaces'],record['source_id'])
        result[root['id']]={**d,'event_id':row['id'],'at':row['at']}
    return list(result.values())

def risks(p,body,contract):
    result=[]
    if not contract:result.append('尚未关联合同，合同覆盖和权益未核对')
    elif contract.get('verification')!='verified':result.append('合同为登记声明，原件与主体待核验')
    if not body['average_power_assumption']:result.append('未采用平均功率假设，不估算电量')
    if contract and any(not contract.get('contract_details',{}).get(k) for k in ('name','counterparty','price_mode')):result.append('合同名称、对手方或价格方式尚有缺项')
    points={x['start']:x for x in p['points']}
    for row in body['rows']:
        if row.get('entitled_quantity') is None:result.append(row['start'][11:16]+' UTC：权益内可参与量未核对')
        elif row.get('quantity') is not None and row['quantity']>row['entitled_quantity']:result.append(row['start'][11:16]+' UTC：计划申报量高于登记权益内量')
        q=points[row['start']];hours=(datetime.fromisoformat(q['end'])-datetime.fromisoformat(q['start'])).total_seconds()/3600
        if row.get('quantity') is not None and body['average_power_assumption'] and q['pv'] is not None and row['quantity']>q['pv']*hours:result.append(row['start'][11:16]+' UTC：计划申报量高于采用功率估算电量')
        if contract and row.get('contract_quantity') is None:result.append(row['start'][11:16]+' UTC：合同分时覆盖量未登记')
    if not any(x.get('quantity') is not None for x in body['rows']):result.append('计划申报电量尚未填写')
    if not any(x.get('price') is not None for x in body['rows']):result.append('计划报价尚未填写')
    currency=(contract or {}).get('values',{}).get('currency')
    if currency and body['quote_currency'] and currency!=body['quote_currency']:result.append('合同与计划报价币种不同，未进行金额比较')
    return result

def current(c,pid,draft_id=None):
    p=_plan(c,pid);draft=_last(c,DRAFT,pid);archived=_last(c,ARCHIVE,pid)
    if archived:draft=archived['draft']
    latest_draft=draft
    versions=[json.loads(r['detail']) for r in c.execute('SELECT detail FROM energy_action WHERE kind=? AND object_id=? ORDER BY id DESC',(DRAFT,pid))]
    if draft_id:
        draft=next((d for d in versions if d['id']==draft_id),None)
        if not draft:raise ValueError('此业务版本不属于所选方案')
    latest=c.execute('SELECT max(version) FROM energy_plan WHERE family_id=?',(p['family_id'],)).fetchone()[0]
    return {'plan_id':pid,'plan_version':p['version'],'draft':draft,'archive':archived,'executions':_links(c,pid),
        'site_binding':draft.get('site_binding') if draft else _site_binding(c,p),
        'editable':not p['archive'] and latest==p['version'] and not p['analysis'].get('material_excluded') and (not draft_id or draft['id']==latest_draft['id']),
        'versions':[{k:d[k] for k in ('id','revision','created_at','reason')} for d in versions],
        'analysis_current':not draft or p['analysis'].get('business_hash')==draft['content_hash'],
        'risks':risks(p,draft['body'],draft['contract']) if draft else [],'formal_settlement':False}

def save(path,pid,body,actor,key):
    allowed={'expected_revision','object_name','contract_id','quote_currency','average_power_assumption','rows','reason'}
    if not isinstance(body,dict) or set(body)-allowed:raise ValueError('业务草案含未登记字段')
    if not isinstance(body.get('reason'),str) or not isinstance(body.get('object_name'),str):raise ValueError('请填写有效业务对象和保存理由')
    why=body['reason'].strip()
    if not 3<=len(why)<=1200:raise ValueError('请填写保存业务草案的理由')
    name=body.get('object_name','').strip()
    if not 2<=len(name)<=120:raise ValueError('请填写业务对象名称')
    if type(body.get('average_power_assumption')) is not bool:raise ValueError('请明确电量估算假设')
    if body.get('quote_currency','') not in ('','USD','CNY'):raise ValueError('请选择计划报价币种')
    payload={'operation':DRAFT,'plan_id':pid,'body':body}
    with opened(path,write=True) as c:
        prior=command_result(c,key,actor,payload)
        if prior:return prior
        state=current(c,pid);p=_plan(c,pid);previous=state['draft']
        if not state['editable']:raise ValueError('此方案已归档或已有后续版本，业务资料只读')
        revision=previous['revision'] if previous else 0
        if type(body.get('expected_revision')) is not int or body['expected_revision']!=revision:raise ValueError('业务草案版本已变化，请核对当前保存版')
        if previous and previous['body']['object_name']!=name:raise ValueError('请保留本方案业务对象，选择同对象合同')
        contract=_find(c,body['contract_id'],p['source_id']) if body.get('contract_id') else None
        if contract:
            if contract['kind']!='contract' or contract['object_name']!=name:raise ValueError('合同须与当前业务对象及来源一致')
            if not contract['start']<p['coverage_end'] or not contract['end']>p['coverage_start']:raise ValueError('合同有效期与方案无重叠')
            if p['mode']=='strict' and (contract['origin']!='document' or contract['created_at']>p['cutoff_at']):raise ValueError('严格截止不能引用事后登记或研究合同')
        rows=body.get('rows')
        if not isinstance(rows,list) or len(rows)>len(p['points']):raise ValueError('分时草案范围无效')
        points={x['start']:x for x in p['points']};clean=[];seen=set()
        old_rows={x['start']:x for x in previous['body']['rows']} if previous else {}
        for row in rows:
            if not isinstance(row,dict) or set(row)-{'start','quantity','price','contract_quantity','entitled_quantity','reason'}:raise ValueError('分时草案含无效字段')
            start=instant(row.get('start'))
            if start not in points or start in seen:raise ValueError('请选择本方案内不重复的原生时段')
            if not isinstance(row.get('reason',''),str):raise ValueError('请填写有效分时依据')
            seen.add(start);item={'start':start,'reason':row.get('reason','').strip()}
            for field in ('quantity','price','contract_quantity','entitled_quantity'):
                if row.get(field) is not None:item[field]=_number(row[field],field!='price')
            if len(item)==2:continue
            if not 3<=len(item['reason'])<=1200:raise ValueError('填写申报或合同分解数值时须说明依据')
            if 'price' in item and not body.get('quote_currency'):raise ValueError('请明确计划报价币种')
            if contract and not contract['start']<=start<contract['end']:raise ValueError('合同分解时段超出合同有效期')
            if p.get('simulation') and start<p['simulation']['current_business_time'] and item!=old_rows.get(start):raise ValueError('日内业务草案只能修改未来允许时段')
            clean.append(item)
        normalized={'object_name':name,'contract_id':contract['id'] if contract else None,'quote_currency':body.get('quote_currency',''),'average_power_assumption':body['average_power_assumption'],'rows':sorted(clean,key=lambda x:x['start'])}
        binding=_site_binding(c,p);content=_content(p,normalized,contract,binding)
        if previous and previous['content_hash']==content:raise ValueError('业务内容未变化，无需新增版本')
        draft={'id':ident('business_draft'),'revision':revision+1,'body':normalized,'contract':contract,'site_binding':binding,'content_hash':content,'reason':why,'created_at':now()}
        action(c,actor,DRAFT,pid,draft);result={'plan_id':pid,'revision':draft['revision'],'message':'业务草案已保存，量价原值保持原样'}
        remember(c,key,actor,payload,result);return result

def require_archive(c,p,body):
    state=current(c,p['id']);d=state['draft']
    if not d:return None
    if body.get('business_draft_id')!=d['id'] or body.get('business_confirmed') is not True:raise ValueError('请核对并确认当前业务草案版本')
    if p['analysis'].get('mode')=='llm_assisted' and not state['analysis_current']:raise ValueError('合同或申报草案已改变，请重新研判后审核')
    return d

def archived(c,pid,draft,actor,reason):
    if draft:action(c,actor,ARCHIVE,pid,{'draft':draft,'confirmed_at':now(),'reason':reason})

def inherit(c,old_pid,new_pid,actor,expected=_UNSET):
    d=_last(c,DRAFT,old_pid)
    if expected is not _UNSET and (d or {}).get('content_hash')!=expected:raise ValueError('业务条件在研判期间变化，结果未贴到其他草案')
    if not d:return
    p=_plan(c,new_pid);copy={k:v for k,v in d.items() if k not in ('event_id','at')}
    copy.update(id=ident('business_draft'),revision=1,created_at=now(),inherited_from=d['id'],content_hash=_content(p,d['body'],d['contract'],d.get('site_binding')))
    action(c,actor,DRAFT,new_pid,copy)

def link(path,pid,body,actor,key):
    if set(body)-{'record_id','business_draft_id'}:raise ValueError('执行关联含无效字段')
    payload={'operation':LINK,'plan_id':pid,'body':body}
    with opened(path,write=True) as c:
        prior=command_result(c,key,actor,payload)
        if prior:return prior
        state=current(c,pid);p=_plan(c,pid)
        if not state['archive'] or body.get('business_draft_id')!=state['draft']['id']:raise ValueError('请先审核归档对应业务方案')
        record=_find(c,body.get('record_id'),p['source_id'])
        if record['kind']=='contract' or record['object_name']!=state['draft']['body']['object_name']:raise ValueError('请选择同一业务对象的执行记录')
        if not record['start']<p['coverage_end'] or not record['end']>p['coverage_start']:raise ValueError('执行记录与方案时段无重叠')
        if any(x['record']['id']==record['id'] for x in state['executions']):raise ValueError('此执行版本已关联')
        action(c,actor,LINK,pid,{'business_draft_id':state['draft']['id'],'record':record});result={'plan_id':pid,'message':'执行原件版本已关联，归档方案原值未修改'}
        remember(c,key,actor,payload,result);return result

def capture(c,scope):
    result=[]
    rows=c.execute('SELECT a.object_id,a.at,p.source_id,p.day,p.mode FROM energy_action a JOIN energy_plan p ON p.id=a.object_id WHERE a.kind=? AND p.source_id=? AND p.mode=? AND p.day>=? AND p.day<? ORDER BY a.id',(ARCHIVE,scope['source_id'],scope['mode'],scope['period_start'][:10],scope['period_end'][:10])).fetchall()
    for row in rows:
        p=_plan(c,row['object_id'])
        if scope.get('simulation_id') and (p.get('simulation') or {}).get('id')!=scope['simulation_id']:continue
        a=_last(c,ARCHIVE,p['id'])
        if scope['mode']=='strict' and a['at']>scope['observed_until']:continue
        links=[x for x in _links(c,p['id']) if x['record']['start']<scope['observed_until'] and (scope['mode']!='strict' or x['at']<=scope['observed_until'])]
        result.append({'plan_id':p['id'],'plan_version':p['version'],'points':p['points'],'archive':a,'executions':links})
    return result

def verify_capture(c,items):
    for item in items:
        if item['archive']!=_last(c,ARCHIVE,item['plan_id']):raise ValueError('业务归档版本无法核验')
        if item['points']!=_plan(c,item['plan_id'])['points']:raise ValueError('业务方案的原量价版本无法核验')
        for link in item['executions']:
            row=c.execute('SELECT detail FROM energy_action WHERE id=? AND kind=? AND object_id=?',(link['event_id'],LINK,item['plan_id'])).fetchone()
            if not row or any(json.loads(row['detail']).get(k)!=v for k,v in link.items() if k not in ('event_id','at')):raise ValueError('执行关联原版本无法核验')
            original=_find(c,link['record']['id'],item['archive']['draft']['contract']['source_id'] if item['archive']['draft']['contract'] else _plan(c,item['plan_id'])['source_id'])
            if original!=link['record']:raise ValueError('执行原件保存值已改变')

def grounding(d):
    if not d:return ''
    body=d['body'];contract=d['contract'];parts=['业务草案第'+str(d['revision'])+'版；对象：'+body['object_name'],'电量估算假设：'+('采用值作为区间平均功率' if body['average_power_assumption'] else '未采用')]
    if contract:
        names={'name':'合同名称','number':'合同编号','counterparty':'对手方','price_mode':'价格方式','price_basis':'计价基准','rights_holder':'电量归属','allocation_basis':'分配依据','quantity_unit':'电量单位','price_unit':'计价单位'}
        modes={'fixed':'固定价','indexed':'基准浮动','undisclosed':'原件待补'}
        parts.append('合同原件声明：'+contract['basis']+'；'+'；'.join(names[k]+'：'+modes.get(v,v) for k,v in contract.get('contract_details',{}).items() if k in names))
        parts.append('合同电量：'+str(contract['values'].get('quantity','未填'))+'；合同价格：'+str(contract['values'].get('price','未填'))+' '+contract['values'].get('currency','币种未填'))
    for row in body['rows']:parts.append(row['start'][11:16]+' UTC；计划电量 '+str(row.get('quantity','未填'))+' MWh；计划报价 '+str(row.get('price','未填'))+' '+body['quote_currency']+'/MWh；合同分解 '+str(row.get('contract_quantity','未填'))+' MWh；依据 '+row['reason'])
    return '。'.join(parts)+'。这是已保存的研究草案及未核验声明，不是已申报或已结算。'
