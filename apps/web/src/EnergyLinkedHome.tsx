import {useId,useRef,useState,type ReactNode} from 'react';
import {ArrowRight,ChevronLeft,ChevronRight,ChevronDown} from 'lucide-react';
import OverviewIcon from './OverviewIcon';
import EnergyForecastBasis from './EnergyForecastBasis';
import EnergyDialog from './EnergyDialog';
import {businessText} from './presentation';
import {fmt} from './api';
import {forecastReading,forecastUnit} from './energyForecastPresentation';
import {forecastErrorSummary} from './energyForecastErrors';
import './styles/energy-forecast-errors.css';
import type {EnergyPage} from './energyNavigation';
import {useResource} from './api';
import EnergyDetail from './EnergyPointDetail';
import {Pages} from './EnergyDetail';
import EnergyLinkedForecast from './EnergyLinkedForecast';
import type {AdoptedWarning} from './EnergyAdoptedRisk';
import type {EContext, Module} from './energyTypes';
import {isIntraday} from './energyLinkedPresentation';
import {currentRecordWarnings} from './energyRecordScope';
import './styles/energy-home-workflow.css';
import './styles/energy-overview.css';

type Props = {
  ctx: EContext; planToggle?:ReactNode; activeModule: Module; priceMeasure?:'level'|'spread'; selected: string; choose: (start: string) => void;
  selectTask: (module: Module, measure?: 'level' | 'spread') => void;
  navigate: (page: EnergyPage) => void;
  openPlan: (id: string, view?: 'plan' | 'review') => void; dayWarnings: AdoptedWarning[]; intradayWarnings: AdoptedWarning[];
};
const definitions: {module: Module; name: string}[] = [
  {module:'pv_day',name:'日前出力预测'}, {module:'pv_update',name:'日内出力修正'},
  {module:'price_day',name:'日前电价预测'}, {module:'price_update',name:'日前—实时价差'},
];

export function overviewPlan(ctx:EContext,activeModule:Module){
 return ctx.plans.find(plan=>plan.id===ctx.simulation?.plan_id)||ctx.plans.find(plan=>plan.purpose===(isIntraday(activeModule)?'intraday':'day_ahead'));
}

// Render the very same ordered samples as the selector. Never join two runs of data across a missing hour.
function MiniTrend({values}:{values:(number|null)[]}){
 const id=useId().replace(/:/g,'');
 const numbers=values.filter((v):v is number=>typeof v==='number'&&Number.isFinite(v));
 if(!numbers.length)return null;
 const min=Math.min(...numbers),span=Math.max(...numbers)-min;
 const groups:{x:number;y:number}[][]=[];
 values.forEach((v,i)=>{
  if(v===null||!Number.isFinite(v))return;
  if(i===0||!Number.isFinite(values[i-1]))groups.push([]);
  groups[groups.length-1].push({x:2+i*80/Math.max(values.length-1,1),y:span?32-28*(v-min)/span:18});
 });
 return <svg aria-hidden="true" className="overview-spark" viewBox="0 0 84 39">
  <defs><linearGradient id={id} x1="0%" x2="0%" y1="0%" y2="100%">
   <stop offset="0%" stopColor="currentColor" stopOpacity=".16"/><stop offset="100%" stopColor="currentColor" stopOpacity=".015"/>
  </linearGradient></defs>
  {groups.map(run=>{
    const first=run[0];
    if(run.length===1)return <circle key={first.x} cx={first.x} cy={first.y} r="2" fill="currentColor"/>;
    const path='M'+run.map(p=>p.x.toFixed(2)+' '+p.y.toFixed(2)).join(' L');
    return <g key={first.x}><path d={path+' V38 H'+first.x+' Z'} fill={'url(#'+id+')'}/>
     <path d={path} stroke="currentColor" strokeWidth="1.85" strokeLinejoin="round" strokeLinecap="round" fill="none"/>
    </g>;
  })}
 </svg>;
}

function OverviewRecords({ctx,warnings,openPlan,locate,planToggle}:{ctx:EContext;warnings:AdoptedWarning[];openPlan:Props['openPlan'];locate:(hour:string)=>void;planToggle?:ReactNode}){
 const [list,setList]=useState<{title:string;items:AdoptedWarning[];page:number}|null>(null);
 const active=warnings.filter(item=>item.transition!=='resolved');
 const groups=[...new Map(active.map(item=>[item.name,item])).values()];
 if(!groups.length&&!ctx.plans.length&&!planToggle&&!list)return null;
 return <div className="overview-records">
  {groups.length>0&&<section aria-label="风险提示">
   <header><h2>{groups.some(item=>item.requires_human)?'待核对事项':'风险提示'} <span>{groups.length}</span></h2>
    <button type="button" className="overview-link" aria-haspopup="dialog" onClick={()=>setList({title:'全部事项',items:active,page:0})}>全部事项<ChevronRight size={16}/></button>
   </header>
   {groups.slice(0,2).map(item=>{
    const row=active.find(w=>w.name===item.name&&ctx.points.some(p=>p.start===w.start));
    const starts=new Set(active.filter(w=>w.name===item.name&&w.start).map(w=>w.start));
    return <div className="overview-row" key={item.name}>
     <strong><OverviewIcon name={item.quantity==='price'?'price_update':'risk'} size={22}/>{item.quantity==='price'?'价格风险':item.quantity==='pv'?'出力风险':'量价风险'}</strong>
     <span>{businessText(item.name)}{starts.size>0?' · '+starts.size+' 个时段':''}</span>
     <span className="overview-state" data-warn="true">{item.state==='missing'?'资料缺项':item.requires_human?'待核对':'关注'}</span>
     {row?.start?<button type="button" className="overview-link" onClick={()=>locate(row.start!)}>查看时段<ChevronRight size={17}/></button>:<button type="button" className="overview-link" aria-haspopup="dialog" onClick={()=>setList({title:'风险详情',items:active.filter(w=>w.name===item.name),page:0})}>查看详情<ChevronRight size={17}/></button>}
    </div>;
   })}
  </section>}
  {ctx.plans.length>0&&<section aria-label="保存方案">
   <header><h2>保存方案</h2></header>
   {ctx.plans.slice(0,3).map(plan=><div className="overview-row" key={plan.id}>
    <strong><OverviewIcon name="plan" size={22}/>{plan.purpose==='day_ahead'?'日前量价':'日内调整'}</strong>
    <span>第{plan.version}版 · {plan.created_at?plan.created_at.slice(0,16).replace('T',' ')+' UTC':'保存时间未记录'}</span>
    <span className="overview-state">{plan.archived_at?'已归档':'已保存草稿'}</span>
    <button type="button" className="overview-link" onClick={()=>openPlan(plan.id)}>查看方案<ChevronRight size={17}/></button>
   </div>)}
  </section>}
  {list&&<EnergyDialog title={list.title} close={()=>setList(null)}>
   <div className="overview-issues">
    {list.items.slice(list.page*5,list.page*5+5).map((w,i)=><article key={w.key+i}>
     <h3>{businessText(w.name)}</h3>
     <div>{businessText(w.text)}</div>
     {w.start&&ctx.points.some(p=>p.start===w.start)&&<button type="button" className="energy-text-button" onClick={()=>{setList(null);locate(w.start!);}}>定位 {w.start.slice(11,16)} UTC <ArrowRight size={15}/></button>}
    </article>)}
    {list.items.length>5&&<Pages page={list.page} pages={Math.ceil(list.items.length/5)} total={list.items.length} set={page=>setList({...list,page})}/>}
   </div>
  </EnergyDialog>}
  {planToggle&&<div className="overview-plan-option">{planToggle}</div>}
 </div>;
}

export default function EnergyLinkedHome(props: Props) {
  const {ctx, activeModule, selected, choose, selectTask, navigate,priceMeasure} = props;
  const [more,setMore]=useState(false);
  const [basis,setBasis]=useState<{snapshot:EContext;task:Module;start:string}|null>(null);
  const charts=useRef<HTMLDivElement>(null);
  const intraday=isIntraday(activeModule),warnings=currentRecordWarnings(ctx,intraday?props.intradayWarnings:props.dayWarnings);
  const independentUpdates=!!ctx.day_ahead_baseline&&!ctx.site_binding&&!ctx.history_view&&!ctx.bundle_id;
  const peerPath=independentUpdates?'/api/v1/energy/context?'+new URLSearchParams({source_id:ctx.source_id,day:ctx.day,cutoff:ctx.cutoff,mode:ctx.mode}):null;
  const peer=useResource<EContext>(peerPath,ctx.context_key,5000);
  const peerReady=peer.data?.source_id===ctx.source_id&&peer.data.day===ctx.day&&peer.data.mode===ctx.mode&&Date.parse(peer.data.cutoff)===Date.parse(ctx.cutoff);
  const currentPlan=overviewPlan(ctx,activeModule);
  const index=ctx.points.findIndex(p=>p.start===selected);
  const metrics=definitions.map(({name,module})=>{
    const source=independentUpdates&&module.endsWith('update')?(peerReady?peer.data:undefined):ctx;
    const point=source?.points.find(p=>p.start===selected)||source?.points[0];
    const value=point?forecastReading(point,module).current:null;
    const errors=source?forecastErrorSummary(source,module):null;
    const pending=errors?.pending||(peer.error?'读取失败':'读取中…');
    const errorLabel='平均绝对误差 '+(errors?.mae==null?pending:fmt(errors.mae))+'　均方根误差 '+(errors?.rmse==null?pending:fmt(errors.rmse));
    return {module,name,value,errorLabel,mae:errors?.mae==null?pending:fmt(errors.mae),rmse:errors?.rmse==null?pending:fmt(errors.rmse),values:source?.points.map(p=>forecastReading(p,module).current)??[]};
  });
  return <section className="energy-home-flow overview" data-history={!!ctx.history_view} aria-label="当日预测与业务接续">
    {peer.error&&<p className="energy-error" role="alert">日内预测读取失败，请稍后重试。</p>}
    <nav className="overview-metrics" aria-label="四项核心功能">
     {metrics.map(({module,name,value,values,errorLabel,mae,rmse})=><button type="button" key={module} data-function={module}
       aria-pressed={activeModule===module} title={name+' · '+errorLabel+' '+forecastUnit(module)}
       onClick={()=>selectTask(module,module==='price_update'?'spread':'level')}>
       <span className="overview-metric-title">{name}</span>
       <span className="overview-number" data-negative={module==='price_update'&&value!==null&&value<0}>
        <b>{fmt(value)}</b> <span>{forecastUnit(module)}</span>
       </span>
       {more&&<MiniTrend values={values}/>}
       <span className="energy-home-error-summary" aria-label={errorLabel}>
        <span><abbr title="平均绝对误差">MAE</abbr> {mae}</span>
        <span><abbr title="均方根误差">RMSE</abbr> {rmse}</span>
       </span>
      </button>)}
    </nav>
    <div className="energy-forecast-grid energy-linked-home-grid overview-body" ref={charts}>
     <EnergyLinkedForecast overview ctx={ctx} module={activeModule} selected={selected} choose={choose} warnings={warnings} priceMeasure={priceMeasure} onPriceViewChange={view=>selectTask(activeModule,view)}/>
     <div className="overview-inspector" data-expanded={more} data-spread={activeModule==='price_update'&&priceMeasure==='spread'}>
      <header><h2>所选时段</h2><div>
       <button type="button" aria-label="上一时段" disabled={index<=0} onClick={()=>choose(ctx.points[index-1].start)}><ChevronLeft size={18}/></button>
       <button type="button" aria-label="下一时段" disabled={index<0||index>=ctx.points.length-1} onClick={()=>choose(ctx.points[index+1].start)}><ChevronRight size={18}/></button>
      </div></header>
      <EnergyDetail linked compact key={ctx.source_id+ctx.day+activeModule} ctx={ctx} module={activeModule} measure={priceMeasure} start={selected} choose={choose} warnings={warnings} openRelated={()=>navigate('data')} openPlan={currentPlan?()=>props.openPlan(currentPlan.id):undefined}/>
      <footer>
       <button type="button" className="overview-link" disabled={index<0} onClick={()=>setBasis({snapshot:ctx,task:activeModule,start:selected})}>查看预测依据 <ArrowRight size={18}/></button>
       <button type="button" className="overview-link" aria-expanded={more} onClick={()=>setMore(!more)}>{more?'收起指标':'更多指标'}<ChevronDown size={15}/></button>
      </footer>
     </div>
    </div>
    {ctx.history_view&&<section className="overview-history-errors">
      <header><h2>预测误差</h2><span>已配对时段</span></header>
      <table aria-label="各预测任务误差">
       <thead><tr><th>预测任务</th><th>平均绝对误差</th><th>均方根误差</th><th>单位</th></tr></thead>
       <tbody>{metrics.map(row=><tr key={row.module}>
        <th scope="row">{row.name}</th><td data-label="平均绝对误差">{row.mae}</td>
        <td data-label="均方根误差">{row.rmse}</td><td data-label="单位">{forecastUnit(row.module)}</td>
       </tr>)}</tbody>
      </table>
    </section>}
    <OverviewRecords key={ctx.source_id+ctx.day} ctx={ctx} warnings={warnings} openPlan={props.openPlan} planToggle={props.planToggle} locate={start=>{choose(start);charts.current?.scrollIntoView({block:'nearest'});}}/>
    {basis&&basis.snapshot.source_id===ctx.source_id&&basis.snapshot.day===ctx.day&&<EnergyDialog wide title="预测依据" close={()=>setBasis(null)}>
      <EnergyForecastBasis ctx={basis.snapshot} module={basis.task} selected={basis.start} choose={start=>setBasis({...basis,start})}/>
    </EnergyDialog>}
  </section>;
}
