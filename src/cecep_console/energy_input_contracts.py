"""Future provider intake contracts; validated samples never activate model inputs."""
import json,math
from .energy_store import opened,source,action,command_result,remember,ident,now,digest
from .energy_contracts import instant
KIND='external_input_sample_v1'
TYPES={'nwp':('数值天气预报',['辐射','温度','云量'],'forecast'),'cloud':('云图短临产品',['云量','辐射'],'forecast'),
       'equipment':('设备可用能力',['可用容量','状态'],'actual'),'dispatch':('调度与限发',['指令上限','执行状态'],'instruction'),
       'market':('市场成交与回执',['成交量','成交价','受理状态'],'market_result'),'metering':('原始计量',['计量电量'],'actual'),
       'settlement':('账单费用明细',['金额','费用类别'],'actual')}

def inspect(kind,rows):
    if kind not in TYPES or not isinstance(rows,list) or not 1<=len(rows)<=3000:raise ValueError('请选择已登记资料类别并提供有限样例')
    required={'object','field','value','unit','start','end','issued_at','available_at','role','quality'};clean=[];issues=[]
    for i,row in enumerate(rows):
        if not isinstance(row,dict) or set(row)!=required:raise ValueError('样例须明确对象、变量、原值、单位、区间、发布到达时间、资料角色与质量')
        if any(not isinstance(row[k],str) or not row[k].strip() or len(row[k])>200 for k in ('object','field','unit','quality')):raise ValueError('样例的对象、变量、单位和质量不能为空')
        if row['role']!=TYPES[kind][2]:raise ValueError('资料角色与接入类别不一致')
        value=row['value']
        if not (value is None or type(value) in (int,float) and math.isfinite(value) or isinstance(value,str) and len(value)<=200):raise ValueError('样例值须为有限数值、有限状态文字或明确空值')
        r={**row,'start':instant(row['start']),'end':instant(row['end']),'issued_at':instant(row['issued_at']) if row['issued_at'] else None,'available_at':instant(row['available_at']) if row['available_at'] else None}
        if r['start']>=r['end']:raise ValueError('样例原生区间无效')
        if r['issued_at'] and r['available_at'] and r['issued_at']>r['available_at']:raise ValueError('到达时间不能早于发布时间')
        if r['role']=='actual' and r['available_at'] and r['end']>r['available_at']:raise ValueError('尚未结束的实际不能声称已可得')
        if r['role']=='forecast' and r['issued_at'] and r['issued_at']>r['start']:raise ValueError('预报起报时间晚于目标区间，不能当作该时段事前预报')
        if not r['available_at']:issues.append({'row':i+1,'reason':'缺资料可得时间，不满足严格时点资格'})
        if r['role'] in ('forecast','instruction') and not r['issued_at']:issues.append({'row':i+1,'reason':'缺起报或指令发布时间'})
        if value is None:issues.append({'row':i+1,'reason':'变量原值缺项'})
        clean.append(r)
    identities=[(r['object'],r['field'],r['start'],r['end'],r['issued_at']) for r in clean]
    if len(set(identities))!=len(identities):raise ValueError('同一批次含重复对象、变量和原生区间')
    return clean,issues

def view(c,sid):
    source(c,sid);records=[json.loads(r['detail']) for r in c.execute('SELECT detail FROM energy_action WHERE kind=? AND object_id=? ORDER BY id DESC',(KIND,sid))]
    return {'contracts':[{'key':key,'name':v[0],'variables':v[1],'role':v[2],'state':next((r['state'] for r in records if r['kind']==key),'awaiting_sample'),
                         'required_fields':['业务对象与原件依据','原始变量与单位','原生起止区间','发布时间与可得时间','实际/预报/指令角色','质量及修订版本']} for key,v in TYPES.items()],
            'receipts':[{k:r[k] for k in ('id','kind','state','row_count','issue_count','basis','created_at')} for r in records]}

def save(path,sid,body,actor,key):
    if set(body)-{'kind','rows','basis','origin','replaces'} or body.get('origin') not in ('synthetic','provided_document'):raise ValueError('请明确样例来源性质，不接收未知网络地址')
    if not isinstance(body.get('basis'),str) or not 3<=len(body['basis'].strip())<=1200:raise ValueError('请给出授权原件或样例依据')
    rows,issues=inspect(body.get('kind'),body.get('rows'));payload={'operation':KIND,'source_id':sid,'body':body}
    with opened(path,write=True) as c:
        old=command_result(c,key,actor,payload)
        if old:return old
        source(c,sid)
        if body.get('replaces'):
            previous=c.execute('SELECT detail FROM energy_action WHERE kind=? AND object_id=? AND json_extract(detail,\'$.id\')=?',(KIND,sid,body['replaces'])).fetchone()
            if not previous or json.loads(previous['detail'])['kind']!=body['kind']:raise ValueError('补正版本必须属于同一来源与类别')
        record={'id':ident('input_sample'),'kind':body['kind'],'origin':body['origin'],'basis':body['basis'].strip(),'rows':rows,'row_count':len(rows),'issues':issues,'issue_count':len(issues),
                'state':'needs_correction' if issues else 'schema_validated_pending_binding','replaces':body.get('replaces'),'created_at':now(),'model_input_enabled':False,'new_predictions':False}
        record['content_hash']=digest(record);action(c,actor,KIND,sid,record);remember(c,key,actor,payload,record);return record
