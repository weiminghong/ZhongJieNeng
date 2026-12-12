"""Effective business mapping, market calendar and frozen daily evidence."""
import json
from datetime import datetime,timedelta,date,timezone
from zoneinfo import ZoneInfo,ZoneInfoNotFoundError
from .energy_store import opened,action,command_result,remember,digest,ident,now
from .energy_contracts import instant
MAPPING='business_object_mapping_v1'
SNAPSHOT='operating_day_snapshot_v1'
FIELDS={'market':'市场','legal_entity':'交易主体','trading_unit':'交易单元','site':'场站','dispatch_unit':'调度单元','metering_point':'计量点','market_node':'市场节点','mapping_basis':'映射依据'}

def intervals(day,zone,minutes):
    if minutes not in (5,15,30,60):raise ValueError('交付粒度须为5、15、30或60分钟')
    try:d=date.fromisoformat(day);tz=ZoneInfo(zone)
    except (ValueError,ZoneInfoNotFoundError):raise ValueError('市场日期或时区无效') from None
    start=datetime.combine(d,datetime.min.time(),tzinfo=tz).astimezone(timezone.utc)
    end=datetime.combine(d+timedelta(days=1),datetime.min.time(),tzinfo=tz).astimezone(timezone.utc)
    rows=[];at=start
    while at<end:
        stop=min(at+timedelta(minutes=minutes),end)
        rows.append({'start':at.isoformat(),'end':stop.isoformat(),'local_start':at.astimezone(tz).isoformat()});at=stop
    return rows

def mapping(draft):return (draft or {}).get('body',{}).get('object_mapping')
def scope(p,draft):
    m=mapping(draft)
    if not m:return None
    return {'id':'operating_day_'+digest([m['values']['market'],m['values']['legal_entity'],m['values']['trading_unit'],p['day'],p['mode'],(p.get('simulation') or {}).get('id')])[:32],
            'day':p['day'],'market':m['values']['market'],'entity':m['values']['legal_entity'],'unit':m['values']['trading_unit'],'environment':p['mode'],'mapping_id':m['id'],'mapping_revision':m['revision'],'timezone':m['timezone'],'interval_minutes':m['interval_minutes']}

def snapshot(c,p,d):
    from .energy_business_profiles import components
    result={'source_id':p['source_id'],'day':p['day'],'phase':p['purpose'],'cutoff':p['cutoff_at'],'bundle_id':p['bundle_id'],'forecast_runs':p['runs'],'operating_day':scope(p,d),
            'business_hash':d['content_hash'],'components':{k:digest(v) for k,v in components(d['body']).items()},'rules':[r['hash'] for r in d['body'].get('rule_receipts',[])],
            'event_boundary':c.execute('SELECT coalesce(max(id),0) FROM energy_action').fetchone()[0]}
    result['content_hash']=digest(result);return result

def view(c,pid):
    from .energy_plan_business import _plan,current
    p=_plan(c,pid);s=current(c,pid);d=s['draft'];m=mapping(d);target=scope(p,d)
    from .energy_business_profiles import common_values
    return {'scope':target,'mapping':m,'fields':[{'key':k,'name':v} for k,v in FIELDS.items()],'common':common_values(d['body']) if d else {},
            'snapshot':snapshot(c,p,d) if d else None,'native_intervals':len(p['points']),
            'calendar_intervals':len(intervals(p['day'],m['timezone'],m['interval_minutes'])) if m else None,
            'editable':s['editable'],'requires_business_draft':not d,
            'history':[json.loads(r['detail']) for r in c.execute('SELECT detail FROM energy_action WHERE kind=? AND object_id=? ORDER BY id DESC',(SNAPSHOT,pid))]}

def save(path,pid,body,actor,key):
    if set(body)!={'business_draft_id','values','valid_from','valid_until','timezone','interval_minutes','reason'}:raise ValueError('请明确对象映射、有效期、时区和交付粒度')
    values=body.get('values')
    if not isinstance(values,dict) or set(values)!=set(FIELDS):raise ValueError('请完整登记市场、主体、交易单元、场站和对应节点')
    if any(not isinstance(v,str) or not 2<=len(v.strip())<=200 for v in values.values()):raise ValueError('对象名称和映射依据须为明确文字')
    if not isinstance(body['reason'],str) or len(body['reason'].strip())<3:raise ValueError('请说明本次映射登记依据')
    lo,hi=instant(body['valid_from']),instant(body['valid_until'])
    if lo>=hi:raise ValueError('映射有效期无效')
    payload={'operation':MAPPING,'plan_id':pid,'body':body}
    with opened(path,write=True) as c:
        prior=command_result(c,key,actor,payload)
        if prior:return prior
        from .energy_plan_business import current,_plan,DRAFT,_content
        from .energy_business_profiles import common_values
        p=_plan(c,pid);s=current(c,pid);d=s['draft']
        if not d or d['id']!=body['business_draft_id'] or not s['editable']:raise ValueError('请固定当前可编辑草案')
        if not lo<=p['coverage_start']<p['coverage_end']<=hi:raise ValueError('对象映射未覆盖本方案交付范围')
        calendar=intervals(p['day'],body['timezone'],body['interval_minutes'])
        if calendar[0]['start']>p['coverage_start'] or calendar[-1]['end']<p['coverage_end']:raise ValueError('市场日历与本原型方案日期边界不同，请先按该市场重新组织资料')
        common=common_values(d['body'])
        if any(values[k].strip()!=v for k,v in common.items()):raise ValueError('对象映射与本版已保存业务分项冲突')
        prev=mapping(d);clean={k:v.strip() for k,v in values.items()}
        if prev and all(prev.get(k)==v for k,v in [('values',clean),('valid_from',lo),('valid_until',hi),('timezone',body['timezone']),('interval_minutes',body['interval_minutes'])]):raise ValueError('对象映射未变化')
        # Same source and trading-unit identity cannot overlap with a conflicting meter/node mapping.
        latest={}
        for r in c.execute('SELECT detail FROM energy_action WHERE kind=? ORDER BY id DESC',(MAPPING,)):
            entry=json.loads(r['detail'])
            if entry['source_id']==p['source_id']:latest.setdefault(entry['identity'],entry)
        identity=digest([clean['market'],clean['legal_entity'],clean['trading_unit'],clean['site']])
        for other in latest.values():
            if other['identity']==identity and lo<other['valid_until'] and hi>other['valid_from'] and any(other['values'][k]!=clean[k] for k in ('market_node','metering_point')):raise ValueError('同一交割对象的有效期映射存在冲突，请先明确原件变更边界')
        m={'id':ident('object_mapping'),'source_id':p['source_id'],'identity':identity,'revision':(prev or {}).get('revision',0)+1,'values':clean,'valid_from':lo,'valid_until':hi,'timezone':body['timezone'],'interval_minutes':body['interval_minutes'],'qualification':'declared_not_verified','actor':actor,'created_at':now()}
        b={**d['body'],'object_mapping':m};new={k:v for k,v in d.items() if k not in ('event_id','at')}
        new.update(id=ident('business_draft'),body=b,revision=d['revision']+1,created_at=now(),reason=body['reason'],content_hash=_content(p,b,d['contract'],d.get('site_binding')))
        from .energy_contract_ledger import check,allocation_state
        check(c,p,new);action(c,actor,MAPPING,pid,m);action(c,actor,DRAFT,pid,new);allocation_state(c,p,new,'reserved',actor,body['reason'])
        frozen=snapshot(c,p,new);action(c,actor,SNAPSHOT,pid,frozen)
        result={'mapping':m,'scope':scope(p,new),'snapshot':frozen,'requires_reassessment':True};remember(c,key,actor,payload,result);return result

