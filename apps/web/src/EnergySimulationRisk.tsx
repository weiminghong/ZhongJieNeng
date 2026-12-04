import {useEffect,useMemo,useState} from 'react';
import {ChevronLeft,ChevronRight} from 'lucide-react';
import {fmt} from './api';
import {Pages} from './EnergyDetail';
import type {EContext,Module} from './energyTypes';
import type {AdoptedRisk,AdoptedWarning} from './EnergyAdoptedRisk';
import './styles/energy-simulation-risk.css';

type RiskModule=Module|'combined'|'adopted'|null;
type Range={start:string;end:string;points:number};
type Condition=AdoptedWarning&{module?:RiskModule;temporal?:string;evidence_current?:boolean;values?:Record<string,{value:number;unit:string}>;clear_condition?:string};
type Group={key:string;rule:string;module:RiskModule;state:'attention'|'missing';temporal:string;name:string;text:string;keys:string[];ranges:Range[];starts:string[];affected_points:number;representative_start:string|null;transition:'new'|'continuing'|'resolved'};
type RiskPoint={start:string;end:string;pv:number|null;price:number|null;model_pv:number|null;model_price:number|null;baseline_pv:number|null;baseline_price:number|null;spread:number|null;original_model_rt:number|null;business_rt:number|null;price_anchor:{kind:string;value:number|null;name:string}};
type Interval={module:Module;start:string;state:string;name:string;target?:string;lower?:number;upper?:number;unit?:string;notice?:string};
export type SimulationRiskReport=Omit<AdoptedRisk,'warnings'|'resolved'>&{
 protocol:string;warnings:Condition[];resolved:Condition[];groups:Group[];resolved_groups:Group[];
 scope:{simulation_id:string|null;round:number;revision:number;source_id:string;day:string;cutoff:string;business_time:string;purpose:string;context_key:string};
 markers:{start:string;end:string;count:number;missing:boolean;resolved:number;representative_keys:string[]}[];
 metrics:{modules:{module:Module;name:string;execution_state:string;prediction_count:number;future_count:number;expected_future:number;coverage_state:string}[];current_points:RiskPoint[];raw_warning_count:number;group_count:number;affected_points:number;native_intervals:Interval[];history_reference:Record<string,unknown>|null;numeric_state:string;probability:null};
};
type SimContext=EContext&{simulation?:{id:string;round:number;risk?:SimulationRiskReport;business_time?:string}};
const names:Record<Module,string>={pv_day:'日前功率',pv_update:'日内功率修正',price_day:'日前电价',price_update:'价差与实时参考'};

function rangeText(range:Range){return range.start.slice(11,16)+'—'+(range.end.slice(0,10)===range.start.slice(0,10)?'':'次日')+range.end.slice(11,16);}
function RangeBand({group,day,selected}:{group:Group;day:string;selected:string}){
 if(!group.ranges.length)return <span className="esr-scope">全范围</span>;
 const origin=Date.parse(day+'T00:00:00Z'),x=(stamp:string)=>Math.max(0,Math.min(240,(Date.parse(stamp)-origin)/3600000*10));
 return <span className="esr-range"><svg viewBox="0 0 240 18" role="img" aria-label={group.ranges.map(rangeText).join('、')}><rect x="0" y="4" width="240" height="10" className="esr-range-base"/>{group.ranges.map(r=><rect key={r.start} x={x(r.start)} y="4" width={Math.max(1,x(r.end)-x(r.start))} height="10" className={'esr-range-value '+(group.state==='missing'?'is-missing':'')+(group.temporal==='past_unresolved'?' is-past':'')}/>)}{selected.slice(0,10)===day&&<line x1={x(selected)+5} x2={x(selected)+5} y1="1" y2="17" className="esr-range-selected"/>}</svg><small>{group.affected_points}小时</small></span>;
}

export default function EnergySimulationRisk({ctx,module,selected,choose,report:provided,openInputs,openPlan}:{ctx:EContext;module:Module;selected:string;choose:(start:string)=>void;report?:SimulationRiskReport;openInputs?:()=>void;openPlan?:()=>void}){
 const sim=(ctx as SimContext).simulation,data=provided||sim?.risk;
 const [all,setAll]=useState(false),[resolved,setResolved]=useState(false),[chosen,setChosen]=useState(''),[page,setPage]=useState(0);
 const groups=useMemo(()=>{const base=resolved?data?.resolved_groups||[]:data?.groups||[];return all?base:base.filter(g=>!g.module||g.module==='combined'||g.module==='adopted'||g.module===module);},[data,module,all,resolved]);
 useEffect(()=>{const i=groups.findIndex(g=>g.starts.includes(selected));setChosen(i>=0?groups[i].key:groups[0]?.key||'');setPage(i>=0?Math.floor(i/5):0);},[selected,data?.reference_digest,module,all,resolved]);
 if(!data)return <section className="energy-section esr-empty" aria-label="本轮风险"><h3>本轮风险</h3><p>当前轮次尚无风险核对结果，不能据此判断风险较低。</p>{openInputs&&<button onClick={openInputs}>核对本轮输入与回执</button>}</section>;
 const stale=!!sim&&(data.scope.simulation_id!==sim.id||data.scope.round!==sim.round||data.scope.context_key!==ctx.context_key);
 if(stale)return <section className="energy-section esr-empty" role="status"><h3>正在核对当前轮次风险</h3><p>已保存的旧风险仍属于原版本，不替换为当前时段的结果。</p></section>;
 const pages=Math.max(1,Math.ceil(groups.length/5)),current=Math.min(page,pages-1),group=groups.find(g=>g.key===chosen)||groups[0];
 const conditions=resolved?data.resolved:data.warnings,raw=conditions.find(w=>group?.keys.includes(w.key)&&w.start===selected)||conditions.find(w=>group?.keys.includes(w.key));
 const point=data.metrics.current_points.find(p=>p.start===selected),focus=group?.starts||[],at=focus.indexOf(selected);
 const native=data.metrics.native_intervals.find(p=>p.module===module&&p.start===selected&&p.state==='available');
 const duplicateNames=new Set(module.startsWith('pv')?['日前功率基线','当前功率采用']:module==='price_update'?['原模型实时采用值','业务锚定参考','价格锚点','当前价格采用']:['价格锚点','当前价格采用']);
 const conditionValues=Object.entries(raw?.values||{}).filter(([name])=>resolved||raw?.evidence_current===false||!duplicateNames.has(name));
 const total=data.groups.length,other=total-(data.groups.filter(g=>!g.module||g.module==='combined'||g.module==='adopted'||g.module===module).length);
 function pick(g:Group){setChosen(g.key);if(g.representative_start&&!g.starts.includes(selected))choose(g.representative_start);}
 return <section className="energy-section energy-simulation-risk" aria-label="本轮风险与处置">
  <header className="esr-heading"><div><h3>本轮风险 · {names[module]}</h3><span>第{data.scope.round}轮 · {data.scope.business_time.slice(11,16)} UTC</span></div><div className="esr-summary"><b>{total}类待核对</b><span>{data.metrics.affected_points}个小时</span>{!data.analysis_current&&<span className="esr-incomplete">采用值已变，文字待重新研判</span>}</div></header>
  <nav className="energy-tabs esr-tabs" aria-label="风险查看范围"><button aria-current={!all&&!resolved?'page':undefined} onClick={()=>{setAll(false);setResolved(false);}}>当前任务</button><button aria-current={all&&!resolved?'page':undefined} onClick={()=>{setAll(true);setResolved(false);}}>全部条件 · {total}</button><button aria-current={resolved?'page':undefined} onClick={()=>setResolved(true)}>条件已不触发 · {data.resolved_groups.length}</button></nav>
  <div className="esr-grid"><div className="esr-list">
   <div className="esr-list-title"><b>{resolved?'经新版本数值核验':'按条件合并，同点核对'}</b><span>同类条件的完整记录保留</span></div>
   {groups.length?<><table><thead><tr><th>核对事项</th><th>影响范围 <small>UTC 00—24</small></th><th>状态</th></tr></thead><tbody>{groups.slice(current*5,current*5+5).map(g=><tr key={g.key} aria-selected={group?.key===g.key}><th scope="row"><button onClick={()=>pick(g)} aria-pressed={group?.key===g.key}>{g.name}</button></th><td><RangeBand group={g} day={data.scope.day} selected={selected}/></td><td><span className="esr-state">{resolved?'条件不再触发':g.temporal==='past_unresolved'?'保留过去记录':g.temporal==='not_reassessed'?'未重新覆盖':g.state==='missing'?'缺项待完成':g.transition==='new'?'新增待核对':'持续待核对'}</span></td></tr>)}</tbody></table><Pages page={current} pages={pages} total={groups.length} set={setPage}/></>:<p className="esr-empty-result">{resolved?'当前没有经新版本重算后解除的条件。':other&&!all?'当前任务未触发更多已登记条件，其他任务仍有待核对事项。':'当前未触发已登记的条件，不等于风险为零或模型已经完成。'}</p>}
   <div className="esr-actions">{openInputs&&<button onClick={openInputs}>核对当前输入</button>}{openPlan&&<button className="primary-button" onClick={openPlan}>进入采用方案</button>}<span>处理意见需在对应方案明确确认，不能手工解除条件。</span></div>
  </div><aside className="esr-detail" aria-live="polite">
   <header><div><span>{resolved?'本次条件核对':'当前目标时段'}</span><h3>{selected.slice(11,16)} UTC</h3></div><div className="esr-step"><button aria-label="上一个风险时段" disabled={at<=0} onClick={()=>choose(focus[at-1])}><ChevronLeft size={16}/></button><button aria-label="下一个风险时段" disabled={!focus.length||at<0||at+1>=focus.length} onClick={()=>choose(focus[at+1])}><ChevronRight size={16}/></button></div></header>
   {point&&<dl className="esr-values">{module.startsWith('pv')?<><div><dt>{module==='pv_day'?'日前模型功率':'模型修正后功率'}</dt><dd>{fmt(module==='pv_day'?point.baseline_pv:point.model_pv,2)} <small>MW</small></dd></div><div><dt>当前功率采用</dt><dd>{fmt(point.pv,2)} <small>MW</small></dd></div>{module==='pv_update'&&<div><dt>日前功率基线</dt><dd>{fmt(point.baseline_pv,2)} <small>MW</small></dd></div>}</>:module==='price_day'?<><div><dt>日前模型价格</dt><dd>{fmt(point.baseline_price,2)} <small>美元/MWh</small></dd></div>{data.purpose==='day_ahead'&&point.price!==point.baseline_price&&<div><dt>当前日前采用价格</dt><dd>{fmt(point.price,2)} <small>美元/MWh</small></dd></div>}</>:<><div><dt>原模型实时采用值</dt><dd>{fmt(point.original_model_rt,2)} <small>美元/MWh</small></dd></div><div><dt>{point.price_anchor.name}</dt><dd>{fmt(point.price_anchor.value,2)} <small>美元/MWh</small></dd></div><div><dt>业务锚定实时参考</dt><dd>{fmt(point.business_rt,2)} <small>美元/MWh</small></dd></div>{point.price!==point.business_rt&&<div><dt>当前价格采用</dt><dd>{fmt(point.price,2)} <small>美元/MWh</small></dd></div>}</>}</dl>}
   {group&&<div className="esr-condition"><h4>{group.name}</h4><p>{resolved?raw?.resolution||'新版本数值已重新核验，原条件不再成立。':raw?.text||group.text}</p>{group.ranges.length>0&&<p className="esr-ranges-text">覆盖：{group.ranges.map(rangeText).join('、')}</p>}{conditionValues.length>0&&<><h5>{resolved||raw?.evidence_current===false?'原版本触发值':'当前条件值'}</h5><dl className="esr-values">{conditionValues.map(([name,v])=><div key={name}><dt>{name}</dt><dd>{fmt(v.value,2)} <small>{v.unit}</small></dd></div>)}</dl></>}{!resolved&&raw?.clear_condition&&!raw.clear_condition.startsWith('相同固定范围的')&&<p className="esr-clear-condition">解除条件：{raw.clear_condition}</p>}</div>}
   <div className="esr-reference"><h4>不确定性依据</h4><p><b>模型原生区间：</b>{native?`${native.name} ${fmt(native.lower,2)}—${fmt(native.upper,2)} ${native.unit}`:Date.parse(selected)<Date.parse(data.scope.business_time)?'当前未重新评估这个已结束时段的区间；原预测记录保持。':'本轮当前任务未提供可核验区间。'}</p><p><b>历史误差参考：</b>{data.metrics.history_reference?'有当前版本匹配的固定历史参考，单独核对。':'未给本轮匹配的历史快照，不画成预测置信区间。'}</p></div>
  </aside></div>
  <footer className="esr-notice">{data.notice}</footer>
 </section>;
}
