import {useRef,useState} from 'react';
import {fmt} from './api';
import SimulationDialog from './SimulationDialog';
import './styles/simulation-supply.css';

export type SupplyField={name:string;time:string;actual:number|null;source_reference:number|null;unit:string;visible:boolean};
const names=['光伏','直调负荷','风电','联络线','核电','自备机组','地方电厂','抽蓄'];
export function supplyComparisons(fields:SupplyField[],hourly:boolean){
 const expected=hourly?4:1;
 return names.map(name=>{
  const source=fields.filter(f=>f.name===name);
  const unique=new Set(source.map(f=>f.time)).size===source.length;
  const coverage=source.filter(f=>f.visible&&typeof f.actual==='number'&&Number.isFinite(f.actual)).length;
  function mean(key:'actual'|'source_reference'){
   if(!unique||source.length!==expected||source.some(f=>!f.visible||typeof f[key]!=='number'||!Number.isFinite(f[key])))return null;
   return source.reduce((sum,f)=>sum+f[key]!,0)/expected;
  }
  const actual=mean('actual'),reference=mean('source_reference');
  const unit=source.length&&source.every(f=>f.unit===source[0].unit)?source[0].unit:'源值（口径待核）';
  const status=!source.length?'暂无原始记录':!unique?'重复区间待核':source.every(f=>!f.visible)?'尚未到可见时刻':coverage!==expected?'实际区间不完整':actual===null?'实际区间待核':reference===null?(name==='抽蓄'?'原文件无参考预测':'参考值不完整'):'已配对';
  return {name,actual,reference,unit,coverage,expected,status,delta:actual!==null&&reference!==null?actual-reference:null};
 });
}
type Item=ReturnType<typeof supplyComparisons>[number];
function extent(items:Item[]){
 const values=items.flatMap(r=>[r.actual,r.reference]).filter((v):v is number=>v!==null);
 const min=Math.min(0,...values),max=Math.max(0,...values);
 return {min,max:max===min?min+1:max};
}
export default function SimulationSupplyComparison({fields,hourly,interval,choose,compact=true}:{fields:SupplyField[];hourly:boolean;interval:string;choose:(name:string)=>void;compact?:boolean}){
 const [expanded,setExpanded]=useState(false);const entry=useRef<HTMLButtonElement>(null);
 const rows=supplyComparisons(fields,hourly),known=rows.filter(r=>r.unit==='MW'),scale=extent(known);
 const paired=rows.filter(r=>r.delta!==null).length;
 if(compact)return <>
  <section className="supply-summary" aria-label="所选区间市场背景摘要">
   <header><h3>同期市场背景</h3><span>{hourly?'小时均值':'15分钟'}</span></header>
   <p>源文件参考与实际对照</p>
   <div className="supply-summary-labels"><span>功率 / MW</span><span>源参考</span><span>实际</span></div>
   {rows.slice(0,3).map(row=><button type="button" key={row.name} className="supply-summary-row" onClick={()=>choose(row.name)} aria-label={`${row.name}，源参考${fmt(row.reference,2)}，实际${fmt(row.actual,2)} MW，${row.status}，核对原值`}>
    <span>{row.name}</span><span>{fmt(row.reference,1)}</span><strong>{fmt(row.actual,1)}</strong>
   </button>)}
   <button type="button" ref={entry} className="supply-summary-open" onClick={()=>setExpanded(true)}>查看八类背景对照 <span>{paired}/8项可配对</span></button>
   <small>同期背景不等于模型输入或贡献。</small>
  </section>
  {expanded&&<SimulationDialog title="所选时段 · 市场背景对照" close={()=>setExpanded(false)}><SimulationSupplyComparison compact={false} fields={fields} hourly={hourly} interval={interval} choose={name=>{setExpanded(false);requestAnimationFrame(()=>{entry.current?.focus();choose(name);});}}/></SimulationDialog>}
 </>;
 return <section className={'simulation-supply-comparison'+(compact?' supply-compact':'')} aria-label="所选区间供需背景对照">
  <header><div><h3>这个时段的市场背景</h3><p>{interval} · {hourly?'完整四季度均值':'15分钟原值'}</p></div><span>{paired}/{rows.length}项可配对</span></header>
  <div className="supply-comparison-legend"><span><i className="supply-reference-marker"/>源文件参考</span><span><i className="supply-actual-marker"/>源实际</span><span>差值＝实际－源参考</span></div>
  <p className="supply-comparison-note">用于核对同期背景；源文件参考不是本系统模型预测，也不表示模型贡献。</p>
  <div className="supply-comparison-labels" aria-hidden="true"><span>数据类别</span><span>同区间对照</span><span>源参考 / 实际</span><span>差值</span></div>
  {rows.map((row,i)=>{
   const range=row.unit==='MW'?scale:extent([row]);
   const x=(v:number)=>12+(v-range.min)/(range.max-range.min)*216;
   const numeric=row.actual!==null||row.reference!==null;
   const label=`${row.name}，${row.unit}，源参考${row.reference===null?'暂无':fmt(row.reference,2)}，实际${row.actual===null?'暂无':fmt(row.actual,2)}，${row.status}，查看对应原始数据`;
   return <div key={row.name}>
    {(i===0||i===3)&&<p className="supply-comparison-group">{i===0?'功率数据 · 三行共用MW尺度':'其他源值 · 各行独立尺度，单位及边界待核'}</p>}
    <button type="button" className="supply-comparison-row" aria-label={label} onClick={()=>choose(row.name)}>
     <span className="supply-comparison-name"><strong>{row.name}</strong><small>{row.unit}</small></span>
     <span className="supply-comparison-plot">{numeric?<><svg viewBox="0 0 240 42" aria-hidden="true"><line className="supply-track" x1="12" y1="21" x2="228" y2="21"/>{range.min<0&&<line className="supply-zero" x1={x(0)} x2={x(0)} y1="10" y2="32"/>}{row.actual!==null&&row.reference!==null&&<line className="supply-gap" x1={x(row.reference)} x2={x(row.actual)} y1="21" y2="21"/>}{row.reference!==null&&<circle className="supply-reference" cx={x(row.reference)} cy="21" r="5"/>}{row.actual!==null&&<path className="supply-actual" d={`M${x(row.actual)} 14 l7 7 -7 7 -7 -7 Z`}/>}</svg><span className="supply-scale-labels"><small>{fmt(range.min,0)}</small><small>{fmt(range.max,0)}</small></span></>:<span className="supply-no-values">{row.status}</span>}</span>
     <span className="supply-comparison-values"><span>{fmt(row.reference,2)}</span><strong>{fmt(row.actual,2)}</strong></span>
     <span className="supply-comparison-delta"><strong>{row.delta===null?'—':(row.delta>0?'+':'')+fmt(row.delta,2)}</strong><small>{row.status==='已配对'?'查看原值':row.status}</small></span>
    </button>
   </div>;
  })}
  <p className="supply-comparison-note">点选任意类别核对原值。空缺不补零，负值保留；各类别不相加为总供给。</p>
 </section>;
}
