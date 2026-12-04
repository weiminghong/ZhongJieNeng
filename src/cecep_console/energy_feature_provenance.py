"""Verify actual strict-input numbers against immutable source rows.

No fitting, interpolation, replacement feature or inferred publication time is
permitted. Unsupported original transformations remain an explicit qualification
gap until their original preprocessing contract is registered.
"""
from datetime import datetime,timedelta
import json
import math
import struct
from zoneinfo import ZoneInfo,ZoneInfoNotFoundError

from .energy_contracts import instant
from .energy_store import source
from .energy_time_policy import qualify_field


def _number(value):
    return isinstance(value,(int,float)) and not isinstance(value,bool) and math.isfinite(value)


def _calendar(name,start,timezone_name):
    dt=datetime.fromisoformat(instant(start))
    if not isinstance(timezone_name,str) or not timezone_name:raise ValueError('原模型特征时区未正确登记')
    try:dt=dt.astimezone(ZoneInfo(timezone_name))
    except ZoneInfoNotFoundError:raise ValueError('原特征时区当前无法解析，未改用其他时区') from None
    return {'hour':dt.hour,'dayofweek':dt.weekday(),'month':dt.month,
            'dayofyear':dt.timetuple().tm_yday,'is_weekend':int(dt.weekday()>=5)}.get(name)


def _aggregate(raw,contract):
    try:
        stat=contract.get('stat')
        if stat=='mean':return math.fsum(raw)/len(raw)
        if stat=='sum':return math.fsum(raw)
        if stat=='min':return min(raw)
        if stat=='max':return max(raw)
        if stat=='std' and type(contract.get('ddof')) is int and contract['ddof'] in (0,1) and len(raw)>contract['ddof']:
            mean=math.fsum(raw)/len(raw)
            return math.sqrt(math.fsum((v-mean)**2 for v in raw)/(len(raw)-contract['ddof']))
        raise ValueError('窗口统计或标准差分母未明确登记，未自行选定计算口径')
    except ArithmeticError:
        raise ValueError('原始窗口复算超出有效数值范围，不能将异常结果送入模型') from None


def validate_values(c,model,snapshots,cutoff):
    if c is None:raise ValueError('缺少固定来源记录连接，不能只凭输入自报信息执行严格推理')
    src=source(c,model['source_id']);fields={f['key']:f for f in src['metadata']['fields']}
    contracts=model['manifest'].get('feature_sources',{})
    if not isinstance(contracts,dict):raise ValueError('原模型逐值来源合同结构不正确')
    matched=0;references=set();row_cache={}
    for snapshot in snapshots:
        effective_cutoff=min(instant(cutoff),instant(snapshot['cutoff_at']))
        names=json.loads(snapshot['feature_names_json']);values=json.loads(snapshot['values_json'])
        provenance=json.loads(snapshot['provenance_json'])
        if not isinstance(provenance,dict):raise ValueError('输入来源证据须为完整对象')
        proofs=provenance.get('time_evidence',[])
        if not isinstance(proofs,list):raise ValueError('逐值来源证据须为有序列表')
        if provenance.get('source_hash')!=src['content_hash']:
            raise ValueError('输入所称原件内容与固定来源版本不一致')
        if len(proofs)!=len(names) or len(values)!=len(names):raise ValueError('逐值来源证据与实际输入数量不一致')
        for name,value,proof in zip(names,values,proofs):
            if not isinstance(proof,dict) or proof.get('feature')!=name:raise ValueError('逐值来源与实际特征顺序不一致')
            expected=_calendar(name,snapshot['start_at'],model['manifest'].get('feature_timezone','UTC')) if proof.get('deterministic_calendar') is True else None
            if expected is not None:
                if proof.get('role')!='calendar' or instant(proof.get('target_start'))!=instant(snapshot['start_at']) or instant(proof.get('target_end'))!=instant(snapshot['end_at']):
                    raise ValueError('日历输入没有对应当前目标区间')
            else:
                contract=contracts.get(name)
                if not isinstance(contract,dict):raise ValueError('原模型未登记此输入的原值计算合同，不能由字段名或标记推断')
                field=contract.get('field');operation=contract.get('operation')
                if not isinstance(field,str) or field not in fields or proof.get('field')!=field:raise ValueError('输入引用字段与登记的原预处理合同不一致')
                if not isinstance(contract.get('unit'),str) or contract['unit']!=fields[field].get('unit'):
                    raise ValueError('原输入单位与来源字段单位不一致或未登记，不自动换算')
                ids=proof.get('interval_ids')
                if not isinstance(ids,list) or not ids or len(ids)>8760 or any(not isinstance(i,str) or not i for i in ids) or len(ids)!=len(set(ids)):
                    raise ValueError('输入须引用不重复的同来源原始区间')
                rows=[]
                for oid in ids:
                    if oid not in row_cache:
                        row=c.execute('SELECT * FROM energy_interval WHERE id=? AND source_id=?',(oid,model['source_id'])).fetchone()
                        if not row:raise ValueError('输入原区间不存在或属于其他来源版本')
                        record=dict(row);record['_values']=json.loads(record['values_json']);record['_timing']=json.loads(record['availability_json'])
                        if not isinstance(record['_values'],dict) or not isinstance(record['_timing'],dict):raise ValueError('原记录数值或可得时间结构异常，未用于推理')
                        row_cache[oid]=record
                    rows.append(row_cache[oid]);references.add(oid)
                rows.sort(key=lambda r:r['start_at'])
                start=datetime.fromisoformat(instant(snapshot['start_at']));end=datetime.fromisoformat(instant(snapshot['end_at']))
                count=contract.get('hours')
                if operation=='direct':left,right,count=start,end,1
                elif operation=='lag' and isinstance(count,int) and not isinstance(count,bool) and 1<=count<=8760:
                    left,right=start-timedelta(hours=count),end-timedelta(hours=count);count=1
                elif operation=='rolling' and isinstance(count,int) and not isinstance(count,bool) and 1<=count<=8760:
                    left,right=start-timedelta(hours=count),start
                else:raise ValueError('原输入变换未登记或不受当前核验器支持，未用其他变换替代')
                if instant(proof.get('target_start'))!=instant(left) or instant(proof.get('target_end'))!=instant(right):
                    raise ValueError('输入时间证据所称窗口与原预处理窗口不一致')
                if len(rows)!=count or instant(rows[0]['start_at'])!=instant(left) or instant(rows[-1]['end_at'])!=instant(right):
                    raise ValueError('输入原区间未覆盖登记窗口，不能少样本计算或借其他日期补齐')
                if any(instant(rows[i]['end_at'])!=instant(rows[i+1]['start_at']) for i in range(len(rows)-1)):
                    raise ValueError('输入历史窗口不连续，不能静默跨缺口聚合')
                if operation=='rolling' and any(datetime.fromisoformat(instant(r['end_at']))-datetime.fromisoformat(instant(r['start_at']))!=timedelta(hours=1) for r in rows):
                    raise ValueError('登记的小时统计不能混入不同长度的原区间')
                raw=[];published=[];arrived=[]
                for row in rows:
                    datum=row['_values'].get(field);timing=row['_timing'].get(field)
                    qualified=qualify_field(datum,fields[field],timing,target_start=row['start_at'],target_end=row['end_at'],cutoff=effective_cutoff)
                    if not qualified['available']:raise ValueError('实际原值未通过字段角色及真实发布/到达时间核验')
                    original=float(datum)
                    for limit,fn in (('source_clip_min',max),('source_clip_max',min)):
                        if limit in contract:
                            if not _number(contract[limit]):raise ValueError('原逐值预处理边界不是有限数值')
                            original=fn(original,contract[limit])
                    raw.append(original)
                    published.append(instant(timing['issued_at']));arrived.append(instant(timing['available_at']))
                if instant(proof.get('published_at'))!=max(published) or instant(proof.get('arrived_at'))!=max(arrived):
                    raise ValueError('输入声称的发布时间或到达时间与实际来源记录不一致，不能回填较早时间')
                if operation in ('direct','lag'):expected=raw[0]
                else:expected=_aggregate(raw,contract)
                for limit,fn in (('clip_min',max),('clip_max',min)):
                    if limit in contract:
                        if not _number(contract[limit]):raise ValueError('原预处理边界不是有限数值')
                        expected=fn(expected,contract[limit])
                dtype=contract.get('dtype','float64')
                if dtype=='float32':
                    try:expected=struct.unpack('!f',struct.pack('!f',expected))[0]
                    except (OverflowError,struct.error):raise ValueError('原输入超出已登记的数值表示范围') from None
                elif dtype!='float64':raise ValueError('原模型输入数值表示尚未登记支持，未静默转换')
            if not _number(value) or value!=expected:
                raise ValueError('实际送入模型的数值与原记录复算不一致；未补值、换列或放宽误差')
            matched+=1
    return {'protocol':'source_value_proof_v1','matched_values':matched,'source_intervals':len(references)}
