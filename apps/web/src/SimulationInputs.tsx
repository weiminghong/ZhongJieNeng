import {useEffect,useState} from 'react';
import {fmt,useResource} from './api';
import {Status} from './components';
import Chart,{baseOption,color} from './Chart';
import type {Theme} from './types';
import BusinessTable from './BusinessTable';
import SimulationDetailPane from './SimulationDetailPane';
import {cutoffQuery} from './simulationTime';
type Feature={position:number;name:string;group:string;value:number|null};
type Lineage={verified:boolean;formula:string;input_value?:number|null;unit?:string;target_start?:string;components?:{day:string;slot:number;time:string|null;value:number|null}[];rows:{day:string;start:string|null;end:string|null;name:string;unit:string;value:string|null;source_line:number|null;visible:boolean}[]};
export default function SimulationInputs({day,until,task,slot,run,features,modelName,theme,close}:{day:string;until:string;task:string;slot:number;run:string;features:Feature[];modelName:string;theme:Theme;close:()=>void}){
 const groups=[...new Set(features.map(f=>f.group||'目标历史与统计'))];
 const startSlot=['da_price_reference','prebid_spread_reference','intraday_spread_reference'].includes(task)?slot-3:slot;
 const [family,setFamily]=useState('目标历史与统计'),[position,setPosition]=useState(1),[search,setSearch]=useState(''),[page,setPage]=useState(0),[complete,setComplete]=useState(false),[raw,setRaw]=useState(false);
 const group=groups.includes(family)?family:groups[0];
 const items=features.filter(f=>(f.group||'目标历史与统计')===group&&f.name.includes(search));
 const feature=items.find(f=>f.position===position)||items[0];
 useEffect(()=>{setPage(0);setRaw(false);},[family,search]);
 const params=new URLSearchParams({day,task_id:task,slot:String(slot),run_id:run,position:String(feature?.position||1),...cutoffQuery(until.includes('T')?until:day+'T'+until)});
 const state=useResource<Lineage>(feature?'/api/v1/simulation/input-lineage?'+params:null,0);
 const d=state.data,components=d?.components||[],values=components.filter(c=>c.value!==null),mean=values.length?values.reduce((a,b)=>a+b.value!,0)/values.length:null;
 const single=components.length===1?components[0]:null;
 return <SimulationDetailPane title="本次预测参考了什么" close={close}>
  <div className="simulation-input-heading"><span>{day} · {String(Math.floor(startSlot/4)).padStart(2,'0')}:{String(startSlot%4*15).padStart(2,'0')}</span><strong>{modelName}</strong><button onClick={()=>setComplete(v=>!v)}>{complete?'返回输入分析':'完整保存记录（'+features.length+'项）'}</button></div>
  {complete?<BusinessTable><thead><tr><th>顺序</th><th>输入含义</th><th>保存数值</th><th>分类</th></tr></thead><tbody>{features.map(f=><tr key={f.position}><td>{f.position}</td><td>{f.name}</td><td>{fmt(f.value,4)}</td><td>{f.group}</td></tr>)}</tbody></BusinessTable>:<>
  <nav className="simulation-input-groups" aria-label="模型输入分组">{groups.map(g=><button key={g} aria-pressed={group===g} onClick={()=>setFamily(g)}>{g}<small>{features.filter(f=>f.group===g).length}项</small></button>)}</nav>
  <div className="simulation-input-workspace"><aside><input aria-label="搜索当前组输入" type="search" placeholder="搜索输入含义" value={search} onChange={e=>setSearch(e.target.value)}/>{items.slice(page*5,page*5+5).map(f=><button key={f.position} aria-pressed={feature?.position===f.position} onClick={()=>{setPosition(f.position);setRaw(false);}}><span>{f.name}</span><strong>{fmt(f.value,3)}</strong></button>)}{!items.length&&<p>本组没有匹配输入。</p>}{items.length>5&&<nav className="business-table-pages" aria-label="输入项独立分页"><button disabled={!page} onClick={()=>setPage(p=>p-1)}>上一页</button><span>{page+1}/{Math.ceil(items.length/5)}</span><button disabled={(page+1)*5>=items.length} onClick={()=>setPage(p=>p+1)}>下一页</button></nav>}</aside>
  <section aria-label="输入来源与计算窗口"><Status loading={state.loading} error={state.error}/>{feature&&<><h3>{feature.name}</h3><div className="simulation-input-saved">保存输入 <strong>{fmt(feature.value,4)}</strong></div></>}{d&&<><p>{d.formula}</p>{!d.verified?<p>保存值仍保留，暂不能核验组成。</p>:<>
   {single?<div className="simulation-history-link"><div><span>预测目标区间</span><strong>{d.target_start?.replace('T',' ').slice(0,16)}</strong></div><span aria-hidden="true">←</span><div><span>实际参考历史</span><strong>{single.time?.replace('T',' ').slice(0,16)}</strong><b>{fmt(single.value,3)} {d.unit}</b></div></div>:components.length?<><div className="simulation-input-window-summary"><span>{components[0].day} — {components.at(-1)?.day}</span><span>可用 {values.length}/{components.length} 点</span><span>窗口均值 {fmt(mean,3)} {d.unit}</span></div><Chart theme={theme} label="模型输入的历史窗口" option={()=>({...baseOption(),grid:{left:65,right:20,top:35,bottom:58},xAxis:{type:'category',data:components.map(c=>c.time?.slice(5,16).replace('T',' ')||c.day),axisLabel:{rotate:0,interval:Math.max(0,Math.floor(components.length/6)-1)}},yAxis:{type:'value',name:d.unit,scale:true},series:[{name:'参与历史值',type:components.length>8?'line':'bar',showSymbol:components.length<=8,itemStyle:{color:color('primary')},data:components.map(c=>c.value),markPoint:{symbolSize:25,label:{show:true,formatter:'峰'},data:d.formula.includes('峰值')?[{name:'历史窗口峰值',type:'max'}]:[]},markLine:{silent:true,symbol:'none',data:mean===null?[]:[{yAxis:mean,label:{formatter:'窗口均值',position:'insideEndTop'},lineStyle:{color:color('data'),type:'dashed'}}]}}]})}/></>:<div className="simulation-cycle-context"><strong>{day} · {String(Math.floor(startSlot/4)).padStart(2,'0')}:{String(startSlot%4*15).padStart(2,'0')}</strong><p>由该日期或区间的周期位置计算，不对应观测源行。</p></div>}
   {!!d.rows.length&&<><button className="simulation-text-button" onClick={()=>setRaw(v=>!v)}>{raw?'返回窗口概览':'核对组成原值'}</button>{raw&&<BusinessTable><thead><tr><th>源日期与区间</th><th>源字段</th><th>原值</th><th>原件位置</th></tr></thead><tbody>{d.rows.map((r,i)=><tr key={i}><td>{r.day} {r.start?.slice(11,16)}—{r.end?.slice(11,16)}</td><td>{r.name}</td><td>{r.visible?r.value===null||r.value===''?'原始为空':r.value:'不可用'} {r.unit}</td><td>{r.source_line===null?'—':'第'+r.source_line+'行'}</td></tr>)}</tbody></BusinessTable>}</>}
  </>}</>}</section></div></>}
 </SimulationDetailPane>;
}
