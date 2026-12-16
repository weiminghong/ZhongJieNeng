"""Versioned business drafts bound to saved predictions, contracts and receipts."""
import json
from datetime import datetime
from .energy_store import opened,action,command_result,remember,ident,now,digest,encoded
from .energy_contracts import finite,instant
from .energy_business_records import _find

DRAFT='plan_business_draft_v1'
ARCHIVE='plan_business_archive_v1'
LINK='plan_business_execution_v1'
EXECUTION_SCOPE='plan_execution_scope_v1'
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
    if any(x['record'].get('annex') for x in body.get('contracts',[])):
        from .energy_delivery_contract import limits
        body['trade_limits']=limits(p,{'body':body})
    return digest({'source_id':p['source_id'],'bundle_id':p['bundle_id'],'points':p['points'],'body':body,'contract':contract,'site_binding':binding})

def _links(c,pid,boundary=None):
    result={}
    for row in c.execute('SELECT id,at,detail FROM energy_action WHERE kind=? AND object_id=? AND id<=? ORDER BY id',(LINK,pid,boundary if boundary is not None else 2**63-1)):
        d=json.loads(row['detail']);record=d['record'];root=record
        while root.get('replaces'):root=_find(c,root['replaces'],record['source_id'])
        result[root['id']]={**d,'event_id':row['id'],'at':row['at']}
    return list(result.values())


def _review_stale(c,p,draft,review,boundary=None,*,check_eligibility=True):
    from .energy_business_calculation import saved
    boundary=boundary if boundary is not None else 2**63-1
    from .energy_business_evidence import eligible_execution
    links=_links(c,p['id'],boundary)
    if check_eligibility and len(eligible_execution(c,links,review['observed_until'],p['mode'],boundary))!=len(links):return True
    linked_hash=digest(links)
    matching=next((r for r in saved(c,p['id'],boundary) if r['phase']=='execution' and r.get('intent','current')=='current'
                   and r.get('business_hash')==(draft or {}).get('content_hash') and r['observed_until']==review['observed_until'] and r.get('execution_record_hash')==linked_hash),None)
    return review['record_hash']!=linked_hash or review.get('adopted_starts')!=_adopted_starts(c,p,boundary) or review.get('calculation_id')!=(matching['id'] if matching else None)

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
    from .energy_trading_qualification import view as declaration
    execution=_execution_scope(c,p)
    from .energy_business_calculation import saved as saved_calculations
    calculations=saved_calculations(c,pid)
    compatible=[x for x in calculations if draft and x['business_hash']==draft['content_hash'] and x.get('intent','current')=='current']
    expected=next((x for x in compatible if x['phase']=='expected'),None)
    from .energy_execution_reconciliation import latest as latest_reconciliation
    from .energy_business_scope import scope
    from .energy_contract_ledger import portfolio
    review=latest_reconciliation(c,pid)
    if review:
        review={**review,'stale':_review_stale(c,p,draft,review)}
    from .energy_delivery_contract import limits
    from .energy_performance import view as performance
    from .energy_business_basis import issues as basis_issues
    from .energy_adoption_scope import preview,incumbents
    existing=incumbents(c,p)
    live=True
    if p.get('simulation'):
        from .energy_simulation import latest_session
        selected=latest_session(c,p['source_id'])
        live=bool(selected and selected['id']==p['simulation']['id'] and (p['simulation'].get('wall_clock') or {}).get('is_current_cycle') is not False and p['simulation']['current_business_time']<p['coverage_end'])
    return {'declaration':declaration(p,draft),'trade_limits':limits(p,draft),'performance':performance(c,p,draft,review),
        'adoption_previews':{s:preview(p,draft,s,existing) for s in ('revised_only','with_retained','day_ahead')},'basis_issues':basis_issues(p,draft),'plan_id':pid,'plan_version':p['version'],'draft':draft,'archive':archived,'executions':_links(c,pid),'adopted':bool(p['archive']),'execution_object_name':draft['body']['object_name'] if draft else execution['object_name'],
        'scope':scope(c,p,draft),'contract_portfolio':portfolio(c,p,draft),'calculation':compatible[0] if compatible else None,'expected_calculation':expected,'reconciliation':review,'calculation_versions':[{k:x[k] for k in ('id','created_at','phase','business_draft_id')} for x in calculations],
        'site_binding':draft.get('site_binding') if draft else _site_binding(c,p),
        'editable':live and not p['archive'] and latest==p['version'] and not p['analysis'].get('material_excluded') and (not draft_id or draft['id']==latest_draft['id']),
        'versions':[{k:d[k] for k in ('id','revision','created_at','reason')} for d in versions],
        'analysis_current':not draft or p['analysis'].get('business_hash')==draft['content_hash'] and (not expected or p['analysis'].get('calculation_input_hash')==expected.get('input_hash')),
        'risks':risks(p,draft['body'],draft['contract']) if draft else [],'formal_settlement':False}

def save(path,pid,body,actor,key):
    allowed={'expected_revision','object_name','contract_id','contract_ids','commitment_ids','quote_currency','average_power_assumption','rows','reason','fill_from_plan','apply_limits'}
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
        from .energy_trade_scope import guard_legacy
        guard_legacy(c,pid)
        state=current(c,pid);p=_plan(c,pid);previous=state['draft']
        if not state['editable']:raise ValueError('此方案已归档或已有后续版本，业务资料只读')
        revision=previous['revision'] if previous else 0
        if type(body.get('expected_revision')) is not int or body['expected_revision']!=revision:raise ValueError('业务草案版本已变化，请核对当前保存版')
        if previous and previous['body']['object_name']!=name:raise ValueError('请保留本方案业务对象，选择同对象合同')
        from .energy_business_terms import selection,allocations
        contracts,commitments=selection(c,p,body,name)
        contract=contracts[0]['record'] if contracts else None
        if 'apply_limits' in body and type(body['apply_limits']) is not bool:raise ValueError('请明确是否采用合同报量边界')
        if body.get('apply_limits') and (p['purpose']!='day_ahead' or not any(x['record'].get('annex') for x in contracts)):
            raise ValueError('仅日前合同曲线可以生成受限报量')
        if contract:
            if contract['kind']!='contract' or contract['object_name']!=name:raise ValueError('合同须与当前业务对象及来源一致')
            if not contract['start']<p['coverage_end'] or not contract['end']>p['coverage_start']:raise ValueError('合同有效期与方案无重叠')
            if p['mode']=='strict' and (contract['origin']!='document' or contract['created_at']>p['cutoff_at']):raise ValueError('严格截止不能引用事后登记或研究合同')
        rows=body.get('rows')
        if body.get('fill_from_plan') is not None:
            if body['fill_from_plan']!='adopted_power_and_price' or body['average_power_assumption'] is not True or body.get('quote_currency')!='USD':
                raise ValueError('从所选方案取数须明确平均功率假设及美元报价口径')
            if rows:raise ValueError('从方案取数不能同时夹带人工分时数值，请保存后另行修改')
            rows=[]
            for point in p['points']:
                if p.get('simulation') and point['start']<=p['simulation']['current_business_time']:
                    rows.extend(r for r in (previous or {}).get('body',{}).get('rows',[]) if r['start']==point['start'])
                    continue
                hours=(datetime.fromisoformat(point['end'])-datetime.fromisoformat(point['start'])).total_seconds()/3600
                item={'start':point['start'],'reason':'所选方案采用值；明确区间平均功率假设'}
                old=next((r for r in previous['body']['rows'] if r['start']==point['start']),{}) if previous else {}
                for field in ('contract_quantity','contract_allocations','entitled_quantity'):
                    if field in old:item[field]=old[field]
                if point.get('pv') is not None:item['quantity']=point['pv']*hours
                if point.get('price') is not None:item['price']=point['price']
                rows.append(item)
        if not isinstance(rows,list) or len(rows)>len(p['points']):raise ValueError('分时草案范围无效')
        points={x['start']:x for x in p['points']};clean=[];seen=set()
        old_rows={x['start']:x for x in previous['body']['rows']} if previous else {}
        if p.get('simulation') and any(start<=p['simulation']['current_business_time'] and not any(instant(r.get('start'))==start for r in rows) for start in old_rows):
            raise ValueError('过去时段的业务草案不能删除，请保留原保存行')
        for row in rows:
            if not isinstance(row,dict) or set(row)-{'start','quantity','price','contract_quantity','contract_allocations','entitled_quantity','reason'}:raise ValueError('分时草案含无效字段')
            start=instant(row.get('start'))
            if start not in points or start in seen:raise ValueError('请选择本方案内不重复的原生时段')
            if not isinstance(row.get('reason',''),str):raise ValueError('请填写有效分时依据')
            seen.add(start);item={'start':start,'reason':row.get('reason','').strip()}
            for field in ('quantity','price','contract_quantity','entitled_quantity'):
                if row.get(field) is not None:item[field]=_number(row[field],field!='price')
            from .energy_delivery_contract import bind
            row=bind(p,contracts,row,start,points[start]['end'],body.get('quote_currency'))
            split=allocations(row,contracts,start,points[start]['end'])
            if split is not None:
                item['contract_allocations']=split
                total=sum(x['quantity'] for x in split)
                if 'contract_quantity' in item and abs(item['contract_quantity']-total)>1e-8:raise ValueError('合同分解合计与总合同量不一致')
                item['contract_quantity']=total
            if len(contracts)>1 and item.get('contract_quantity') is not None and split is None:raise ValueError('多个合同须逐项分解，不能只填总合同量')
            if body.get('apply_limits') and (not p.get('simulation') or start>p['simulation']['current_business_time']):
                from .energy_delivery_contract import boundary
                bound=boundary({**(previous or {}).get('body',{}),'contracts':contracts},item,points[start])
                if bound['items']:
                    if bound['cap'] is None or item.get('quantity') is None:raise ValueError('请先明确计划电量和可售权益')
                    item['quantity']=min(item['quantity'],bound['cap'])
                    if item.get('price') is not None:
                        if bound['floor'] is not None:item['price']=max(item['price'],bound['floor'])
                        if bound['ceiling'] is not None:item['price']=min(item['price'],bound['ceiling'])
                    item['reason']=why
            if len(item)==2:continue
            if not 3<=len(item['reason'])<=1200:raise ValueError('填写申报或合同分解数值时须说明依据')
            if 'price' in item and not body.get('quote_currency'):raise ValueError('请明确计划报价币种')
            if contract and split is None and not contract['start']<=start<points[start]['end']<=contract['end']:raise ValueError('合同分解时段超出合同有效期')
            if p.get('simulation') and start<=p['simulation']['current_business_time'] and item!=old_rows.get(start):raise ValueError('日内业务草案只能修改未来允许时段')
            clean.append(item)
        normalized={'object_name':name,'contract_id':contract['id'] if contract else None,'quote_currency':body.get('quote_currency',''),'average_power_assumption':body['average_power_assumption'],'rows':sorted(clean,key=lambda x:x['start'])}
        normalized.update(contract_ids=[x['record']['id'] for x in contracts],contracts=contracts,
                          commitment_ids=[x['record']['id'] for x in commitments],commitments=commitments)
        if previous and previous['body'].get('object_mapping'):normalized['object_mapping']=previous['body']['object_mapping']
        if previous and previous['body'].get('rule_receipts'):normalized['rule_receipts']=previous['body']['rule_receipts']
        if previous and previous['body'].get('quote_curves'):
            bystart={r['start']:r for r in clean}
            curves=previous['body']['quote_curves'];normalized['quote_curves']=curves
            normalized['quote_curve_stale']=any(r['start'] not in bystart or bystart[r['start']].get('quantity') is None or abs(sum(x['quantity'] for x in r['segments'])-bystart[r['start']]['quantity'])>1e-8 for r in curves)
        if previous and (previous['body'].get('profile') or previous['body'].get('components')):
            from .energy_business_profiles import rebuild
            normalized['components']=rebuild(c,p,{'body':normalized},previous['body'])
            old=previous['body'].get('profile')
            if old:normalized['profile']=normalized['components'][old['kind']]
        for entry in contracts:
            record=entry['record'];limit=record['values'].get('quantity')
            if limit is None:continue
            if record.get('contract_details',{}).get('quantity_unit')=='kWh':limit/=1000
            used=sum(a['quantity'] for row in clean for a in row.get('contract_allocations',[]) if a['contract_id']==record['id']) if len(contracts)>1 or any('contract_allocations' in row for row in clean) else sum(row.get('contract_quantity',0) for row in clean)
            if used>limit+1e-8:raise ValueError('本方案分解电量超过登记合同总电量')
        binding=_site_binding(c,p);content=_content(p,normalized,contract,binding)
        if previous and previous['content_hash']==content:raise ValueError('业务内容未变化，无需新增版本')
        draft={'id':ident('business_draft'),'revision':revision+1,'body':normalized,'contract':contract,'site_binding':binding,'content_hash':content,'reason':why,'created_at':now()}
        from .energy_contract_ledger import check,allocation_state
        check(c,p,draft)
        action(c,actor,DRAFT,pid,draft);result={'plan_id':pid,'revision':draft['revision'],'message':'业务草案已保存，量价原值保持原样'}
        allocation_state(c,p,draft,'reserved',actor,why)
        remember(c,key,actor,payload,result);return result

def require_archive(c,p,body):
    state=current(c,p['id']);d=state['draft']
    from .energy_trading_qualification import require as require_declaration
    require_declaration(p,d)
    if not d:return None
    if p['analysis'].get('rolling_reference'):
        from .energy_rolling_business import require_current
        require_current(c,p,d)
    if body.get('business_draft_id')!=d['id'] or body.get('business_confirmed') is not True:raise ValueError('请核对并确认当前业务草案版本')
    if p['analysis'].get('mode')=='llm_assisted' and not state['analysis_current']:raise ValueError('合同或申报草案已改变，请重新研判后审核')
    from .energy_business_basis import require
    require(p,d)
    from .energy_delivery_contract import validate_offers
    validate_offers(p,d,adopting=True)
    if d['body'].get('contracts'):
        from .energy_business_terms import selection
        from .energy_contract_ledger import check
        current_terms,_=selection(c,p,{'contract_ids':d['body']['contract_ids']},d['body']['object_name'])
        if current_terms!=d['body']['contracts']:raise ValueError('合同或计价核验已有更新，请重新绑定后研判')
        check(c,p,d)
    from .energy_business_profiles import components,component
    for item in components(d['body']).values():
        if item.get('missing'):raise ValueError(item['name']+'仍缺必要条件：'+'、'.join(item['missing']))
    if component(d['body'],'generation'):
        from .energy_capacity import upper
        if any(x.get('pv') is None or upper(d['body'],x['start']) is not None and x['pv']>upper(d['body'],x['start'])+1e-8 for x in p['points'] if not p.get('simulation') or x['start']>p['simulation']['current_business_time']):raise ValueError('未来采用功率超过本任务登记容量或调度上限，请另存调整并重新研判')
    for item in components(d['body']).values():
        values=item['values']
        for field in ('deadline','execution_deadline'):
            if p.get('simulation') and values.get(field) and values[field]<=p['simulation']['current_business_time']:raise ValueError('本业务任务已过执行截止，不能确认采用')
    if d['body'].get('quote_curve_stale'):raise ValueError('报量已变化，请核对并另存匹配的新分段报价后重新研判')
    from .energy_business_rules import issues
    rule_issues=issues(c,d)
    if rule_issues:raise ValueError('、'.join(rule_issues))
    from .energy_contract_ledger import last,STATE
    allocation=last(c,STATE,p['family_id'])
    if allocation and allocation.get('business_hash')==d['content_hash'] and allocation['state']=='released':raise ValueError('本草案合同占用已释放，请先重新预占并核对')
    return d

def archived(c,pid,draft,actor,reason):
    if draft:
        from .energy_trading_qualification import view as declaration
        action(c,actor,ARCHIVE,pid,{'draft':draft,'confirmed_at':now(),'reason':reason,'declaration':declaration(_plan(c,pid),draft)})

def inherit(c,old_pid,new_pid,actor,expected=_UNSET):
    d=_last(c,DRAFT,old_pid)
    if expected is not _UNSET and (d or {}).get('content_hash')!=expected:raise ValueError('业务条件在研判期间变化，结果未贴到其他草案')
    if not d:return
    p=_plan(c,new_pid);copy={k:v for k,v in d.items() if k not in ('event_id','at')}
    if d['body'].get('profile') or d['body'].get('components'):
        from .energy_business_profiles import rebuild
        all_items=rebuild(c,p,d,d['body'])
        copy['body']={**d['body'],'components':all_items}
        if d['body'].get('profile'):copy['body']['profile']=all_items[d['body']['profile']['kind']]
    copy.update(id=ident('business_draft'),revision=1,created_at=now(),inherited_from=d['id'],content_hash=_content(p,copy['body'],d['contract'],d.get('site_binding')))
    action(c,actor,DRAFT,new_pid,copy)
    from .energy_business_calculation import saved as saved_calculations,KIND
    expected=next((x for x in saved_calculations(c,old_pid) if x['phase']=='expected' and x['business_hash']==copy['content_hash']),None)
    if expected:
        inherited={k:v for k,v in expected.items() if k not in ('event_id','content_hash')}
        inherited.update(id=ident('calculation'),plan_id=new_pid,plan_version=p['version'],business_draft_id=copy['id'],created_at=now(),inherited_from=expected['id'],inherited_not_recomputed=True)
        inherited['content_hash']=digest(inherited)
        action(c,actor,KIND,new_pid,inherited)

def link(path,pid,body,actor,key):
    if set(body)-{'record_id','business_draft_id','object_name'}:raise ValueError('执行关联含无效字段')
    payload={'operation':LINK,'plan_id':pid,'body':body}
    with opened(path,write=True) as c:
        prior=command_result(c,key,actor,payload)
        if prior:return prior
        state=current(c,pid);p=_plan(c,pid)
        if not p['archive']:raise ValueError('请先明确确认采用对应方案，再关联执行记录')
        if state['draft'] and (not state['archive'] or body.get('business_draft_id')!=state['draft']['id']):raise ValueError('请核对归档的业务草案版本')
        if not state['draft'] and body.get('business_draft_id'):raise ValueError('此采用方案没有该业务草案版本')
        record=_find(c,body.get('record_id'),p['source_id'])
        from .energy_business_evidence import state as record_state
        check=record_state(c,record['id'])
        if check['state'] in ('needs_correction','void'):raise ValueError('待补正或作废原件不能作为新的执行依据')
        expected=state['execution_object_name'] or body.get('object_name')
        if not isinstance(expected,str) or not expected.strip() or record['kind']=='contract' or record['object_name']!=expected or body.get('object_name',expected)!=expected:raise ValueError('请明确选择同一业务对象的执行记录')
        if not record['start']<p['coverage_end'] or not record['end']>p['coverage_start']:raise ValueError('执行记录与方案时段无重叠')
        if any(x['record']['id']==record['id'] for x in state['executions']):raise ValueError('此执行版本已关联')
        from .energy_execution_lines import guard_link
        guard_link(c,p,state['draft'],record)
        if not _last(c,EXECUTION_SCOPE,pid):action(c,actor,EXECUTION_SCOPE,pid,{'object_name':expected,'source_id':p['source_id'],'plan_id':pid,'archive_hash':p['archive']['snapshot_hash'],'object_qualification':'declared_not_verified'})
        action(c,actor,LINK,pid,{'business_draft_id':state['draft']['id'] if state['draft'] else None,'record':record,'check':check});result={'plan_id':pid,'message':'执行原件版本已关联，归档方案原值未修改'}
        if state['draft']:
            from .energy_contract_ledger import allocation_state
            allocation_state(c,p,state['draft'],'adopted',actor,'执行原件新增或补正，等待重新核对销项')
        remember(c,key,actor,payload,result);return result

def capture(c,scope):
    from .energy_business_evidence import points as record_points,eligible_execution
    result=[];event_max=c.execute('SELECT coalesce(max(id),0) FROM energy_action').fetchone()[0]
    rows=c.execute('SELECT a.object_id,a.at,p.source_id,p.day,p.mode FROM energy_action a JOIN energy_plan p ON p.id=a.object_id WHERE a.kind=? AND p.source_id=? AND p.mode=? AND p.day>=? AND p.day<? ORDER BY a.id',(ARCHIVE,scope['source_id'],scope['mode'],scope['period_start'][:10],scope['period_end'][:10])).fetchall()
    for row in rows:
        p=_plan(c,row['object_id'])
        if (p.get('simulation') or {}).get('id')!=scope.get('simulation_id'):continue
        a=_last(c,ARCHIVE,p['id'])
        if scope['mode']=='strict' and a['at']>scope['observed_until']:continue
        links=[x for x in eligible_execution(c,_links(c,p['id']),scope['observed_until'],p['mode'],event_max)
               if any(r['end']<=scope['observed_until'] for r in record_points(x['record']))]
        starts=_adopted_starts(c,p,event_max)
        result.append({'plan_id':p['id'],'plan_version':p['version'],'points':p['points'],'archive':a,'executions':links,'captured_event_id':event_max,'observed_until':scope['observed_until'],
                       'adopted_starts':starts,'comparisons':reconcile(p,a['draft'],links,scope['observed_until'],starts)})
    plain=c.execute('SELECT p.id FROM energy_plan p JOIN energy_archive a ON a.plan_id=p.id WHERE p.source_id=? AND p.mode=? AND p.day>=? AND p.day<? AND NOT EXISTS (SELECT 1 FROM energy_action b WHERE b.kind=? AND b.object_id=p.id)',(scope['source_id'],scope['mode'],scope['period_start'][:10],scope['period_end'][:10],ARCHIVE)).fetchall()
    for row in plain:
        p=_plan(c,row['id'])
        if (p.get('simulation') or {}).get('id')!=scope.get('simulation_id'):continue
        if scope['mode']=='strict' and p['archive']['created_at']>scope['observed_until']:continue
        links=[x for x in eligible_execution(c,_links(c,p['id']),scope['observed_until'],p['mode'],event_max)
               if any(r['end']<=scope['observed_until'] for r in record_points(x['record']))]
        starts=_adopted_starts(c,p,event_max)
        result.append({'plan_id':p['id'],'plan_version':p['version'],'points':p['points'],'archive_kind':'adoption_only','archive':_plain_archive(p),
                       'execution_context':_execution_scope(c,p,event_max),'captured_event_id':event_max,'executions':links,'observed_until':scope['observed_until'],
                       'adopted_starts':starts,'comparisons':reconcile(p,None,links,scope['observed_until'],starts)})
    from .energy_business_calculation import saved as saved_calculations
    for item in result:
        from .energy_business_scope import scope as business_scope
        p=_plan(c,item['plan_id'])
        item['business_scope']=business_scope(c,p,item['archive'].get('draft'),event_max)
        from .energy_execution_reconciliation import latest as latest_reconciliation
        review=latest_reconciliation(c,item['plan_id'],event_max)
        item['execution_eligibility']='declared_time_and_status_v1'
        item['reconciliation']=review if (review and review['observed_until']<=scope['observed_until']
            and set(review.get('record_ids',[]))<={x['record']['id'] for x in item['executions']}) else None
        draft=item['archive'].get('draft')
        item['reconciliation_stale']=_review_stale(c,p,draft,review,event_max) if item['reconciliation'] else False
        compatible=[x for x in saved_calculations(c,item['plan_id'],event_max)
                              if draft and x['business_hash']==draft['content_hash']
                              and (not x.get('observed_until') or x['observed_until']<=scope['observed_until'])
                              and (x['phase']!='execution' or x.get('execution_record_hash')==digest(item['executions']))]
        from .energy_performance import latest as performance
        receipt=performance(c,p['id'],event_max)
        item['performance']=receipt if (receipt and item['reconciliation'] and not item['reconciliation_stale']
            and receipt['review_id']==review['id'] and (not receipt['paid_at'] or receipt['paid_at']<=scope['observed_until'])
            and (scope['mode']!='strict' or receipt['created_at']<=scope['observed_until'])) else None
        item['calculations']=[];seen=set()
        for calculation in compatible:
            if calculation.get('intent','current')!='current' or calculation['phase'] in seen:continue
            seen.add(calculation['phase']);item['calculations'].append(calculation)
        from .energy_business_comparison import KIND as comparison_kind,directory
        eligible={r['id'] for r in directory(c,p) if r.get('observed_until') and r['observed_until']<=scope['observed_until']}
        item['value_comparisons']=[json.loads(r['detail']) for r in c.execute('SELECT detail FROM energy_action WHERE kind=? AND object_id=? AND id<=? ORDER BY id DESC',(comparison_kind,p['id'],event_max))]
        item['value_comparisons']=[r for r in item['value_comparisons'] if r['baseline_id'] in eligible and r['candidate_id'] in eligible]
        from .energy_strategy import history as strategy_history,REPLAY,applicable
        item['strategy_evaluations']=[r for r in strategy_history(c,p['id'],REPLAY) if r['observed_until']<=scope['observed_until'] and applicable(c,p['id'],r)]
        from .energy_operating_day import scope as day_scope
        item['operating_day']=day_scope(p,draft)
    return result

def verify_capture(c,items):
    for item in items:
        if item.get('performance'):
            from .energy_performance import latest as performance
            if performance(c,item['plan_id'],item['captured_event_id'])!=item['performance']:
                raise ValueError('付款与核销原始回执不匹配')
        if 'strategy_evaluations' in item:
            from .energy_strategy import history as strategy_history,REPLAY
            original=strategy_history(c,item['plan_id'],REPLAY)
            if any(r not in original for r in item['strategy_evaluations']):raise ValueError('策略评价的固定回执无法核验')
        if item.get('execution_eligibility') and item['executions'] and 'observed_until' in item:
            from .energy_business_evidence import eligible_execution
            eligible_execution(c,item['executions'],item['observed_until'],_plan(c,item['plan_id'])['mode'],item['captured_event_id'],require_all=True)
        if 'reconciliation_stale' in item and item.get('reconciliation'):
            if _review_stale(c,_plan(c,item['plan_id']),item['archive'].get('draft'),item['reconciliation'],item['captured_event_id'],check_eligibility=bool(item.get('execution_eligibility')))!=item['reconciliation_stale']:raise ValueError('固定对账适用状态无法核验')
        if 'value_comparisons' in item:
            from .energy_business_comparison import KIND as comparison_kind
            values=[json.loads(r['detail']) for r in c.execute('SELECT detail FROM energy_action WHERE kind=? AND object_id=? AND id<=?',(comparison_kind,item['plan_id'],item['captured_event_id']))]
            if any(r not in values for r in item['value_comparisons']):raise ValueError('价值比较回执与固定原记录不一致')
        if item.get('business_scope'):
            from .energy_business_scope import scope as business_scope
            if business_scope(c,_plan(c,item['plan_id']),item['archive'].get('draft'),item['captured_event_id'])!=item['business_scope']:raise ValueError('草案与采用数量范围无法核验')
        if item.get('reconciliation'):
            from .energy_execution_reconciliation import KIND as reconciliation_kind
            r=c.execute('SELECT detail FROM energy_action WHERE id=? AND kind=? AND object_id=?',(item['reconciliation']['event_id'],reconciliation_kind,item['plan_id'])).fetchone()
            if not r or json.loads(r['detail'])!={k:v for k,v in item['reconciliation'].items() if k!='event_id'}:raise ValueError('执行对账固定回执无法核验')
        if 'calculations' in item:
            from .energy_business_calculation import saved as saved_calculations
            originals={x['id']:x for x in saved_calculations(c,item['plan_id'],item['captured_event_id'])}
            if any(originals.get(x['id'])!=x for x in item['calculations']):raise ValueError('研究核算回执无法与原保存输入核对')
        if item.get('archive_kind')=='adoption_only':
            p=_plan(c,item['plan_id'])
            if item['archive']!=_plain_archive(p) or item['execution_context']!=_execution_scope(c,p,item['captured_event_id']):raise ValueError('采用方案的执行关联范围无法核验')
        elif item['archive']!=_last(c,ARCHIVE,item['plan_id']):raise ValueError('业务归档版本无法核验')
        if item['points']!=_plan(c,item['plan_id'])['points']:raise ValueError('业务方案的原量价版本无法核验')
        if 'comparisons' in item:
            p=_plan(c,item['plan_id']);starts=_adopted_starts(c,p,item['captured_event_id'])
            legacy=bool(item['comparisons']) and all('submission_quantities' not in x for x in item['comparisons'])
            rebuilt=reconcile(p,item['archive'].get('draft'),item['executions'],item['observed_until'],starts,legacy=legacy)
            if len(rebuilt)==len(item['comparisons']):
                for old,new in zip(item['comparisons'],rebuilt):
                    for field in ('ambiguous_records','submission_status'):
                        if field not in old:new.pop(field,None)
            if starts!=item['adopted_starts'] or item['comparisons']!=rebuilt:raise ValueError('计划与执行的固定对照无法核验')
        for link in item['executions']:
            row=c.execute('SELECT detail FROM energy_action WHERE id=? AND kind=? AND object_id=?',(link['event_id'],LINK,item['plan_id'])).fetchone()
            if not row or any(json.loads(row['detail']).get(k)!=v for k,v in link.items() if k not in ('event_id','at')):raise ValueError('执行关联原版本无法核验')
            original=_find(c,link['record']['id'],_plan(c,item['plan_id'])['source_id'])
            if link.get('allocation_id'):
                from .energy_execution_lines import KIND as allocation_kind
                event=c.execute("SELECT detail FROM energy_action WHERE kind=? AND object_id=? AND json_extract(detail,'$.id')=?",(allocation_kind,item['plan_id'],link['allocation_id'])).fetchone()
                if not event:raise ValueError('执行分配原回执不存在')
                a=json.loads(event['detail'])
                if digest(original)!=a['original_hash'] or a['rows']!=link['record'].get('intervals'):raise ValueError('执行分配与原件不一致')
            elif original!=link['record']:raise ValueError('执行原件保存值已改变')


def _plain_archive(p):
    return {'confirmed_at':p['archive']['created_at'],'reason':p['archive']['reason'],'snapshot_hash':p['archive']['snapshot_hash']}


def _adopted_starts(c,p,event_max):
    simulation=p.get('simulation')
    if not simulation:return [row['start'] for row in p['points']]
    effective={}
    for row in c.execute("SELECT detail FROM energy_action WHERE kind='simulation_adoption_confirmed_v1' AND id<=? AND json_extract(detail,'$.session_id')=? ORDER BY id",(event_max,simulation['id'])):
        d=json.loads(row['detail'])
        for start in d['starts']:effective[start]=d['plan_id']
    return sorted(start for start,pid in effective.items() if pid==p['id'])


def reconcile(p,draft,links,observed,adopted_starts,*,legacy=False):
    """Compare exact intervals and unique linked receipts; never allocate totals."""
    planned={x['start']:x for x in draft['body']['rows']} if draft else {};result=[]
    for point in p['points']:
        if point['start'] not in adopted_starts or point['end']>observed:continue
        from .energy_business_evidence import points as record_points
        records=[r for x in links for r in record_points(x['record']) if r['start']==point['start'] and r['end']==point['end']]
        plan=planned.get(point['start'],{})
        if not records and not plan:continue
        def value(kind,key,stage=None):
            from .energy_execution_lines import aggregate
            return aggregate(records,kind,key,stage,legacy=legacy)
        def delta(left,right):return right-left if type(left) in (int,float) and type(right) in (int,float) else None
        submitted=value('submission','quantity');cleared=value('clearing','quantity','day_ahead');meter=value('metering','quantity')
        estimated=point['pv']*(datetime.fromisoformat(point['end'])-datetime.fromisoformat(point['start'])).total_seconds()/3600 if draft and draft['body']['average_power_assumption'] and point['pv'] is not None else None
        result.append({'start':point['start'],'end':point['end'],'planned_quantity':plan.get('quantity'),'submitted_quantity':submitted,'day_ahead_cleared_quantity':cleared,
            'submission_status':value('submission','status'),
            'real_time_cleared_quantity':value('clearing','quantity','real_time'),'metered_quantity':meter,'estimated_adopted_energy':estimated,
            'submission_difference':delta(plan.get('quantity'),submitted),'clearing_difference':delta(submitted,cleared),'metering_difference':delta(cleared,meter),
            'planned_quote':plan.get('price'),'quote_currency':draft['body']['quote_currency'] if draft else None,
            'day_ahead_cleared_price':value('clearing','price','day_ahead'),'real_time_cleared_price':value('clearing','price','real_time'),
            'day_ahead_currency':value('clearing','currency','day_ahead'),'real_time_currency':value('clearing','currency','real_time'),
            'original_bill_amount':value('settlement','amount'),'bill_currency':value('settlement','currency'),'bill_basis':value('settlement','amount_basis'),
            'record_ids':[r['id'] for r in records],'unit':'MWh','verification':'declared_not_verified','formal_net':None})
        from .energy_execution_lines import unambiguous,submission_totals
        if not legacy:result[-1]['submission_quantities']=submission_totals(records)
        result[-1]['ambiguous_records']=[kind+(':'+stage if stage else '') for kind,stage in [('submission',None),('clearing','day_ahead'),('clearing','real_time'),('metering',None),('settlement',None)]
            if not unambiguous(records,kind,stage,legacy=legacy)]
    return result


def _execution_scope(c,p,event_max=None):
    boundary=event_max if event_max is not None else c.execute('SELECT coalesce(max(id),0) FROM energy_action').fetchone()[0]
    row=c.execute('SELECT detail FROM energy_action WHERE kind=? AND object_id=? AND id<=? ORDER BY id LIMIT 1',(EXECUTION_SCOPE,p['id'],boundary)).fetchone()
    if row:return json.loads(row['detail'])
    site=_site_binding(c,p)
    return {'object_name':site['site_name'] if site else '', 'source_id':p['source_id'],'plan_id':p['id'],
            'archive_hash':p['archive']['snapshot_hash'] if p['archive'] else None,'object_qualification':'declared_not_verified'}

def grounding(d):
    if not d:return ''
    body=d['body'];contract=d['contract'];parts=['业务草案第'+str(d['revision'])+'版；对象：'+body['object_name'],'电量估算假设：'+('采用值作为区间平均功率' if body['average_power_assumption'] else '未采用')]
    if contract:
        names={'name':'合同名称','number':'合同编号','counterparty':'对手方','price_mode':'价格方式','price_basis':'计价基准','rights_holder':'电量归属','allocation_basis':'分配依据','quantity_unit':'电量单位','price_unit':'计价单位'}
        modes={'fixed':'固定价','indexed':'基准浮动','undisclosed':'原件待补'}
        parts.append('合同原件声明：'+contract['basis']+'；'+'；'.join(names[k]+'：'+modes.get(v,v) for k,v in contract.get('contract_details',{}).items() if k in names))
        parts.append('合同电量：'+str(contract['values'].get('quantity','未填'))+'；合同价格：'+str(contract['values'].get('price','未填'))+' '+contract['values'].get('currency','币种未填'))
    if body.get('trade_limits'):
        for lim in body['trade_limits']:
            parts.append(lim['start'][11:16]+' 交付另计 '+str(lim['reserved'])+' MWh，可报上限 '+str(lim['cap'])+' MWh')
    for row in body['rows']:parts.append(row['start'][11:16]+' UTC；计划电量 '+str(row.get('quantity','未填'))+' MWh；计划报价 '+str(row.get('price','未填'))+' '+body['quote_currency']+'/MWh；合同分解 '+str(row.get('contract_quantity','未填'))+' MWh；依据 '+row['reason'])
    for entry in body.get('contracts',[]):
        r=entry['record'];labels={'name':'名称','number':'编号','counterparty':'对手方','contract_type':'合同品种','delivery_point':'结算点','settlement_cycle':'结算周期','payment_terms':'付款约定','deviation_terms':'偏差责任','termination_terms':'变更终止条件','clause_reference':'条款位置','external_status':'原件状态','rights_holder':'权益归属','allocation_basis':'分配依据','price_basis':'计价基准'}
        parts.append('固定合同：'+'；'.join(labels[k]+'：'+v for k,v in r.get('contract_details',{}).items() if k in labels)+'；人工核对：'+entry['check']['name'])
        if r.get('annex'):
            from .energy_delivery_contract import MODES
            term=r['annex']
            parts.append('交付口径 '+MODES[term['mode']]+'，确认依据 '+term['confirmation']+'，条款 '+term['clause'])
    parts.append('固定日前出清持仓：'+str(len(body.get('commitments',[])))+'份；未绑定时日内收益缺日前成交电量，不以预测代替')
    from .energy_business_profiles import SCHEMAS,COMMON,components
    for profile in components(body).values():
        labels={k:n for k,n,_ in COMMON+SCHEMAS[profile['kind']][1]}
        def displayed(value):
            if isinstance(value,list):
                return '；'.join(x['start'][11:16]+' UTC '+(format(x['quantity'],'.5g')+' MWh' if 'quantity' in x else '可用容量 '+format(x['available_capacity'],'.5g')+' MW，调度上限 '+format(x['dispatch_limit'],'.5g')+' MW；依据 '+x['basis']) for x in value)
            return format(value,'.5g') if type(value) in (int,float) else str(value)
        parts.append('本次业务任务：'+profile['name']+'；'+'；'.join(labels[k]+'：'+displayed(v) for k,v in profile['values'].items())+'；待补条件：'+('、'.join(profile['missing']) or '已登记，待人工及真实性核对'))
    if body.get('optimization'):
        x=body['optimization']
        parts.append('报价试算候选 '+x['name']+'，已按该候选另存报量、报价与分时权益，尚未申报。')
    for receipt in body.get('rule_receipts',[]):
        r=receipt['report'];parts.append('已选规则回执：'+r['rule_name']+'；程序：'+r['program_name']+'；核验'+('通过' if r['execution']['state']=='succeeded' else '未通过')+'；仅按原快照解释，不推定正式结算资格')
    for curve in body.get('quote_curves',[]):
        parts.append(curve['start'][11:16]+' UTC 研究分段报价：'+'；'.join(format(r['quantity'],'.5g')+' MWh，报价 '+format(r['price'],'.5g')+' '+body['quote_currency']+'/MWh' for r in curve['segments'])+'；报价不是模型预测价格或市场出清价')
    return '。'.join(parts)+'。这是已保存的研究草案及未核验声明，不是已申报或已结算。'
