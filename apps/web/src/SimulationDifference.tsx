import Chart,{baseOption,color} from './Chart';
import type {Theme} from './types';
import {simTime} from './simulationTypes';
type Point={slot:number;target_start:string;prediction:number;reference_value:number|null;model_error?:number|null;reference_error?:number|null};
export default function SimulationDifference({rows,review,theme,unit,select,revision=false}:{rows:Point[];review:boolean;theme:Theme;unit:string;revision?:boolean;select:(slot:number)=>void}){
 const points=rows.filter(p=>review?p.model_error!=null&&p.reference_error!=null:p.reference_value!=null&&p.reference_value!==p.prediction);
 if(!points.length)return <p className="simulation-difference-empty">{review?'当前范围没有共同有效实绩，暂不能判断修改效果。':revision?'本次模型未产生非零修订差量。':'本任务尚无人工调整。'}</p>;
 return <section className="simulation-difference" aria-label={review?'同点修改效果':revision?'本次修订差量':'人工修改差量'}><h3>{review?'同点误差改变':revision?'本次真实修订差量':'人工修改改变了哪里'}</h3><Chart theme={theme} label={review?'同样本采用误差减模型误差':revision?'修订输出减日前基线':'人工参考减模型预测'} onPoint={i=>points[i]&&select(points[i].slot)} option={()=>({...baseOption(),grid:{left:64,right:20,top:35,bottom:30},xAxis:{type:'category',data:points.map(simTime)},yAxis:{type:'value',name:unit},series:[{type:'bar',name:review?'绝对误差改变':revision?'相对基线差量':'相对模型差量',barMaxWidth:26,data:points.map(p=>{const value=review?Math.abs(p.reference_error!)-Math.abs(p.model_error!):p.reference_value!-p.prediction;return {value,itemStyle:{color:color(review&&value<0?'success':value>0?'warning':'data')}};})}]})}/><p>{review?'负值：采用参考误差减少；正值：误差增加。只比较共同有效时段。':revision?'修订输出减日前基线；未支持的未来窗口不计作新模型输出。':'每根柱对应实际人工修改；点击定位同一时段。'}</p></section>;
}
