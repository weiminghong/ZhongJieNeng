"""Read-only existing-file analysis and frozen model input contracts."""
import csv,io,math
from datetime import date,timedelta
from functools import lru_cache
import numpy as np
from fastapi import APIRouter,Depends,Request,Query
from fastapi.responses import Response
from .learning_api import store_dep
from .storage import Store
from .knowledge_core import access_from_request,require_role
from . import public_data,public_columns as columns,data_flow,learning as ml,task_catalog as tasks

router=APIRouter(prefix='/api/v1/workspace',tags=['existing-21-column-workflow'])


def permit(request):
    access=access_from_request(request);require_role(access,'reader')
    if '*' not in access.scopes and 'market:shandong' not in access.scopes:raise PermissionError('当前身份无权读取此公开研究范围')


def source(store,sha):
    return data_flow.source_version(store,sha) if sha else public_data.dataset()


def data(store,day,sha=None,cursor=96,lookback=28):
    metadata,_,days=source(store,sha);analysis=columns.analyze(metadata,days,day,cursor,lookback)
    schema=columns.schema(metadata);rows=[]
    for slot,row in sorted(days[day].items()):
        visible=slot<cursor;values={f['key']:columns.value(row,f['key']) if visible else None for f in schema};quality={}
        for f in schema:
            key=f['key'];v=values[key]
            state='当前未揭示' if not visible else '原文件无此列' if not f['present'] else '源文件缺少' if v is None else '已有源值'
            if visible and key in columns.CALENDARS and v is None and row['source_values'].get(columns.CALENDARS[key],'').strip():state='源日历标记无法识别'
            if visible and key=='da_price' and v is None and analysis['hours'][slot//4]['da_price'] is not None:state='原生小时未填季度'
            quality[key]=state
        rows.append(dict(slot=slot,start=row['interval_start'],end=row['interval_end'],visible=visible,source_line=row['source_line'] if visible else None,values=values,quality=quality))
    return dict(schema=schema,rows=rows,analysis=analysis,metadata=metadata,scope=dict(date=day,cursor=cursor,source_hash=metadata['source_hash'],protocol='existing-21-columns-v2'))


@lru_cache(maxsize=4)
def file_quality(path,mtime,size):
    metadata,_,days=public_data._load(path,mtime,size)
    return columns.quality(metadata,days)


@router.get('/data21')
def full_data(request:Request,trading_date:date,source_hash:str|None=None,cursor:int=Query(96,ge=0,le=96),lookback:int=Query(28,ge=1,le=90),store:Store=Depends(store_dep)):
    permit(request);return data(store,trading_date.isoformat(),source_hash,cursor,lookback)


@router.get('/data21-quality')
def full_quality(request:Request,source_hash:str|None=None,store:Store=Depends(store_dep)):
    permit(request);metadata,_,days=source(store,source_hash)
    # Quality is derived from the same content version as the visible source.
    if metadata['source_hash']==(public_data.catalog().get('metadata') or {}).get('source_hash'):
        p=public_data.source_path();stat=p.stat();return file_quality(str(p),stat.st_mtime_ns,stat.st_size)
    return columns.quality(metadata,days)


@router.get('/data21-export')
def export(request:Request,trading_date:date,source_hash:str|None=None,cursor:int=Query(96,ge=0,le=96),store:Store=Depends(store_dep)):
    permit(request);view=data(store,trading_date.isoformat(),source_hash,cursor);stream=io.StringIO();writer=csv.writer(stream)
    writer.writerow([f['name'] for f in view['schema']])
    for row in view['rows']:
        if not row['visible']:continue
        writer.writerow(['是' if v is True else '否' if v is False else '' if v is None else v for v in [row['values'][f['key']] for f in view['schema']]])
    return Response('\ufeff'+stream.getvalue(),media_type='text/csv; charset=utf-8',headers={'Content-Disposition':'attachment; filename="existing-source-records.csv"'})


@router.get('/model-input-contract')
def model_contract(request:Request,model_id:str,trading_date:date,source_hash:str|None=None,slot:int=Query(0,ge=0,le=95),store:Store=Depends(store_dep)):
    permit(request);model=ml.get_object(store,model_id,'model');p=model['payload'];metadata,_,days=source(store,source_hash);task=p['task'];day=trading_date.isoformat()
    if day not in days:raise ValueError('所选日期不在已有文件中')
    reasons=[]
    if ml.job(store,p['job_id'])['state']!='succeeded':reasons.append('模型对应作业没有成功退出记录')
    validation_only=p['splits']['tune'][0]<=day<=p['splits']['tune'][1]
    if not validation_only and trading_date<=date.fromisoformat(p['selection_end'])+timedelta(days=1):reasons.append('所选日期尚未越过模型训练及选择边界')
    seal=ml.state(store,tasks.seal(model))
    if p['splits']['final_audit'][0]<=day<=p['splits']['final_audit'][1] and not (seal['state']=='consumed' and seal['detail'].get('model_id')==model['id']):reasons.append('所选日期属于仍封存的最终审计区间')
    if p['algorithm']=='controlled_optimization':
        from .optimized_models import input_data
        x=input_data(days,day,task,p['policy'])['x']
    else:x=np.array([ml.features_for(days,day,s) if task==ml.TASK else tasks.features(days,day,s,task) for s in tasks.slots(task)],dtype=float)
    from .operating_imports import FEATURE_LABELS
    grid=tasks.slots(task);target_slot=slot//4*4+3 if tasks.spec(task)['hourly'] else slot;index=grid.index(target_slot);features=p['policy']['features']
    if x.shape!=(len(grid),len(features)):raise ValueError('既有模型特征维度与冻结合同不一致')
    budget=p['policy'].get('information_budget','d2_history')
    return dict(name=model['display_name'],task_name=tasks.spec(task)['name'],unit=tasks.spec(task)['display_unit'],point_count=len(grid),feature_count=len(features),information_budget='两日前历史及原合同规定的滚动观测' if budget=='d2_history' else '原合同包含前一日早间历史信息',cutoff=p['policy']['cutoff'],can_predict=not reasons,validation_only=validation_only,reasons=reasons,preview_slot=grid[index],missing_values=int((~np.isfinite(x)).sum()),features=[dict(position=i+1,name=FEATURE_LABELS.get(key,'该模型保存的历史输入项'),value=float(x[index,i]) if math.isfinite(x[index,i]) else None) for i,key in enumerate(features)],notice='只读取原模型合同，不运行预测、不训练、不改变权重。新增9个数值列和2个源日历标记用于分析，不直接加入本权重；缺失处理沿用原模型。')
