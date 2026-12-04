import EnergyDisclosure from './EnergyDisclosure';
import EnergyOperationalRisk,{type OnlineBusinessState} from './EnergyOperationalRisk';
import type {AdoptedWarning} from './EnergyAdoptedRisk';
import {ChevronLeft,ChevronRight} from 'lucide-react';
import Chart,{baseOption,color} from './Chart';
import type {CustomSeriesRenderItem,EChartsOption} from 'echarts';
import {fmt,useResource} from './api';
import type {EContext,Module} from './energyTypes';
import './styles/energy-risk.css';

type Statistics={count:number;mae:number|null;rmse:number|null;bias:number|null;absolute_error_p95:number|null;error_q10:number|null;error_q90:number|null};
type RangePoint={start:string;prediction:number|null;sample_count:number;lower:number|null;upper:number|null;confidence:null};
type RiskModule={module:Module;name:string;unit:string;prediction_count:number;expected:number;current:Statistics;negative_predictions:{start:string;value:number}[];history:Statistics&{days:number;start:string|null;end:string|null};ranges:RangePoint[];model_interval:{available:boolean;reason:string};spread?:Statistics};
type Revision={baseline_module:Module;update_module:Module;count:number;points:{start:string;delta:number}[];common_count:number;baseline_on_update_target:Statistics;update_on_same_target:Statistics;mae_change:number|null;improved_count:number;degraded_count:number;equal_error_count:number;comparison_target:string;baseline_label:string};
export type EnergyRiskReport={source_id:string;day:string;cutoff:string;mode:string;context_key:string;snapshot_key:string;modules:RiskModule[];revisions:Revision[];history_method:string;error_direction:string;history_is_forecast_interval:false};

export function EnergyRiskSnapshot({report,selected}:{report:EnergyRiskReport|undefined;selected:string}){
 if(!report)return <p className="energy-empty">此旧版本未保存数值风险快照，原归档保持原样。</p>;
 return <div className="energy-risk-saved"><h4>固定数值依据 · {selected.slice(11,16)} UTC</h4><table><thead><tr><th>任务</th><th>历史配对</th><th>绝对误差95分位</th><th>所选小时参考范围</th></tr></thead><tbody>{report.modules.map(m=>{const point=m.ranges.find(p=>p.start===selected);return <tr key={m.module}><td>{m.module==='price_update'?'日内采用实时价':m.name}</td><td>{m.history.count}点</td><td>{fmt(m.history.absolute_error_p95,2)}<small>{m.unit}</small></td><td>{point?.lower===null||point?.upper===null||!point?'样本不足':fmt(point.lower,2)+' 至 '+fmt(point.upper,2)}<small>{m.unit}</small></td></tr>;})}</tbody></table><p className="energy-risk-pairing">按方案创建时保留的同模型历史样本计算，不含本业务日；参考范围不是模型置信保证。</p></div>;
}

export function EnergyRiskWorkspace({ctx,module,selected,choose}:{ctx:EContext;module:Module;selected:string;choose:(start:string)=>void}){
 const query=new URLSearchParams({source_id:ctx.source_id,day:ctx.day,cutoff:ctx.cutoff,mode:ctx.mode,...(ctx.bundle_id?{bundle_id:ctx.bundle_id}:{})});
 const resource=useResource<EnergyRiskReport>('/api/v1/energy/risk?'+query.toString(),ctx.context_key);
 const report=resource.data?.context_key===ctx.context_key?resource.data:null;
 const online=useResource<OnlineBusinessState>(ctx.simulation?null:'/api/v1/energy/online-status?source_id='+encodeURIComponent(ctx.source_id),0,5000);
 const currentOnline:OnlineBusinessState|undefined=ctx.simulation?{source_id:ctx.source_id,day:ctx.day,state:ctx.simulation.prediction_complete?'completed':ctx.simulation.current_state==='blocked'?'blocked':'partial',input_cutoff:ctx.cutoff,processed_at:ctx.simulation.actual_processed_at,runs:Object.fromEntries(ctx.coverage.filter(c=>c.run_id).map(c=>[c.key,c.run_id])) as Partial<Record<Module,string>>,prediction_times:Object.fromEntries(ctx.coverage.filter(c=>c.prediction_generated_at).map(c=>[c.key,c.prediction_generated_at])) as Partial<Record<Module,string>>,plan_id:ctx.simulation.plan_id,plan_state:ctx.simulation.plan_state,model_execution_count:ctx.simulation.successful_model_calls}:online.data||undefined;
 const warning=useResource<{context_key:string;warnings:AdoptedWarning[]}>('/api/v1/energy/forecast-warnings?'+query.toString()+'&purpose='+(module.endsWith('update')?'intraday':'day_ahead'),ctx.context_key);
 if(resource.error)return <section className="energy-section energy-risk-empty" role="alert"><h2>风险分析未完成</h2><p>{resource.error}</p></section>;
 if(!report)return <section className="energy-section energy-risk-empty" aria-live="polite" aria-busy="true"><h2>量价风险</h2><p>正在核对当前结果与历史样本…</p></section>;
 return <EnergyOperationalRisk ctx={ctx} module={module} selected={selected} choose={choose} report={report} warnings={warning.data?.context_key===ctx.context_key?warning.data.warnings:[]} online={currentOnline} onlineError={ctx.simulation?undefined:online.error} history={<EnergyRiskAnalysis report={report} module={module} selected={selected} choose={choose} showHeader={false}/>}/>;
}

export function EnergyRiskAnalysis({report,module,selected,choose,showHeader=true}:{report:EnergyRiskReport;module:Module;selected:string;choose:(start:string)=>void;showHeader?:boolean}){
 const data=report.modules.find(m=>m.module===module);
 if(!data)return <section className="energy-section energy-risk-empty"><h2>量价风险</h2><p>当前任务没有可用分析，请核对已保存预测。</p></section>;
 const revision=report.revisions.find(r=>r.baseline_module===module||r.update_module===module);
 const index=data.ranges.findIndex(p=>p.start===selected),point=index<0?null:data.ranges[index];
 const labels=data.ranges.map(p=>p.start.slice(11,16)),ranges=data.ranges;
 const paired=revision?.common_count??0;
 const forecastLabel=module==='price_update'?'采用实时价格':module==='price_day'?'日前模型价格':'模型功率';
 const validRange=(p:RangePoint)=>p.lower!==null&&p.upper!==null&&Number.isFinite(p.lower)&&Number.isFinite(p.upper)&&p.lower<=p.upper;
 const bandAvailable=ranges.some(validRange);
 const chooseIndex=(i:number)=>{if(ranges[i])choose(ranges[i].start);};
 const signed=(value:number|null)=>value===null?'—':(value>0?'+':'')+fmt(value,2);
 const rangeText=point?.lower===null||point?.upper===null||!point?'样本不足':fmt(point.lower,2)+' 至 '+fmt(point.upper,2);
 const rangeColor=color('chart-model'),deltaColor=color('chart-residual');
 const bandData=ranges.flatMap((p,i)=>{
  if(!validRange(p))return [];
  const next=ranges[i+1];
  if(next&&validRange(next))return [[i,i+1,p.lower,p.upper,next.lower,next.upper]];
  return i>0&&validRange(ranges[i-1])?[]:[[i,i,p.lower,p.upper,p.lower,p.upper]];
 });
 const renderBand:CustomSeriesRenderItem=(_params,api)=>{
  const left=Number(api.value(0)),right=Number(api.value(1));
  const a=api.coord([left,api.value(2)]),b=api.coord([left,api.value(3)]),c=api.coord([right,api.value(5)]),d=api.coord([right,api.value(4)]);
  if(left===right){a[0]-=3;b[0]-=3;c[0]+=3;d[0]+=3;}
  return {type:'polygon',shape:{points:[a,b,c,d]},style:{fill:rangeColor,opacity:.2}};
 };
 const deltaText=(v:number)=>(v>0?'+':'')+(v!==0&&Math.abs(v)<.01?v.toLocaleString('zh-CN',{maximumSignificantDigits:3}):fmt(v,2));
 const selectedDelta=revision?.points.find(p=>p.start===selected);
 const series=[
  {name:'同小时历史误差范围',type:'custom',coordinateSystem:'cartesian2d',renderItem:renderBand,data:bandData,encode:{x:[0,1],y:[2,3,4,5]},itemStyle:{color:rangeColor},tooltip:{show:false},clip:true,silent:true,z:1},
  ...(['lower','upper'] as const).map(edge=>({name:'同小时历史误差范围',type:'line',data:ranges.map(p=>validRange(p)?p[edge]:null),connectNulls:false,lineStyle:{color:rangeColor,width:1,type:'dashed'},itemStyle:{color:rangeColor},showSymbol:false,tooltip:{show:false},silent:true,z:2})),
  {name:'当前模型预测',type:'line',data:ranges.map(p=>p.prediction),connectNulls:false,showSymbol:true,symbolSize:4,itemStyle:{color:color(module.startsWith('pv')?'chart-power':'chart-price')},lineStyle:{width:2.5},z:4,markLine:{silent:true,symbol:'none',label:{show:false},lineStyle:{type:'dashed',color:color('data')},data:[{yAxis:0},...(index>=0?[{xAxis:labels[index]}]:[])]}},
 ];
 return <section className="energy-section energy-risk-analysis" aria-label={data.name+'风险分析'}>
  {showHeader&&<header className="energy-section-header"><h2>量价风险</h2><span className="energy-muted">{data.name} · {data.unit}</span></header>}
  <div className="energy-risk-layout">
   <div className="energy-risk-main">
    <header className="energy-risk-chart-heading"><h3>预测与历史误差范围</h3><span>{data.history.days}天 · {data.history.count}个历史配对点</span></header>
    {data.prediction_count>0?<div className="energy-chart energy-risk-range"><Chart label={data.name+'与同小时历史误差范围'} theme="standard-light" onPoint={chooseIndex} option={()=>({...baseOption(),grid:{left:62,right:22,top:45,bottom:32},legend:{top:0,left:4,data:['当前模型预测',...(bandAvailable?[{name:'同小时历史误差范围',icon:'rect'}]:[])],textStyle:{color:color('on-surface-variant'),fontSize:11}},tooltip:{trigger:'axis',renderMode:'richText',confine:true,formatter:(items:unknown)=>{const entries=items as {dataIndex:number;seriesName:string}[];const active=entries.find(p=>p.seriesName==='当前模型预测');const p=ranges[active?.dataIndex??entries[0]?.dataIndex];return p?`${p.start.slice(11,16)} UTC\n预测 ${fmt(p.prediction,2)} ${data.unit}\n历史同小时 ${p.sample_count} 个样本\n参考范围 ${p.lower===null||p.upper===null?'样本不足':fmt(p.lower,2)+' 至 '+fmt(p.upper,2)}`:'';}},xAxis:{type:'category',boundaryGap:false,data:labels,axisLabel:{hideOverlap:true,showMinLabel:true,showMaxLabel:true,color:color('on-surface-variant')}},yAxis:{type:'value',name:data.unit,nameTextStyle:{align:'left'},axisLabel:{hideOverlap:true},splitLine:{lineStyle:{color:color('outline'),type:'dashed'}}},series} as EChartsOption)}/></div>:<p className="energy-risk-empty">{report.mode==='strict'?'严格时点依据不足，当前没有可分析的预测。':'当前日期没有保存预测，不用源预报代替模型结果。'}</p>}
    <div className="energy-risk-sample-note"><span>{bandAvailable?'阴影为历史误差参考，不是模型置信区间。':'同小时历史样本不足，暂不绘制参考范围。'}</span><EnergyDisclosure title={"计算依据"}><p>{report.history_method}。{report.error_direction}。</p><p>历史范围：{data.history.start?.slice(0,10)??'暂无'} 至 {data.history.end?.slice(0,10)??'暂无'}；不含本业务日。负价格保留，功率评价沿用原脚本截零口径。</p><p>{data.model_interval.reason}。此图不计算经营收益。</p></EnergyDisclosure></div>
    {revision&&<div className="energy-risk-revision">
     <header className="energy-risk-chart-heading"><h3>日内修订差量</h3><span>修订减基线 · {revision.count}小时</span></header>
     {revision.points.length?<div className="energy-chart energy-risk-deltas"><Chart label={data.name+'同点修订差量'} theme="standard-light" onPoint={i=>{if(revision.points[i])choose(revision.points[i].start);}} option={()=>({...baseOption(),grid:{left:62,right:22,top:52,bottom:30},legend:{top:0,left:4,data:[{name:'修订差量',icon:'rect'}],textStyle:{color:color('on-surface-variant'),fontSize:11}},tooltip:{trigger:'axis',renderMode:'richText',confine:true,formatter:(items:unknown)=>{const p=revision.points[(items as {dataIndex:number}[])[0]?.dataIndex];return p?`${p.start.slice(11,16)} UTC\n修订减基线 ${deltaText(p.delta)} ${data.unit}`:'';}},xAxis:{type:'category',data:revision.points.map(p=>p.start.slice(11,16)),axisLabel:{hideOverlap:true,showMinLabel:true,showMaxLabel:true}},yAxis:{type:'value',name:data.unit,splitLine:{lineStyle:{color:color('outline'),type:'dashed'}}},series:[{type:'bar',name:'修订差量',barMaxWidth:16,itemStyle:{color:deltaColor},data:revision.points.map(p=>({value:p.delta,itemStyle:{color:deltaColor,borderColor:color('on-surface'),borderWidth:p.start===selected?1.5:0},label:{show:p.start===selected,position:p.delta<0?'bottom':'top',formatter:deltaText(p.delta),color:color('on-surface'),fontSize:11}})),markLine:{silent:true,symbol:'none',label:{show:false},lineStyle:{color:color('on-surface-variant'),width:1.25},data:[{yAxis:0,lineStyle:{type:'solid'}},...(revision.points.some(p=>p.start===selected)?[{xAxis:selected.slice(11,16),lineStyle:{type:'dashed'}}]:[])]}}]} as EChartsOption)}/></div>:<p>当前范围没有成对的基线与修订结果。</p>}
     <div className="energy-risk-comparison"><div><span>{revision.baseline_label}</span><strong>{fmt(revision.baseline_on_update_target.mae,2)}<small>{data.unit}</small></strong></div><div><span>修订后同点误差</span><strong>{fmt(revision.update_on_same_target.mae,2)}<small>{data.unit}</small></strong></div><div><span>平均绝对误差变化</span><strong className={revision.mae_change===null?'':revision.mae_change<0?'energy-risk-improved':revision.mae_change>0?'energy-risk-degraded':''}>{signed(revision.mae_change)}<small>{data.unit}</small></strong></div></div>
     <p className="energy-risk-pairing">对照{revision.comparison_target}，共同{paired}点；改善{revision.improved_count}点、退化{revision.degraded_count}点、持平{revision.equal_error_count}点。</p>
    </div>}
   </div>
   <aside className="energy-risk-detail" aria-live="polite">
    <header><h3>{point?point.start.slice(11,16)+' UTC':'所选时段'}</h3><div><button aria-label="上一个分析时段" disabled={index<=0} onClick={()=>chooseIndex(index-1)}><ChevronLeft size={16}/></button><button aria-label="下一个分析时段" disabled={index<0||index>=ranges.length-1} onClick={()=>chooseIndex(index+1)}><ChevronRight size={16}/></button></div></header>
    <dl><div><dt>{forecastLabel}</dt><dd>{fmt(point?.prediction,2)}<small>{data.unit}</small></dd></div>{selectedDelta&&<div><dt>本小时修订差量</dt><dd>{deltaText(selectedDelta.delta)}<small>{data.unit}</small></dd></div>}<div><dt>同小时历史参考范围</dt><dd className="energy-risk-range-value">{rangeText}</dd></div><div><dt>此小时历史配对</dt><dd>{point?.sample_count??0}<small>点</small></dd></div></dl>
    <div className="energy-risk-detail-section"><h3>当前覆盖</h3><dl><div><dt>保存预测</dt><dd>{data.prediction_count}<small>/{data.expected}小时</small></dd></div><div><dt>已到实际配对</dt><dd>{data.current.count}<small>点</small></dd></div><div><dt>负值预测</dt><dd>{data.negative_predictions.length}<small>小时</small></dd></div></dl></div>
    <div className="energy-risk-detail-section"><h3>历史误差</h3><dl><div><dt>平均绝对误差</dt><dd>{fmt(data.history.mae,2)}<small>{data.unit}</small></dd></div><div><dt>绝对误差95分位</dt><dd>{fmt(data.history.absolute_error_p95,2)}<small>{data.unit}</small></dd></div></dl></div>
    {data.spread&&<p className="energy-risk-pairing">价差误差单独核对：{fmt(data.spread.mae,2)} {data.unit}，{data.spread.count}个配对点。</p>}
   </aside>
  </div>
 </section>;
}
