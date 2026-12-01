"""Day-ahead readiness and cutoff-bound intraday research, using existing weights."""
import copy,hashlib
from datetime import date,datetime,timedelta
from urllib.parse import urlsplit
import numpy as np
from fastapi import APIRouter,Depends,Request,HTTPException
from pydantic import BaseModel,Field,ConfigDict
from .storage import Store
from .learning_api import store_dep
from . import learning as ml,task_catalog as tasks,data_flow,public_data
from . import business_workflow as business
router=APIRouter(prefix='/api/v1/workspace',tags=['research-business-flow'])

def access(request):
 from .knowledge_core import access_from_request,require_role
 principal=access_from_request(request);require_role(principal,'reader');return principal

@router.get('/prediction-readiness')
def readiness(request:Request,record_id:str,trading_date:str,mode:str='post',until:str='23:59',store:Store=Depends(store_dep)):
 access(request);return prediction_status(store,record_id,trading_date,mode,until)

def prediction_status(store,record_id,trading_date,mode="post",until="23:59"):
 obj=ml.get_object(store,record_id,'prediction');p=obj['payload'];model=ml.get_object(store,p['model_id'],'model')
 if p['date']!=trading_date:raise ValueError('保存预测不属于当前日期')
 values=p['points'];complete=len(values)==len(tasks.slots(p['task'])) and sorted(v['slot'] for v in values)==tasks.slots(p['task']) and all(np.isfinite(v['predicted']) for v in values)
 if mode not in {'post','live','replay'}:raise ValueError('查看方式无效')
 clock=datetime.strptime(until,'%H:%M');visible=(clock.hour*60+clock.minute)//15 if mode=='replay' else 96
 obs=data_flow.latest_observation(store,obj['id']);paired=sum(v['actual'] is not None and v['slot']<visible for v in (obs['payload']['points'] if obs else values))
 reasons=[];compatible=[]
 if p['task']!=business.PV_TASK:reasons.append('本任务不是日前功率；价格和价差须与明确功率预测绑定，日内结果不用于申报前方案')
 elif complete:
  try:
   prep=business.price_preparation(store,record_id,trading_date)
   compatible=[g['role'] for g in prep['groups'] if g['records']]
   if len(compatible)<2:reasons.append('缺少至少两类同版本、同信息条件的保存价格预测，可前往准备量价组合')
  except ValueError as exc:reasons.append(str(exc))
 else:reasons.append('保存预测点数或数值不完整')
 if p.get('validation_only'):reasons.append('调参验证记录不能作为事前方案输入')
 return dict(output_complete=complete,paired_points=paired,expected_points=len(tasks.slots(p['task'])),evaluation_available=paired>0,research_plan_inputs_ready=not reasons,reasons=reasons,compatible_price_types=len(compatible),production_eligible=False,notice='结果齐全、可配对评价和研究方案输入可用分别判断；正式经营资格仍须真实资料与适用规则。')

class RevisionCommand(BaseModel):
 model_config=ConfigDict(extra='forbid')
 baseline_id:str
 model_id:str
 date:str
 cutoff:str
 actor:str=Field(min_length=1,max_length=100)
 reason:str=Field(min_length=10,max_length=4000)

@router.get('/intraday-catalog')
def intraday_catalog(request:Request,trading_date:str,store:Store=Depends(store_dep)):
 access(request);date.fromisoformat(trading_date)
 base=[];models=[]
 for obj in ml.objects(store,'prediction',10000):
  p=obj['payload']
  if p['date']==trading_date and p['task'] in {business.PV_TASK,'prebid_spread_reference'} and not p.get('validation_only'):
   base.append(dict(id=obj['id'],name=ml.get_object(store,p['model_id'],'model')['display_name']+' · '+obj['display_name'],task=p['task']))
 for obj in ml.objects(store,'model',10000):
  p=obj['payload']
  if p['task'] in {'pv_intraday_reference','intraday_spread_reference'} and ml.is_trained_algorithm(p['algorithm']) and p.get('selected_recipe',{}).get('kind')!='reference' and ml.job(store,p['job_id'])['state']=='succeeded' and obj['state']!='rejected':models.append(dict(id=obj['id'],name=obj['display_name'],task=p['task']))
 history=[dict(id=o['id'],name=o['payload']['name'],cutoff=o['payload']['cutoff'],baseline_id=o['payload']['baseline_id']) for o in ml.objects(store,'analysis',10000) if o['payload'].get('protocol')=='cutoff_projection_v1' and o['payload']['date']==trading_date]
 return dict(baselines=base,models=models,history=history,notice='绑定日前保存基线，仅在已知截止后更新剩余时段；使用已有权重、缺失处理和明确历史可用性假设，不是现场实时业务。')

def project(store,b):
 baseline=ml.get_object(store,b.baseline_id,'prediction');bp=baseline['payload'];model=ml.get_object(store,b.model_id,'model');mp=model['payload'];pairs={business.PV_TASK:'pv_intraday_reference','prebid_spread_reference':'intraday_spread_reference'}
 if bp['date']!=b.date or bp['task'] not in pairs or mp['task']!=pairs[bp['task']]:raise ValueError('日前基线和日内模型的日期或任务不匹配')
 if bp.get('validation_only'):raise ValueError('验证记录不能作为日前业务基线')
 if not ml.is_trained_algorithm(mp['algorithm']) or mp.get('selected_recipe',{}).get('kind')=='reference' or ml.job(store,mp['job_id'])['state']!='succeeded' or model['state']=='rejected':raise ValueError('请选择可执行的已有训练模型')
 from .automatic_prediction import eligible
 if not eligible(store,model,b.date):raise ValueError('日期不满足日内模型边界，不自动启封最终评估')
 clock=datetime.strptime(b.cutoff,'%H:%M');cursor=(clock.hour*60+clock.minute)//15
 if clock.minute%15 or cursor>=96:raise ValueError('截止时刻须为当天15分钟边界')
 _,_,days=data_flow.source_version(store,baseline['source_hash']);known=copy.deepcopy(days)
 # Mask every target-day source value at or after cutoff before feature construction.
 for slot,row in known[b.date].items():
  if slot>=cursor:
   for key in row:
    if isinstance(row[key],(int,float)) and key not in {'source_line','slot'}:row[key]=None
 task=mp['task'];grid=tasks.slots(task)
 if mp['algorithm']=='controlled_optimization':
  from .optimized_models import input_data
  x=input_data(known,b.date,task,mp['policy'])['x']
 else:x=np.array([tasks.features(known,b.date,slot,task) for slot in grid],dtype=float)
 pred=ml.predict_payload(mp,dict(x=x,days=np.array([b.date]*len(grid)),slots=np.array(grid)))
 base={v['slot']:v['predicted'] for v in bp['points']};points=[]
 for i,slot in enumerate(grid):
  start=slot//4*4 if tasks.spec(task)['hourly'] else slot;future=start>=cursor
  points.append(dict(slot=slot,time=f'{start//4:02d}:{start%4*15:02d}',baseline=base[slot],revised=float(pred[i]) if future else base[slot],delta=float(pred[i])-base[slot] if future else 0,updated=future,actual=tasks.target(task,days[b.date],slot) if slot<cursor else None))
 if not np.isfinite(pred).all():raise ValueError('推理输出无效，未保存修订')
 payload=dict(protocol='cutoff_projection_v1',name=b.date+' · '+b.cutoff+'日内修订',source_key=business.SOURCE,date=b.date,task=task,baseline_id=baseline['id'],record_id=baseline['id'],model_id=model['id'],cutoff=b.cutoff,unit=tasks.spec(task)['display_unit'],points=points,updated_points=sum(p['updated'] for p in points),feature_value_hash=hashlib.sha256(x.tobytes()).hexdigest(),actor=b.actor,reason=b.reason,production_eligible=False,notice='历史截止投影：截止后的输入全部遮蔽，缺失沿用原权重的训练期处理；已执行时段保留日前基线，仅更新剩余时段。没有天气、设备或真实发布时间，不宣称严格在线滚动效果。')
 oid='analysis_'+ml.digest(payload)[:32]
 if not store.db.execute('SELECT 1 FROM ml_object WHERE object_id=?',(oid,)).fetchone():ml.add_object(store,'analysis',payload,baseline['source_hash'],baseline['id'],oid);ml.event(store,oid,'succeeded');store.db.commit()
 return dict(id=oid,**payload)

@router.post('/intraday-revisions')
def create_revision(b:RevisionCommand,request:Request,store:Store=Depends(store_dep)):
 access(request)
 if request.headers.get('origin') and urlsplit(request.headers['origin']).netloc!=request.headers.get('host'):raise HTTPException(403,'请从本站操作')
 if not b.actor.strip() or len(b.reason.strip())<10:raise ValueError('请填写操作人及修订依据')
 return project(store,b)

@router.get('/intraday-revisions/{oid}')
def revision(oid:str,request:Request,trading_date:str,store:Store=Depends(store_dep)):
 access(request);obj=ml.get_object(store,oid,'analysis');p=obj['payload']
 if p.get('protocol')!='cutoff_projection_v1' or p['date']!=trading_date:raise ValueError('所选修订不属于当前业务日期')
 return dict(id=oid,**p)
