import type {EPlan,EReview,ReviewSample} from './energyTypes';

export type ReviewBusinessTarget='power'|'day_price'|'rt_price'|'spread';
export type ReviewBusinessSample=ReviewSample&{
 day_price_actual?:number|null;rt_price_actual?:number|null;
 power_residual_prediction?:number|null;power_residual_actual?:number|null;
};
export type ReviewBusinessStats={count:number;mae:number|null;rmse:number|null;bias:number|null};
export type ReviewBusinessRow={
 start:string;end:string;actual:number|null;baseline:number|null;updated:number|null;model:number|null;adopted:number|null;
 residual:number|null;manualDelta:number|null;manualReason:string;reason:string|null;
 dayError:number|null;spreadError:number|null;updatedError:number|null;decomposition:'available'|'inconsistent'|'missing';
};
export type ReviewBusinessPair={
 key:string;name:string;leftName:string;rightName:string|null;leftRole:'baseline'|'updated'|'model'|'adopted';rightRole:'updated'|'adopted'|null;
 rows:{start:string;end:string;actual:number;left:number;right:number|null;leftError:number;rightError:number|null;absoluteErrorChange:number|null}[];
 left:ReviewBusinessStats;right:ReviewBusinessStats|null;maeChange:number|null;improved:number;degraded:number;unchanged:number;missing:string;
};
export type ReviewBusinessTargetReport={
 key:ReviewBusinessTarget;name:string;unit:string;actualName:string;rows:ReviewBusinessRow[];pairs:ReviewBusinessPair[];defaultPair:string;
 actualCount:number;missingCount:number;direction:{count:number;correct:number;neutral:number;accuracy:number|null;basis:string}|null;
};
export type ReviewBusinessRequirement={name:string;state:'ready'|'reference'|'missing';detail:string};
export type ReviewBusinessReport={
 state:'ready'|'no_review'|'unarchived'|'mismatch';problem:string;expected:number;pairedIntervals:number;
 targets:Record<ReviewBusinessTarget,ReviewBusinessTargetReport>;inputs:ReviewBusinessRequirement[];
 settlement:ReviewBusinessRequirement[];formalAmounts:{name:string;value:null;unit:string}[];
 research:{powerIntervals:number;priceIntervals:number;ready:boolean};
 stages:{id:string|null;name:string;observedUntil:string;count:number|null;snapshotCount:number;selected:boolean}[];
};

export const reviewBusinessTargets:{key:ReviewBusinessTarget;name:string}[]=[
 {key:'power',name:'功率'},{key:'day_price',name:'日前价格'},{key:'rt_price',name:'实时参考价'},{key:'spread',name:'直接价差'},
];
const number=(value:unknown):number|null=>typeof value==='number'&&Number.isFinite(value)?value:null;
const time=(value:unknown)=>typeof value==='string'&&/(?:[zZ]|[+-]\d{2}:\d{2})$/.test(value)&&Number.isFinite(Date.parse(value))?Date.parse(value):null;
const equal=(left:number,right:number)=>Math.abs(left-right)<=1e-8+1e-10*Math.max(Math.abs(left),Math.abs(right));
const mean=(values:number[])=>values.length?values.reduce((sum,value)=>sum+value/values.length,0):null;
const missingStats=():ReviewBusinessStats=>({count:0,mae:null,rmse:null,bias:null});

export function reviewBusinessStats(values:{prediction:number;actual:number}[]):ReviewBusinessStats{
 const errors=values.map(v=>v.prediction-v.actual).filter(Number.isFinite);
 if(!errors.length)return missingStats();
 const max=Math.max(...errors.map(Math.abs));
 return {count:errors.length,mae:mean(errors.map(Math.abs)),rmse:max===0?0:Math.sqrt(mean(errors.map(e=>(e/max)**2))!)*max,bias:mean(errors)};
}

function makePair(rows:ReviewBusinessRow[],key:string,name:string,leftName:string,rightName:string|null,leftRole:ReviewBusinessPair['leftRole'],rightRole:ReviewBusinessPair['rightRole']):ReviewBusinessPair{
 const paired:ReviewBusinessPair['rows']=[];
 for(const row of rows){
  const left=row[leftRole],right=rightRole?row[rightRole]:null;
  if(row.reason||row.actual===null||left===null||rightRole&&right===null)continue;
  const leftError=left-row.actual,rightError=right===null?null:right-row.actual;
  if(!Number.isFinite(leftError)||rightError!==null&&!Number.isFinite(rightError))continue;
  paired.push({start:row.start,end:row.end,actual:row.actual,left,right,leftError,rightError,absoluteErrorChange:rightError===null?null:Math.abs(rightError)-Math.abs(leftError)});
 }
 const left=reviewBusinessStats(paired.map(r=>({prediction:r.left,actual:r.actual}))),right=rightRole?reviewBusinessStats(paired.map(r=>({prediction:r.right!,actual:r.actual}))):null;
 return {key,name,leftName,rightName,leftRole,rightRole,rows:paired,left,right,maeChange:right&&right.mae!==null&&left.mae!==null?right.mae-left.mae:null,
  improved:paired.filter(r=>r.absoluteErrorChange!==null&&r.absoluteErrorChange<0).length,degraded:paired.filter(r=>r.absoluteErrorChange!==null&&r.absoluteErrorChange>0).length,unchanged:paired.filter(r=>r.absoluteErrorChange===0).length,
  missing:paired.length?'':'所选快照没有该目标的共同完整样本；缺测、未揭示或缺预测均不记为零误差。'};
}

function snapshotBinding(plan:EPlan,review:EReview|null):{state:ReviewBusinessReport['state'];problem:string}{
 if(!plan.archive)return {state:'unarchived',problem:'先确认归档本版，再对固定采用值进行复盘。'};
 if(!review)return {state:'no_review',problem:'请选择一份已保存的观察快照；当前不自动改用最新复盘。'};
 const scope=review as EReview&{plan_id?:string;source_id?:string;mode?:string};
 if(scope.plan_id&&scope.plan_id!==plan.id||scope.source_id&&scope.source_id!==plan.source_id||scope.mode&&scope.mode!==plan.mode||!plan.reviews.some(r=>r.id===review.id)||time(review.observed_until)===null){
  return {state:'mismatch',problem:'所选复盘与归档版本或观察范围不一致，请返回对应记录选择。'};
 }
 return {state:'ready',problem:''};
}

function actual(sample:ReviewBusinessSample,target:ReviewBusinessTarget,purpose:string):number|null{
 if(target==='power')return number(sample.pv_actual);
 if(target==='day_price')return number(sample.day_price_actual===undefined&&purpose==='day_ahead'?sample.price_actual:sample.day_price_actual);
 if(target==='rt_price')return number(sample.rt_price_actual===undefined&&purpose==='intraday'?sample.price_actual:sample.rt_price_actual);
 return number(sample.spread_actual);
}

function targetRows(plan:EPlan,review:EReview|null,target:ReviewBusinessTarget,valid:boolean):ReviewBusinessRow[]{
 const samples=(review?.samples||[]) as ReviewBusinessSample[],occurrences=new Map<number,number>(),byTime=new Map<number,ReviewBusinessSample>();
 for(const sample of samples){const stamp=time(sample.start);if(stamp!==null){occurrences.set(stamp,(occurrences.get(stamp)||0)+1);byTime.set(stamp,sample);}}
 const observed=time(review?.observed_until);
 return [...plan.points].sort((a,b)=>(time(a.start)??0)-(time(b.start)??0)).map(point=>{
  const stamp=time(point.start),sample=stamp===null?undefined:byTime.get(stamp),end=time(point.end);
  let reason:string|null=!valid?'尚未选择匹配的固定观察快照':stamp===null||end===null?'原区间时间无效':!sample?'该快照未包含此区间':occurrences.get(stamp)!==1?'同一时段重复，不任选一条配对':time(sample.end)!==end?'快照与归档区间不一致':observed===null||end>observed?'尚未到完整观察区间':null;
  const fields=['baseline_pv','updated_pv','model_pv','pv','baseline_price','updated_price','model_price','price','spread'] as const;
  if(!reason&&sample&&fields.some(key=>sample[key]!==undefined&&point[key]!==undefined&&sample[key]!==point[key]))reason='快照参考值与所选归档不一致';
  const power=target==='power',spread=target==='spread';
  const baseline=number(sample?.[power?'baseline_pv':'baseline_price']);
  const updated=number(sample?.[power?'updated_pv':'updated_price']);
  const model=number(sample?.[power?'model_pv':'model_price']);
  const adopted=number(sample?.[power?'pv':'price']);
  const observedValue=!reason&&sample?actual(sample,target,plan.purpose):null;
  const modelValue=spread?number(sample?.spread):target==='day_price'?baseline:model;
  const adoptedValue=spread?null:target==='day_price'&&plan.purpose!=='day_ahead'||target==='rt_price'&&plan.purpose!=='intraday'?null:adopted;
  const leftValue=spread?modelValue:baseline;
  const day=number(sample?.day_price_actual===undefined&&plan.purpose==='day_ahead'?sample?.price_actual:sample?.day_price_actual),rt=number(sample?.rt_price_actual===undefined&&plan.purpose==='intraday'?sample?.price_actual:sample?.rt_price_actual),actualSpread=number(sample?.spread_actual),predictedSpread=number(sample?.spread);
  const dayError=!power&&!reason&&baseline!==null&&day!==null?baseline-day:null,spreadError=!power&&!reason&&predictedSpread!==null&&actualSpread!==null?predictedSpread-actualSpread:null,updatedError=!power&&!reason&&updated!==null&&rt!==null?updated-rt:null;
  const decomposition=dayError!==null&&spreadError!==null&&updatedError!==null?equal(dayError+spreadError,updatedError)?'available':'inconsistent':'missing';
  const manual=sample?.manual?.[power?'pv':'price'];
  return {start:point.start,end:point.end,actual:observedValue,baseline:leftValue,updated:spread?null:updated,model:modelValue,adopted:adoptedValue,
   residual:power?number(sample?.power_residual_prediction):predictedSpread,manualDelta:modelValue!==null&&adoptedValue!==null?adoptedValue-modelValue:null,manualReason:typeof manual?.reason==='string'?manual.reason:'',
   reason:reason||(!sample||observedValue===null?'原快照未保存该目标的合格独立实际':null),dayError,spreadError,updatedError,decomposition};
 });
}

function targetReport(plan:EPlan,review:EReview|null,key:ReviewBusinessTarget,valid:boolean):ReviewBusinessTargetReport{
 const names={power:'功率',day_price:'日前价格',rt_price:'实时参考价',spread:'直接价差'},actualNames={power:'实际功率（原模型负值截零口径）',day_price:'独立日前实际价格',rt_price:'独立实时实际价格',spread:'实际实时减日前价差'};
 const rows=targetRows(plan,review,key,valid),pairs:ReviewBusinessPair[]=[];
 if(key==='power'){
  pairs.push(makePair(rows,'self','日前自评','日前基线',null,'baseline',null),makePair(rows,'revision','日前与日内对照','日前基线','日内更新','baseline','updated'),makePair(rows,'manual','模型与采用对照','原模型参考','人工采用','model','adopted'));
 }else if(key==='day_price'){
  pairs.push(makePair(rows,'self','日前自评','日前模型价格',null,'baseline',null));
  if(plan.purpose==='day_ahead')pairs.push(makePair(rows,'manual','模型与采用对照','日前模型价格','人工采用价格','model','adopted'));
 }else if(key==='rt_price'){
  pairs.push(makePair(rows,'revision','同一实时目标对照','日前价作实时参考','日内实时参考','baseline','updated'));
  if(plan.purpose==='intraday')pairs.push(makePair(rows,'manual','模型与采用对照','原模型实时参考','人工采用实时价','model','adopted'));
 }else pairs.push(makePair(rows,'self','直接价差自评','价差模型输出',null,'model',null));
 const preferred=key==='power'?(plan.purpose==='day_ahead'?'self':'revision'):pairs[0].key;
 const defaultPair=pairs.find(p=>p.key===preferred&&p.rows.length)?.key||pairs.find(p=>p.rows.length)?.key||preferred;
 let direction:ReviewBusinessTargetReport['direction']=null;
 if(key==='spread'){
  const qualified=rows.filter(r=>!r.reason&&r.actual!==null&&r.model!==null),policy=review?.metrics.project_metrics?.spread_direction;
  const declared=number(policy?.neutral_threshold),threshold=declared!==null&&declared>=0&&!!policy?.basis?.trim()?declared:0;
  const neutral=qualified.filter(r=>Math.abs(r.actual!)<=threshold||Math.abs(r.model!)<=threshold).length;
  const directional=qualified.filter(r=>Math.abs(r.actual!)>threshold&&Math.abs(r.model!)>threshold),correct=directional.filter(r=>Math.sign(r.actual!)===Math.sign(r.model!)).length;
  direction={count:directional.length,correct,neutral,accuracy:directional.length?correct/directional.length*100:null,basis:threshold>0?'采用本快照明确登记的中性阈值及依据：'+policy!.basis:'仅将原始零值列为中性；未默认筛除小幅非零价差。'};
 }
 return {key,name:names[key],unit:key==='power'?'MW':'美元/MWh',actualName:actualNames[key],rows,pairs,defaultPair,actualCount:rows.filter(r=>!r.reason&&r.actual!==null).length,missingCount:rows.filter(r=>!!r.reason).length,direction};
}

export function buildEnergyReviewBusiness(plan:EPlan,review:EReview|null):ReviewBusinessReport{
 const binding=snapshotBinding(plan,review),valid=binding.state==='ready';
 const targets=Object.fromEntries(reviewBusinessTargets.map(({key})=>[key,targetReport(plan,review,key,valid)])) as Record<ReviewBusinessTarget,ReviewBusinessTargetReport>;
 const pairedIntervals=plan.points.filter(p=>Object.values(targets).some(t=>t.rows.some(r=>r.start===p.start&&!r.reason&&r.actual!==null))).length;
 const powerIntervals=plan.points.filter(p=>number(p.pv)!==null&&p.pv!>=0&&time(p.start)!==null&&time(p.end)!==null&&time(p.end)!>time(p.start)!).length;
 const priceIntervals=plan.points.filter(p=>number(p.pv)!==null&&p.pv!>=0&&number(p.price)!==null&&time(p.start)!==null&&time(p.end)!==null&&time(p.end)!>time(p.start)!).length;
 const inputs:ReviewBusinessRequirement[]=[
  {name:'固定归档版本',state:plan.archive?'ready':'missing',detail:plan.archive?'第'+plan.version+'版 · 原预测与人工采用保持固定':'尚未归档，不作为固定采用复盘'},
  {name:'所选观察快照',state:valid?'ready':'missing',detail:valid?review!.observed_until.slice(0,16).replace('T',' ')+' UTC':binding.problem},
  {name:'合格独立实际',state:pairedIntervals?'ready':'missing',detail:pairedIntervals?pairedIntervals+'个完整区间有独立实际；模型共同样本另计':'当前范围没有可用于评价的独立完整实际'},
  {name:'逐时生效执行映射',state:'missing',detail:'当前是所选归档版本研究复盘，未提供全日各区间正式执行采用映射'},
 ];
 const settlement:ReviewBusinessRequirement[]=[
  {name:'固定采用与观察范围',state:valid?'reference':'missing',detail:valid?'已有本版研究参考与所选复盘；不等于市场接受':'需明确固定方案与观察快照'},
  {name:'主体、权益与账期',state:'missing',detail:'未绑定可用于正式核定的主体资格、权益归属和账期'},
  {name:'申报与平台接受回执',state:'missing',detail:'工作台归档不代表市场已接受，缺申报及修订回执'},
  {name:'日前／实时出清清单',state:'missing',detail:'现有价格用于研究配对，未绑定正式清算量价清单'},
  {name:'独立计量及修订依据',state:'missing',detail:'功率乘区间时长只是估算，不能替代计量电量'},
  {name:'合同、规则与费用口径',state:'missing',detail:plan.money?.missing?.length?plan.money.missing.join('、'):'缺经核验的合同权益、适用规则、费用及已含费用关系'},
  {name:'账单、补退与人工对账',state:'missing',detail:'未绑定正式账单和调整单，不能宣布对账一致'},
  {name:'企业A/B/C收益基准',state:'missing',detail:'未绑定同条件企业原预测与原策略，不核定三组间收益提升'},
 ];
 const dayStart=time(plan.day+'T00:00:00Z');
 const stageCandidates=plan.reviews.flatMap(snapshot=>{
  const observed=time(snapshot.observed_until),offset=dayStart!==null&&observed!==null?(observed-dayStart)/3600000:null;
  if(offset===null||![12,18,24].includes(offset))return [];
  const result=snapshotBinding(plan,snapshot);
  if(result.state!=='ready')return [];
  const rows=targetRows(plan,snapshot,'power',true),prices=targetRows(plan,snapshot,plan.purpose==='day_ahead'?'day_price':'rt_price',true);
  const count=plan.points.filter(p=>[rows,prices].some(items=>items.some(r=>r.start===p.start&&!r.reason&&r.actual!==null))).length;
  return count?[{id:snapshot.id,name:offset+':00观察快照',observedUntil:snapshot.observed_until,count,selected:snapshot.id===review?.id}]:[];
 }).sort((a,b)=>(time(a.observedUntil)??0)-(time(b.observedUntil)??0));
 const stageTimes=Array.from(new Set(stageCandidates.map(s=>time(s.observedUntil))));
 const stages=stageTimes.map(stamp=>{
  const matching=stageCandidates.filter(s=>time(s.observedUntil)===stamp),selected=matching.find(s=>s.selected),one=selected||(matching.length===1?matching[0]:null);
  return {id:one?.id||null,name:matching[0].name,observedUntil:matching[0].observedUntil,count:one?.count??null,snapshotCount:matching.length,selected:!!selected};
 });
 return {...binding,expected:plan.points.length,pairedIntervals,targets,inputs,settlement,
  formalAmounts:['归属毛额','费用与扣款','结算净额','账单差额'].map(name=>({name,value:null,unit:'美元'})),
  research:{powerIntervals,priceIntervals,ready:!!plan.archive&&powerIntervals>0},stages};
}
