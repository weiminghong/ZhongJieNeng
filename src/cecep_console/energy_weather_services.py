"""Fixed-product weather services, without training, interpolation or data fetching.

Products are references in energy_source.meta.weather_products, not an alternate
import format. Raw fields/units/roles remain governed by the source contract.
Only trusted application code can register an already frozen adapter. There are
no built-in correction algorithms and no HTTP registration or executable paths.
Receipts use the existing append-only action/request stores.
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime, timedelta
import json
import math
import re
from typing import Callable

from .energy_contracts import instant, require_actor
from .energy_store import opened, source, action, command_result, remember, ident, digest, now
from .knowledge_core import Access, require_role

KINDS = {'nwp_background', 'corrected_forecast', 'nowcast', 'station_observation', 'reanalysis', 'cloud_image'}
LABELS = {'nwp_background':'原始数值预报', 'corrected_forecast':'订正预报', 'nowcast':'短临预报',
          'station_observation':'场站实测', 'reanalysis':'历史再分析背景', 'cloud_image':'云图资料'}
TASKS = {'short_term': (0, 72 * 60), 'nowcast': (15, 4 * 60)}
NOTICE = '项目书3%与5%是待验证目标，空间0.6是项目约定；本回执不证明现场考核达标。历史再分析不作为数值预报或场站实测。'


@dataclass(frozen=True)
class FrozenAdapter:
    """Deployment-owned registration; predict accepts/returns bounded numeric rows."""
    key: str
    version: str
    artifact_sha256: str
    task: str
    output_kind: str
    interval_minutes: int
    min_lead_minutes: int
    max_lead_minutes: int
    unit: str
    required_kinds: tuple[str, ...]
    verify: Callable[[], bool]
    predict: Callable[[dict], list[dict]]
    source_mode: str = 'real'


_ADAPTERS: dict[str, FrozenAdapter] = {}


def register_adapter(adapter):
    """Called by trusted startup code, never from request/document content."""
    if not isinstance(adapter, FrozenAdapter) or not re.fullmatch(r'[a-zA-Z0-9_.-]{1,80}', adapter.key):
        raise ValueError('气象适配器登记无效')
    if (not adapter.version or not re.fullmatch(r'[a-f0-9]{64}', adapter.artifact_sha256)
            or adapter.task not in TASKS or adapter.output_kind not in {'corrected_forecast','nowcast'}
            or adapter.output_kind != ('nowcast' if adapter.task == 'nowcast' else 'corrected_forecast')
            or type(adapter.interval_minutes) is not int or adapter.interval_minutes <= 0
            or adapter.min_lead_minutes < TASKS[adapter.task][0]
            or adapter.max_lead_minutes > TASKS[adapter.task][1]
            or adapter.min_lead_minutes >= adapter.max_lead_minutes
            or not adapter.unit or not adapter.required_kinds or 'nwp_background' not in adapter.required_kinds
            or set(adapter.required_kinds) - KINDS or not callable(adapter.verify) or not callable(adapter.predict)
            or adapter.source_mode not in {'real','synthetic'}):
        raise ValueError('冻结适配器须明确原生时效、粒度、背景输入、单位与资产核验')
    if adapter.key in _ADAPTERS:
        raise ValueError('此适配器已登记；新版本须使用新的固定标记')
    _ADAPTERS[adapter.key] = adapter


def _access(access, actor=None, write=False):
    if not isinstance(access, Access):
        raise PermissionError('请使用已认证的业务身份访问气象服务')
    require_role(access, 'editor' if write else 'reader')
    if 'internal' not in access.visibilities or not ({'*','energy_project'} & set(access.scopes)):
        raise PermissionError('当前身份无权访问项目气象资料')
    if actor is not None and require_actor(actor) != access.principal:
        raise PermissionError('操作身份必须与当前登录身份一致')
    return access


def _time(v):
    return datetime.fromisoformat(instant(v))


def _number(v):
    try:return type(v) in (int,float) and math.isfinite(v)
    except OverflowError:return False


def _body(body, allowed, required):
    if not isinstance(body, dict) or set(body)-set(allowed) or set(required)-set(body):
        raise ValueError('气象服务请求不完整或包含未登记参数')
    # Reject non-JSON values and nonfinite values before any side effect.
    try:digest(body)
    except (ValueError, TypeError, OverflowError):raise ValueError('请求含无效数值或格式') from None


def _source(c, sid, access):
    if not isinstance(sid,str) or not sid.strip():raise ValueError('请选择固定来源版本')
    s = source(c,sid)
    mode = s['metadata'].get('source_mode')
    env = 'synthetic' if mode == 'synthetic' else 'research'
    if env not in access.environments:raise PermissionError('当前身份无权读取此资料环境')
    return s


def _product(c, ref, access):
    _body(ref, {'source_id','product_id'}, {'source_id','product_id'})
    if not isinstance(ref['product_id'],str) or not ref['product_id'].strip():raise ValueError('请选择有效的固定产品')
    s = _source(c,ref['source_id'],access)
    products = s['metadata'].get('weather_products', [])
    if not isinstance(products,list):raise ValueError('来源气象产品登记格式无效')
    matches = [p for p in products if isinstance(p,dict) and p.get('id') == ref['product_id']]
    if len(matches)!=1:raise ValueError('此来源尚无唯一的气象产品登记，请先补齐真实产品元数据')
    p = deepcopy(matches[0]);p['source_id']=s['id'];p['source_hash']=s['content_hash']
    p['source_mode']=s['metadata'].get('source_mode','unknown')
    fields = [f for f in s['metadata'].get('fields',[]) if f.get('key')==p.get('field_key')]
    p['_field']=deepcopy(fields[0]) if len(fields)==1 else {}
    return p


def _qualification(p):
    errors=[]
    def check(ok,reason):
        if not ok:errors.append(reason)
    check(p.get('kind') in KINDS,'产品角色未核验')
    for key,label in [('object_id','场站或对象'),('spatial_key','固定空间网格或测点'),('unit','单位'),
                      ('quantity','气象要素'),('provenance','产品来源依据'),('quality_basis','质量核验依据')]:
        check(isinstance(p.get(key),str) and bool(p[key].strip()),label+'缺失')
    check(p.get('quality_state')=='verified','产品质量尚未核验')
    f=p.get('_field',{})
    check(bool(f) and f.get('unit')==p.get('unit'),'来源字段或单位不一致')
    check(bool(f.get('spatial_scope')) and f.get('spatial_scope')==p.get('spatial_key'),'来源字段空间范围与产品对象未一致核验')
    roles={'nwp_background':{'forecast','external_forecast'},'corrected_forecast':{'forecast','external_forecast'},
           'nowcast':{'forecast','external_forecast'},'station_observation':{'actual'},
           'reanalysis':{'reanalysis','historical_reanalysis'},'cloud_image':{'image','cloud_image'}}
    check(f.get('role') in roles.get(p.get('kind'),set()),'来源字段角色与产品不一致；未把再分析或人工修正改作预报实测')
    step=p.get('interval_minutes')
    check(type(step) is int and 0<step<=1440,'缺少原生时间粒度')
    try:
        start,end=_time(p.get('valid_start')),_time(p.get('valid_end'))
        check(end>start and isinstance(step,int) and (end-start).total_seconds() % (step*60)==0,'有效窗口与原生粒度不一致')
        available=_time(p.get('available_at'))
        if p.get('kind') in {'nwp_background','corrected_forecast','nowcast'}:
            issued=_time(p.get('issued_at'));check(issued<=available,'产品到达早于发布时间')
            check(bool(p.get('issue_basis')) and bool(p.get('arrival_basis')),'缺少该起报批次的发布与实际到达依据')
    except (ValueError,TypeError,ZeroDivisionError):errors.append('缺少带时区的发布、到达或有效窗口时间')
    if p.get('kind')=='station_observation':
        check(p.get('observation_class')=='A' and bool(p.get('calibration_basis')),'项目同样本检验需要A级辐射站实测及校准依据')
    if p.get('kind')=='cloud_image':
        check(False,'云图输入尚未绑定可核验的原生图像资产读取器；仅有元数据，未执行云运动')
    return {'eligible':not errors,'reasons':errors,'kind':p.get('kind'),'name':LABELS.get(p.get('kind'),'待核验产品'),
            'scope':'已登记合同资格；各原生样本的发布到达与质量另行逐项核验，不代表现场独立验收'}


def _public(p):
    return {k:v for k,v in p.items() if not k.startswith('_')}


def _rows(c,p,start,end,cutoff):
    """Exact native intervals only; each missing/late/bad value is retained."""
    step=timedelta(minutes=p['interval_minutes']);t=_time(start);end=_time(end);cut=_time(cutoff)
    found={_time(r['start_at']):dict(r) for r in c.execute('SELECT * FROM energy_interval WHERE source_id=? AND start_at>=? AND start_at<? ORDER BY start_at',(p['source_id'],instant(start),instant(end)))}
    rows=[]
    while t<end:
        stop=t+step;r=found.get(t);state='missing';value=None;ref=None
        if r:
            values=json.loads(r['values_json']);a=json.loads(r['availability_json']).get(p['field_key'],{})
            a=a if isinstance(a,dict) else {};v=values.get(p['field_key']);ref={'interval_id':r['id'],'source_row':r['source_row'],'field_key':p['field_key']}
            if _time(r['end_at'])!=stop:state='native_interval_mismatch'
            elif a.get('quality') not in (None,'good','verified'):state='quality_rejected'
            elif not _number(v):state='missing' if v is None else 'invalid_number'
            else:
                # Per-cell timing can be later than product delivery, never earlier.
                try:
                    arrival=a.get('available_at') or r.get('available_at')
                    issued=a.get('issued_at') or r.get('issued_at')
                    if not arrival:
                        rows.append({'start':t.isoformat(),'end':stop.isoformat(),'value':None,'state':'arrival_unproven','reference':ref});t=stop
                        if len(rows)>10000:raise ValueError('单次窗口过大，请缩短检验范围')
                        continue
                    available=max(_time(p['available_at']),_time(arrival))
                    if p['kind']=='station_observation':available=max(available,stop)
                    if available>cut:state='not_available'
                    elif p['kind'] in {'nwp_background','corrected_forecast','nowcast'} and available>t:state='forecast_late'
                    elif p['kind'] in {'nwp_background','corrected_forecast','nowcast'} and not issued:state='issue_unproven'
                    elif p['kind'] in {'nwp_background','corrected_forecast','nowcast'} and _time(issued)!=_time(p['issued_at']):state='issue_mismatch'
                    else:state='ready';value=v
                except (ValueError,TypeError):state='invalid_availability'
        rows.append({'start':t.isoformat(),'end':stop.isoformat(),'value':value,'state':state,'reference':ref});t=stop
        if len(rows)>10000:raise ValueError('单次窗口过大，请缩短检验范围')
    return rows


def catalog(path,source_id,access):
    _access(access)
    with opened(path) as c:
        s=_source(c,source_id,access);items=[]
        for p in s['metadata'].get('weather_products',[]):
            product=_product(c,{'source_id':source_id,'product_id':p['id']},access)
            items.append({'product':_public(product),'qualification':_qualification(product)})
        historical=[{'key':f['key'],'name':f.get('name'),'unit':f.get('unit'),'role':f.get('role')} for f in s['metadata'].get('fields',[]) if f.get('role') in {'reanalysis','historical_reanalysis'}]
    qualified={i['product']['kind'] for i in items if i['qualification']['eligible']}
    capabilities={}
    for task in TASKS:
        reasons=[]
        if 'nwp_background' not in qualified:reasons.append('当前来源缺合格的原始数值预报批次')
        if not any(a.task==task for a in _ADAPTERS.values()):reasons.append('尚无该任务的冻结适配器登记')
        capabilities[task]={'state':'blocked' if reasons else 'requires_preparation','reasons':reasons}
    capabilities['evaluation']={'state':'requires_fixed_products' if {'nwp_background','station_observation'}<=qualified else 'blocked',
                                'reason':'须绑定同起报、同空间、同原生样本的背景、订正和A级实测；分别核验，不以存在字段代替'}
    return {'source_id':source_id,'products':items,'historical_background':historical,'capabilities':capabilities,
            'adapters':[{'key':a.key,'version':a.version,'task':a.task,'interval_minutes':a.interval_minutes,'unit':a.unit} for a in _ADAPTERS.values()], 'notice':NOTICE}


def _receipt(c,actor,key,payload,result):
    modes={source(c,s)['metadata'].get('source_mode','unknown') for s in result.get('source_ids',[])}
    source_mode='synthetic' if modes=={'synthetic'} else 'mixed' if 'synthetic' in modes else 'research_reference'
    phase={'prepare':'interface_validation','execute':'professional_inference','evaluate':'task_evaluation'}[result['operation']]
    result={'receipt_id':ident('weather'),'actor':actor,'source_mode':source_mode,'phase':phase,**result,'notice':NOTICE}
    result['snapshot_hash']=digest(result)
    action(c,actor,'weather_service_receipt',result['receipt_id'],result)
    remember(c,key,actor,payload,result)
    return result


def _cached(c,key,actor,payload,access):
    if not isinstance(key,str) or not 8<=len(key)<=160:raise ValueError('请使用有效的幂等操作标记')
    result=command_result(c,key,actor,payload)
    if result:
        for sid in result.get('source_ids',[]):_source(c,sid,access)
    return result


def get_receipt(path,receipt_id,access):
    _access(access)
    with opened(path) as c:return _read_receipt(c,receipt_id,access)


def _read_receipt(c,rid,access):
    row=c.execute("SELECT detail FROM energy_action WHERE kind='weather_service_receipt' AND object_id=? ORDER BY id DESC LIMIT 1",(rid,)).fetchone()
    if not row:raise ValueError('气象业务回执不存在')
    result=json.loads(row['detail'])
    for sid in result.get('source_ids',[]):_source(c,sid,access)
    if digest({k:v for k,v in result.items() if k!='snapshot_hash'})!=result.get('snapshot_hash'):raise ValueError('气象回执内容校验失败')
    return result


def prepare(path,body,actor,key,access):
    _access(access,actor,True)
    _body(body,{'task','adapter_key','products','cutoff','start','end'}, {'task','products','cutoff','start','end'})
    if body['task'] not in TASKS or not isinstance(body['products'],list) or not 0<len(body['products'])<=12:raise ValueError('请选择气象任务与有界产品引用')
    start,end,cut=_time(body['start']),_time(body['end']),_time(body['cutoff'])
    if start>=end:raise ValueError('目标窗口必须按时间递增')
    payload={'operation':'weather_prepare','body':body}
    with opened(path,True) as c:
        cached=_cached(c,key,actor,payload,access)
        if cached:return cached
        products=[_product(c,r,access) for r in body['products']]
        if len({(p['source_id'],p['id']) for p in products})!=len(products):raise ValueError('同一产品不能重复绑定')
        blocks=[];series=[];a=_ADAPTERS.get(body.get('adapter_key'))
        if not a:blocks.append('未配置该任务的冻结气象适配器，未执行订正或短临预测')
        elif a.task!=body['task']:blocks.append('适配器与任务不一致')
        identity={(p.get('object_id'),p.get('spatial_key')) for p in products}
        if len(identity)!=1:blocks.append('输入混用不同场站或空间对象')
        for p in products:
            q=_qualification(p);blocks.extend(q['reasons'])
            if p['kind']=='reanalysis':blocks.append('历史再分析仅作原型背景，不能替代该任务的预报或实测输入')
            if q['eligible']:
                if _time(p['available_at'])>cut:blocks.append('产品晚于信息截止到达')
                if p['kind'] in {'nwp_background','corrected_forecast','nowcast'}:
                    lead=(start-_time(p['issued_at'])).total_seconds()/60;last=(end-_time(p['issued_at'])).total_seconds()/60
                    low,high=TASKS[body['task']]
                    if not low<=lead<last<=high:blocks.append('目标窗口不在项目任务原生时效内')
                    if start<_time(p['valid_start']) or end>_time(p['valid_end']):blocks.append('目标超出输入产品有效窗口')
                # Observational inputs retain their own past native window.
                rs,re=(p['valid_start'],p['valid_end']) if p['kind'] in {'station_observation','cloud_image'} else (start.isoformat(),end.isoformat())
                rows=_rows(c,p,rs,re,cut.isoformat())
                if any(r['state']!='ready' for r in rows):blocks.append('输入存在缺测、质量问题或截止后数据；未静默剔除')
                series.append({'product':_public(p),'rows':rows})
        if a:
            if not set(a.required_kinds)<=set(p['kind'] for p in products):blocks.append('冻结适配器所需产品未齐全')
            if any(p['source_mode']=='synthetic' for p in products) and a.source_mode!='synthetic':blocks.append('合成软件资料不能交给真实业务适配器')
            if a.source_mode=='synthetic' and any(p['source_mode']!='synthetic' for p in products):blocks.append('软件夹具适配器不能生成真实产品结果')
            forecasts=[p for p in products if p['kind']=='nwp_background']
            if len(forecasts)!=1:blocks.append('须绑定唯一原始背景预报批次')
            else:
                p=forecasts[0]
                if p.get('unit')!=a.unit or p.get('interval_minutes')!=a.interval_minutes:blocks.append('适配器单位或原生粒度不匹配；不会插值或复制')
                lead=(start-_time(p['issued_at'])).total_seconds()/60 if _qualification(p)['eligible'] else -1
                last=(end-_time(p['issued_at'])).total_seconds()/60 if _qualification(p)['eligible'] else -1
                if not a.min_lead_minutes<=lead<last<=a.max_lead_minutes:blocks.append('目标窗口超出冻结适配器已登记支持范围')
        binding={'key':a.key,'version':a.version,'artifact_sha256':a.artifact_sha256} if a else None
        return _receipt(c,actor,key,payload,{'operation':'prepare','state':'blocked' if blocks else 'ready','blockers':list(dict.fromkeys(blocks)),
            'source_ids':sorted({p['source_id'] for p in products}),'task':body['task'],'cutoff':cut.isoformat(),'start':start.isoformat(),'end':end.isoformat(),'adapter':binding,'series':series})


def execute(path,body,actor,key,access):
    _access(access,actor,True);_body(body,{'preparation_id'},{'preparation_id'})
    payload={'operation':'weather_execute','body':body}
    # A single transaction serializes idempotent calls. Frozen adapters must be
    # bounded local inference; network jobs/training are not part of this API.
    with opened(path,True) as c:
        cached=_cached(c,key,actor,payload,access)
        if cached:return cached
        p=_read_receipt(c,body['preparation_id'],access)
        if p['operation']!='prepare' or p['actor']!=actor:raise ValueError('请选择当前身份准备的固定气象任务')
        a=_ADAPTERS.get((p.get('adapter') or {}).get('key'))
        blocks=list(p['blockers'])
        if a is None or p.get('adapter')!={'key':a.key,'version':a.version,'artifact_sha256':a.artifact_sha256}:blocks.append('原冻结适配器不可用或版本已变化')
        result={'operation':'execute','preparation_id':p['receipt_id'],'source_ids':p['source_ids'],'adapter':p.get('adapter'),'source_mode':'synthetic' if any(s['product']['source_mode']=='synthetic' for s in p['series']) else 'real','rows':[]}
        if blocks:return _receipt(c,actor,key,payload,{**result,'state':'blocked','blockers':blocks})
        try:
            if a.verify() is not True:raise ValueError('冻结资产内容核验未通过')
            rows=a.predict(deepcopy(p));background=next(s for s in p['series'] if s['product']['kind']=='nwp_background')
            expected=[(r['start'],r['end']) for r in background['rows']]
            if not isinstance(rows,list) or len(rows)!=len(expected):raise ValueError('结果没有覆盖固定目标样本')
            seen=set();clean=[]
            for r in rows:
                if not isinstance(r,dict) or set(r)!={'start','end','value'} or not _number(r['value']):raise ValueError('结果格式或数值不合格')
                pair=(instant(r['start']),instant(r['end']))
                if pair not in expected or pair in seen:raise ValueError('结果改变目标、粒度或重复样本')
                seen.add(pair);clean.append({'start':pair[0],'end':pair[1],'value':r['value'],'state':'ready'})
            produced=now()
            product={**background['product'],'kind':a.output_kind,'id':ident('weather_product'),'adapter':p['adapter'],'valid_start':p['start'],'valid_end':p['end'],
                     'generated_at':produced,'available_at':produced,'historical_reconstruction':_time(produced)>_time(p['start']),
                     'background_reference':{'source_id':background['product']['source_id'],'product_id':background['product']['id']},
                     'derived_from':{'preparation_id':p['receipt_id'],'background_product_id':background['product']['id']}}
            result.update(state='succeeded',blockers=[],rows=sorted(clean,key=lambda r:r['start']),product=product)
        except Exception:
            # Never expose adapter exceptions/paths/credentials to business UI.
            result.update(state='failed',blockers=['冻结气象适配器调用或结果校验失败，请核对资产与固定输入后重新准备'])
        return _receipt(c,actor,key,payload,result)


def _evaluation_product(c,ref,access,start,end,observed_until):
    if isinstance(ref,dict) and set(ref)=={'receipt_id'}:
        r=_read_receipt(c,ref['receipt_id'],access)
        if r.get('operation')!='execute' or r['state']!='succeeded':raise ValueError('所选回执没有已成功保存的气象预测')
        p=r['product'];rows=r['rows']
        if start!=p['valid_start'] or end!=p['valid_end']:raise ValueError('评价须使用该回执的完整固定窗口')
        return p,rows,[]
    p=_product(c,ref,access);q=_qualification(p)
    if not q['eligible']:return p,[],q['reasons']
    if _time(start)<_time(p['valid_start']) or _time(end)>_time(p['valid_end']):return p,[],['检验期超出产品窗口']
    return p,_rows(c,p,start,end,observed_until),[]


def evaluate(path,body,actor,key,access):
    _access(access,actor,True)
    _body(body,{'task','background','corrected','observation','start','end','observed_until'}, {'task','background','corrected','observation','start','end','observed_until'})
    if body['task'] not in TASKS:raise ValueError('请选择短期或短临评价任务')
    start,end,until=instant(body['start']),instant(body['end']),instant(body['observed_until'])
    if _time(start)>=_time(end):raise ValueError('检验期必须按时间递增')
    payload={'operation':'weather_evaluate','body':body}
    with opened(path,True) as c:
        cached=_cached(c,key,actor,payload,access)
        if cached:return cached
        triples=[_evaluation_product(c,body[k],access,start,end,until) for k in ('background','corrected','observation')]
        b,f,o=[t[0] for t in triples];blocks=[e for t in triples for e in t[2]]
        if (b.get('kind'),f.get('kind'),o.get('kind'))!=('nwp_background','nowcast' if body['task']=='nowcast' else 'corrected_forecast','station_observation'):blocks.append('须使用原背景、相应订正或短临结果和合格场站实测；再分析不可替代')
        if f.get('background_reference')!={'source_id':b['source_id'],'product_id':b['id']}:blocks.append('订正结果未绑定本次选择的原始背景版本')
        keys=('object_id','spatial_key','unit','quantity','interval_minutes')
        if any(len({p.get(k) for p in (b,f,o)})!=1 for k in keys):blocks.append('三组资料的场站、空间、要素、单位或原生粒度不一致')
        if len({p.get('source_mode')=='synthetic' for p in (b,f,o)})!=1:blocks.append('合成软件样本不能与真实业务资料混为共同样本')
        try:
            low,high=TASKS[body['task']];issue=_time(b.get('issued_at'))
            if issue!=_time(f.get('issued_at')):blocks.append('背景与订正结果不是同一起报时次')
            if not low<=(_time(start)-issue).total_seconds()/60<(_time(end)-issue).total_seconds()/60<=high:blocks.append('检验窗口超出该起报批次的任务时效')
            for p in (b,f):
                if _time(p.get('available_at'))>_time(start):blocks.append('预报在目标开始后才到达，不能作为事前效果样本')
        except (ValueError,TypeError):blocks.append('起报或到达时间缺少可验证依据')
        samples=[];metrics=None
        if not blocks:
            maps=[{r['start']:r for r in t[1]} for t in triples]
            for r in triples[0][1]:
                rows=[m.get(r['start']) for m in maps]
                states=[x['state'] if x else 'missing' for x in rows]
                good=all(s=='ready' for s in states) and len({x['end'] for x in rows if x})==1
                samples.append({'start':r['start'],'end':r['end'],'state':'matched' if good else 'unmatched','states':states,'background':rows[0]['value'] if rows[0] else None,'corrected':rows[1]['value'] if rows[1] else None,'observed':rows[2]['value'] if rows[2] else None})
            matched=[s for s in samples if s['state']=='matched']
            if len(matched)!=len(samples) or not matched:blocks.append('共同样本不完整或无合格实测，未静默剔除计算提升')
            else:
                # hypot avoids overflow while accumulating ordinary finite inputs.
                n=len(matched);br=math.hypot(*(s['background']-s['observed'] for s in matched))/math.sqrt(n);fr=math.hypot(*(s['corrected']-s['observed'] for s in matched))/math.sqrt(n)
                if not math.isfinite(br) or not math.isfinite(fr):blocks.append('误差计算超出有限数值范围，未给出指标')
                else:
                    reduction=(br-fr)/br if br>0 else None
                    reason=None if br>0 else '背景RMSE为零，相对下降率无定义'
                    if reduction is not None and not math.isfinite(reduction):reduction=None;reason='相对下降率超出有限数值范围'
                    metrics={'count':n,'expected_count':len(samples),'coverage':1.0,'unit':b['unit'],'background_rmse':br,'corrected_rmse':fr,'relative_reduction':reduction,'relative_reduction_reason':reason}
        return _receipt(c,actor,key,payload,{'operation':'evaluate','state':'blocked' if blocks else 'succeeded','blockers':list(dict.fromkeys(blocks)),
            'source_ids':sorted({p['source_id'] for p in (b,f,o)}),'task':body['task'],'start':start,'end':end,'observed_until':until,
            'products':[_public(p) for p in (b,f,o)],'samples':samples,'metrics':metrics,'project_acceptance_established':False})
