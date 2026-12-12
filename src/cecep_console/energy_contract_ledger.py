"""Transaction-serialized contract reservations over immutable plan versions."""
import json
from .energy_store import opened,action,command_result,remember,digest,now
from .energy_business_records import _find,_all

STATE='contract_allocation_state_v1'
LIFECYCLE='business_contract_lifecycle_v1'


def root_id(c,r):
    while r.get('replaces'):r=_find(c,r['replaces'],r['source_id'])
    return r['id']


def last(c,kind,oid,boundary=None):
    r=c.execute('SELECT detail FROM energy_action WHERE kind=? AND object_id=? AND id<=? ORDER BY id DESC LIMIT 1',(kind,oid,boundary if boundary is not None else 2**63-1)).fetchone()
    return json.loads(r['detail']) if r else None


def allocations(c,p,draft,starts=None,state='reserved'):
    contracts={r['id']:r for r in [x['record'] for x in draft['body'].get('contracts',[])]}
    if not contracts and draft.get('contract'):contracts={draft['contract']['id']:draft['contract']}
    ends={x['start']:x['end'] for x in p['points']};out=[]
    fork=c.execute("SELECT detail FROM energy_action WHERE kind='simulation_plan_forked_from_archive' AND object_id IN (SELECT id FROM energy_plan WHERE family_id=?) ORDER BY id LIMIT 1",(p['family_id'],)).fetchone() if state=='reserved' else None
    fork_data=json.loads(fork['detail']) if fork else {}
    after=fork_data.get('decision_time') or min(fork_data.get('future_starts') or [''])
    for row in draft['body']['rows']:
        if starts is not None and row['start'] not in starts:continue
        if after and row['start']<after:continue
        split=row.get('contract_allocations')
        if split is None and len(contracts)==1 and row.get('contract_quantity') is not None:split=[{'contract_id':next(iter(contracts)),'quantity':row['contract_quantity']}]
        for a in split or []:
            if a['quantity']<=0:continue
            r=contracts[a['contract_id']]
            out.append({'root_id':root_id(c,r),'contract_id':r['id'],'plan_id':p['id'],'family_id':p['family_id'],'plan_version':p['version'],
                        'draft_id':draft['id'],'business_hash':draft['content_hash'],'object_name':draft['body']['object_name'],
                        'start':row['start'],'end':ends[row['start']],'quantity':a['quantity'],'state':state})
    return out


def occupied(c,sid,override=None,boundary=None):
    from .energy_plan_business import _plan,_last,DRAFT,ARCHIVE,_adopted_starts
    latest={};out=[]
    for r in c.execute('SELECT id,family_id,version FROM energy_plan WHERE source_id=? ORDER BY version DESC,rowid DESC',(sid,)):
        if r['family_id'] in latest:continue
        latest[r['family_id']]=r['id']
    for pid in latest.values():
        p=_plan(c,pid);saved=_last(c,ARCHIVE,pid);d=saved['draft'] if saved else _last(c,DRAFT,pid)
        if override and p['family_id']==override[0]['family_id']:continue
        if not d:continue
        s=last(c,STATE,p['family_id'],boundary)
        if not p['archive'] and s and s.get('business_hash')==d['content_hash'] and s['state']=='released':continue
        starts=_adopted_starts(c,p,boundary if boundary is not None else 2**63-1) if p['archive'] else None
        status='fulfilled' if p['archive'] and s and s.get('plan_id')==pid and s['state']=='fulfilled' else 'adopted' if p['archive'] else 'reserved'
        if status=='fulfilled':
            from .energy_execution_reconciliation import latest as latest_reconciliation
            review=latest_reconciliation(c,pid,boundary)
            from .energy_plan_business import _review_stale
            if not review or _review_stale(c,p,d,review,boundary):status='adopted'
        out+=allocations(c,p,d,starts,status)
    if override:out+=allocations(c,*override)
    return out if override else net_replacements(c,out,boundary)


def net_replacements(c,rows,boundary=None):
    # Retain the adopted obligation until a new adoption actually supersedes it.
    occupied={(x['plan_id'],x['root_id'],x['start'],x['end']):x['quantity']
              for x in rows if x['state'] in ('adopted','fulfilled')}
    forks={}
    result=[]
    for row in rows:
        if row['state']=='reserved':
            fam=row['family_id']
            if fam not in forks:
                fork=c.execute("""SELECT detail FROM energy_action WHERE kind='simulation_plan_forked_from_archive'
                    AND object_id IN (SELECT id FROM energy_plan WHERE family_id=?) AND id<=? ORDER BY id LIMIT 1""",
                    (fam,boundary if boundary is not None else 2**63-1)).fetchone()
                forks[fam]=json.loads(fork[0])['archived_plan_id'] if fork else None
            key=(forks[fam],row['root_id'],row['start'],row['end'])
            if key in occupied:
                row={**row,'proposed_quantity':row['quantity'],'quantity':max(0.,row['quantity']-occupied[key])}
        result.append(row)
    return result


def check(c,p,draft,starts=None):
    from .energy_delivery_contract import validate_offers
    validate_offers(p,draft)
    proposed=allocations(c,p,draft,starts)
    if not proposed:return
    existing=occupied(c,p['source_id'],override=(p,draft))
    # A fork of a confirmed plan replaces only its explicitly selected future
    # intervals. The old reservation still counts outside that replacement.
    fork=c.execute("SELECT detail FROM energy_action WHERE kind='simulation_plan_forked_from_archive' AND object_id IN (SELECT id FROM energy_plan WHERE family_id=?) ORDER BY id LIMIT 1",(p['family_id'],)).fetchone()
    replaced=json.loads(fork['detail'])['archived_plan_id'] if fork else None
    existing=net_replacements(c,[r for r in existing if r['plan_id']!=p['id']]+proposed)
    records=_all(c,p['source_id'])
    for cid in {r['root_id'] for r in proposed}:
        matching=[r for r in records if r['kind']=='contract' and root_id(c,r)==cid];record=matching[0]
        life=last(c,LIFECYCLE,cid)
        if any(r['root_id']==cid and r['contract_id']!=record['id'] for r in proposed):
            raise ValueError('该合同已被补正，请选择最新原件')
        if life and life['state']=='terminated':raise ValueError('合同已终止，不能新增占用；已有采用与履约记录保留')
        used=[r for r in existing if r['root_id']==cid];total=sum(r['quantity'] for r in used)
        limit=record['values'].get('quantity')
        if limit is not None and record.get('contract_details',{}).get('quantity_unit')=='kWh':limit/=1000
        if limit is not None and total>limit+1e-8:raise ValueError('合同跨方案占用超过可用总量，请先释放未采用草案或补正合同依据')
        for item in proposed:
            if item['root_id']==cid and any(r['plan_id'] not in (p['id'],replaced) and r['start']<item['end'] and r['end']>item['start'] for r in used):
                raise ValueError('此合同同一时段已有其他方案占用，请先释放或明确从原采用方案另存调整')


def portfolio(c,p,draft):
    if not draft:return {'contracts':[],'allocation_state':None}
    rows=occupied(c,p['source_id']);records=_all(c,p['source_id']);items=[]
    for entry in draft['body'].get('contracts',[]) or ([{'record':draft['contract']}] if draft.get('contract') else []):
        original=entry['record'];cid=root_id(c,original);current=next(r for r in records if r['kind']=='contract' and root_id(c,r)==cid)
        related=[r for r in rows if r['root_id']==cid];limit=current['values'].get('quantity')
        if limit is not None and current.get('contract_details',{}).get('quantity_unit')=='kWh':limit/=1000
        totals={s:sum(r['quantity'] for r in related if r['state']==s) for s in ('reserved','adopted','fulfilled')}
        life=last(c,LIFECYCLE,cid) or {'revision':0,'state':'active'}
        items.append({'record_id':current['id'],'root_id':cid,'name':current.get('contract_details',{}).get('name') or current['object_name'],
            'version':current['version'],'total_quantity':limit,**totals,'remaining':None if limit is None else limit-sum(totals.values()),
            'lifecycle':life,'allocations':related,'unit':'MWh','qualification':'登记合同台账；真实性核验独立保留'})
    return {'contracts':items,'allocation_state':last(c,STATE,p['family_id'])}


def allocation_state(c,p,draft,state,actor,reason):
    action(c,actor,STATE,p['family_id'],{'state':state,'plan_id':p['id'],'business_hash':draft['content_hash'] if draft else None,'reason':reason,'at':now()})


def change(path,pid,body,actor,key):
    if set(body)-{'action','business_draft_id','reason','confirmed'} or body.get('action') not in ('release','reserve') or body.get('confirmed') is not True:raise ValueError('请明确选择草案合同占用操作')
    if not isinstance(body.get('reason'),str) or len(body['reason'].strip())<3:raise ValueError('请填写占用或释放理由')
    payload={'operation':STATE,'plan_id':pid,'body':body}
    with opened(path,write=True) as c:
        prior=command_result(c,key,actor,payload)
        if prior:return prior
        from .energy_plan_business import current,_plan
        p=_plan(c,pid);s=current(c,pid);d=s['draft']
        if not d or body.get('business_draft_id')!=d['id'] or not s['editable']:raise ValueError('请选择当前未采用的业务草案；已采用合同不能直接释放')
        old=last(c,STATE,p['family_id'])
        state='released' if body['action']=='release' else 'reserved'
        if old and old.get('business_hash')==d['content_hash'] and old['state']==state:raise ValueError('占用状态未变化')
        if state=='reserved':
            check(c,p,d)
            from .energy_business_profiles import component,validate
            green=component(d['body'],'green')
            if green:validate(c,p,d,'green',green['values'])
        allocation_state(c,p,d,state,actor,body['reason'].strip());result={'state':state,'portfolio':portfolio(c,p,d)}
        remember(c,key,actor,payload,result);return result


def lifecycle(path,sid,rid,body,actor,key):
    if set(body)-{'expected_revision','state','reason','confirmed'} or body.get('state') not in ('active','terminated') or body.get('confirmed') is not True:raise ValueError('请明确确认合同继续有效或终止')
    if not isinstance(body.get('reason'),str) or not 3<=len(body['reason'].strip())<=1200:raise ValueError('请填写合同状态变更依据')
    payload={'operation':LIFECYCLE,'source_id':sid,'record_id':rid,'body':body}
    with opened(path,write=True) as c:
        old=command_result(c,key,actor,payload)
        if old:return old
        r=_find(c,rid,sid)
        if r['kind']!='contract':raise ValueError('请选择合同原件')
        cid=root_id(c,r);prior=last(c,LIFECYCLE,cid) or {'revision':0,'state':'active'}
        if body.get('expected_revision')!=prior['revision']:raise ValueError('合同状态已变化，请核对最新版本')
        if body['state']==prior['state']:raise ValueError('合同状态未变化')
        affected=occupied(c,sid);affected=[a for a in affected if a['root_id']==cid]
        if body['state']=='terminated' and any(a['state']=='reserved' for a in affected):raise ValueError('合同仍有未采用草案占用，请先逐方案释放，再终止；已有履约记录保留')
        result={'revision':prior['revision']+1,'state':body['state'],'record_id':rid,'reason':body['reason'].strip(),'at':now(),
                'affected_plans':sorted({a['plan_id'] for a in affected}),'committed_quantity':sum(a['quantity'] for a in affected),'unit':'MWh'}
        action(c,actor,LIFECYCLE,cid,result)
        from .energy_dispatch_search import contract_changed
        contract_changed(c,r,actor,'合同状态变化')
        remember(c,key,actor,payload,result);return result
