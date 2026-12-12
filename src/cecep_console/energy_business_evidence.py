"""Business document details and human checks; never an external market receipt."""
import json
import math
from .energy_store import opened,action,command_result,remember,now,digest
from .energy_contracts import instant

CHECK='business_record_check_v1'
STATES={'recorded':'已登记','checked':'人工核对通过','needs_correction':'待补正','void':'已作废'}


def intervals(body,values,start,end):
    rows=body.get('intervals')
    if rows is None:return []
    if body['kind']=='contract' or not isinstance(rows,list) or not 1<=len(rows)<=3000:
        raise ValueError('分时原件明细须为一至三千行；合同分解在方案中单独保存')
    clean=[]
    for row in rows:
        if not isinstance(row,dict) or set(row)!={'start','end','values'}:raise ValueError('请填写分时明细起止和对应原件数值')
        a,b=instant(row['start']),instant(row['end']);v=row['values']
        if not start<=a<b<=end or not isinstance(v,dict) or set(v)!=set(values):raise ValueError('分时明细须在原件覆盖内并保留相同字段和单位')
        for key,value in v.items():
            if key in ('quantity','price','amount'):
                if type(value) not in (int,float) or not math.isfinite(value):raise ValueError('分时数值必须明确，不能用空值或默认值补齐')
                if key=='quantity' and (value<0 and values.get('direction')!='import' or value>0 and values.get('direction')=='import'):
                    raise ValueError('分时电量须与原件方向一致')
            elif value!=values[key]:raise ValueError('分时明细的币种、市场环节与金额口径须一致')
        clean.append({'start':a,'end':b,'values':v.copy()})
    clean.sort(key=lambda x:x['start'])
    if clean[0]['start']!=start or clean[-1]['end']!=end or any(a['end']!=b['start'] for a,b in zip(clean,clean[1:])):
        raise ValueError('分时明细须连续覆盖原件区间，不得重叠或遗漏；禁止自动均摊')
    for field in ('quantity','amount'):
        if field in values and not math.isclose(math.fsum(r['values'][field] for r in clean),values[field],rel_tol=1e-10,abs_tol=1e-8):
            raise ValueError('分时'+('电量' if field=='quantity' else '金额')+'之和与原件总数不一致')
    return clean


def points(record):
    return [{**record,'start':x['start'],'end':x['end'],'values':x['values'],'parent_start':record['start'],'parent_end':record['end']}
            for x in record.get('intervals',[])] or [record]


def state(c,rid,boundary=None):
    row=c.execute('SELECT id,at,detail FROM energy_action WHERE kind=? AND object_id=? AND id<=? ORDER BY id DESC LIMIT 1',
                  (CHECK,rid,boundary if boundary is not None else 2**63-1)).fetchone()
    if not row:return {'revision':0,'state':'recorded','name':STATES['recorded'],'verification':'unverified'}
    return {**json.loads(row['detail']),'event_id':row['id'],'at':row['at']}


def check(path,sid,rid,body,actor,key,name):
    allowed={'expected_revision','state','reason','evidence','confirmed'}
    if not isinstance(body,dict) or set(body)-allowed or body.get('state') not in STATES or body.get('state')=='recorded' or body.get('confirmed') is not True:
        raise ValueError('请明确确认原件核对结果')
    for field in ('reason','evidence'):
        if not isinstance(body.get(field),str) or not 3<=len(body[field].strip())<=1200:raise ValueError('请填写核对依据位置和处理理由')
    payload={'operation':CHECK,'source_id':sid,'record_id':rid,'body':body}
    with opened(path,write=True) as c:
        prior=command_result(c,key,actor,payload)
        if prior:return prior
        from .energy_business_records import _find,_all
        record=_find(c,rid,sid);old=state(c,rid)
        if body.get('expected_revision')!=old['revision']:raise ValueError('核对状态已变化，请核对当前版本')
        if old['state']=='void' or any(x.get('replaces')==rid for x in _all(c,sid)):raise ValueError('作废或已有补充的原件只读，请选择有效新版本')
        if old['state']==body['state']:raise ValueError('核对状态未变化')
        result={'revision':old['revision']+1,'state':body['state'],'name':STATES[body['state']],
                'reason':body['reason'].strip(),'evidence':body['evidence'].strip(),'operator_name':name,
                'record_hash':digest(record),'verification':'human_checked' if body['state']=='checked' else 'unverified',
                'external_authenticity_verified':False,'market_submission_performed':False}
        action(c,actor,CHECK,rid,result)
        if record['kind']=='contract':
            from .energy_dispatch_search import contract_changed
            contract_changed(c,record,actor,'合同核验状态变化')
        remember(c,key,actor,payload,result);return result


def eligible_execution(c,links,observed,mode,boundary=None,*,require_all=False):
    """Check declared time, status and supersession without changing frozen receipts."""
    from .energy_business_records import ACTION
    maximum=boundary if boundary is not None else 2**63-1
    result=[]
    for link in links:
        record=link['record']
        available=record.get('available_at')
        if (available and available>observed) or (mode=='strict' and (
                not available or record.get('origin')!='document' or link.get('at','')>observed)):
            if require_all:raise ValueError('执行原件晚于观察截止或缺可得依据，请先核对截止')
            continue
        superseded=c.execute("""SELECT 1 FROM energy_action WHERE kind=? AND id<=?
            AND json_extract(detail,'$.replaces')=? AND (json_extract(detail,'$.available_at') IS NULL
            OR json_extract(detail,'$.available_at')<=?) AND (?!='strict' OR at<=?) LIMIT 1""",
            (ACTION,maximum,record['id'],observed,mode,observed)).fetchone()
        if superseded or state(c,record['id'],maximum)['state'] in ('void','needs_correction'):
            if require_all:raise ValueError('关联原件已补正、待补正或作废，请关联有效原件再核对')
            continue
        result.append(link)
    return result


def freeze(c,p,record,object_name):
    if record['source_id']!=p['source_id'] or record['object_name']!=object_name:raise ValueError('业务资料必须属于同一来源与业务对象')
    s=state(c,record['id'])
    if s['state'] in ('needs_correction','void'):raise ValueError('所选业务资料待补正或已作废，不能用于新方案')
    from .energy_business_records import _all
    if any(x.get('replaces')==record['id'] for x in _all(c,p['source_id'])):raise ValueError('所选资料已有补充版本，请重新选择')
    if record.get('available_at') and record['available_at']>p['cutoff_at']:raise ValueError('所选资料晚于本方案信息截止')
    if p['mode']=='strict' and (record['origin']!='document' or not record.get('available_at') or record['created_at']>p['cutoff_at']):
        raise ValueError('严格截止须有原件及可核验的截止前登记时间')
    return {'record':record,'check':s,'record_hash':digest(record),'knowledge_qualification':'declared' if record.get('available_at') else 'unknown'}
