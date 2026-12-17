import EnergyFeedbackTrial from './EnergyFeedbackTrial';
import {ReportHeatmap} from './EnergyBusinessPlots';
import EnergyForecastEvaluation,{type ForecastDiagnostics} from './EnergyForecastEvaluation';
import EnergyExperienceConditions,{type MatchCondition} from './EnergyExperienceConditions';
import {useEffect,useRef,useState} from 'react';
import {Activity,BookOpen,ChartNoAxesCombined,Check,ClipboardCheck,FilePlus2,History,Lightbulb,ReceiptText,ShieldAlert} from 'lucide-react';
import {request,useResource,operationKey} from './api';
import EnergyDialog from './EnergyDialog';
import EnergyReviewImprovement from './EnergyReviewImprovement';
import BusinessSelect from './BusinessSelect';
import EnergyBusinessReport,{type BusinessCapture} from './EnergyBusinessReport';
import EnergyReportInstances,{type InstanceReview,type ReportInstance} from './EnergyReportInstances';
import EnergyReportEvidence,{EvidencePanelEmpty} from './EnergyReportEvidence';
import type {ReactNode} from 'react';
import type {EContext,ReviewSample} from './energyTypes';
import './styles/energy-period-report.css';

type Section={key:string;name:string;rows:{label:string;text:string}[];agent_items?:{title:string;text:string;evidence:string[]}[]};
type MarketContext={direct?:number;diffuse?:number;total?:number;radiation_ok?:boolean;spread_ok?:boolean;cloud?:number;renewable_gap?:number;net_gap?:number;price_parts?:{energy:number;congestion:number;loss:number;unallocated:number}};
type FixedSample=ReviewSample & {market_context?:MarketContext;predeclaration_spread?:number|null;price_anchor?:{kind:string;business_value:number|null};day_price_actual:number|null;rt_price_actual:number|null;plan_ref?:string;plan_version:number|null;purpose:string;sample_kind?:string};
type DecisionContext={plan_ref:string;version:number;status:string;purpose?:string;mode?:string;created_at?:string;cutoff_at?:string;reason?:string;archived_at?:string;archive_reason?:string;analysis?:{mode?:string;status?:string;intent?:string;summary?:string;manual_revision?:boolean;recommendations?:{title:string;text:string;evidence:string[]}[];counterview?:{title:string;text:string;evidence:string[]}[]};evidence?:{id:string;name:string;text:string;start:string|null;kind:string}[]};
type RiskRecord={start:string|null;end:string|null;name:string;text:string;handling:{at:string;state_name:string;reason:string}|null};
type BusinessRecordSnapshot={contract_details?:Record<string,string>;id:string;object_name:string;kind_name:string;version:number;start:string;end:string;origin_name:string;basis:string;values:Record<string,string|number>};
import EnergyDocumentDownload from './EnergyDocumentDownload';
type SavedReport={id:string;period:string;period_start:string;period_end:string;observed_until:string;mode?:string;simulation_id?:string|null;revision:number;created_at:string;confirmed_at?:string|null};
type TradeEvidence={hours:number;volume:string;delivered:string;issues:number;green:string;cash:null|{bills:number;traded:string;spot:string;amount:number;paid:number;receivable:number;payable:number};hourly:{start:string;physical:string;financial:string;green:string;fulfilled:string}[]};
function EvidenceBook({records}:{records:TradeEvidence[]}){
 const [page,turn]=useState(0);
 const rows=records.flatMap(t=>t.hourly);
 return <section className="energy-trade-groups" aria-label="分组履约依据">
 <strong>分组采用与履约 · 隔离演练</strong>
 {rows.slice(page*5,page*5+5).map((r,i)=><div className="desk-line desk-positions" key={i}><strong>{r.start} UTC</strong>
 {([['实物安排',r.physical],['实物交付',r.fulfilled],['差价合同',r.financial],['绿电权益',r.green]] as const).map(([k,v])=><span key={k}>{k} {v}</span>)}<span>MWh</span></div>)}
 {rows.length>5&&<footer><button disabled={!page} onClick={()=>turn(page-1)}>上一页</button><span>{page+1} / {Math.ceil(rows.length/5)}</span><button disabled={(page+1)*5>=rows.length} onClick={()=>turn(page+1)}>下一页</button></footer>}
 {records.map((t,i)=><p key={i}>{t.cash?'现货成交 '+t.cash.traded+' MWh，实交 '+t.cash.spot+' MWh。有效账单 '+(t.cash.amount/100).toFixed(2)+' 美元，已核销 '+(t.cash.paid/100).toFixed(2)+' 美元。':'尚无可核实的账单金额。'}</p>)}</section>;
}
type Report={trade?:TradeEvidence[];instance_review:InstanceReview;id:string;source_id:string;period:string;period_start:string;period_end:string;observed_until:string;revision:number;created_at:string;content_hash:string;operator_name:string;can_confirm:boolean;mode?:string;simulation_id?:string|null;lessons:{instance_id?:string;section_key:string;conditions:string;conclusion:string;reason?:string}[];archive:{confirmed_at:string;opinion:string;operator_name:string}|null;evidence?:{status:'verified'|'unavailable';points:FixedSample[];forecasts?:FixedSample[]|null;plans?:DecisionContext[];issues:{start:string|null;reason:string}[]};body:{forecast_diagnostics?:ForecastDiagnostics;instance_protocol?:string;business_plans?:BusinessCapture[];business_records?:BusinessRecordSnapshot[];summary:string;covered_hours:number;expected_hours:number;pending_risks:number;scope_kind?:string;prediction_hours?:number;actual_hours?:number;risk_records?:RiskRecord[];sections:Section[];metrics:Record<string,{count:number;before_mae:number|null;after_mae:number|null;change:number|null;unit:string}>;analysis:{mode:string;status:string;summary:string;brief?:string};excluded:{start:string;reason:string}[]}};
const clock=(v:string)=>v.replace('T',' ').slice(0,16)+' UTC';
function endOfPeriod(day:string,period:string){const d=new Date(day+'T00:00:00Z');if(period==='day')d.setUTCDate(d.getUTCDate()+1);else if(period==='week')d.setUTCDate(d.getUTCDate()+7-((d.getUTCDay()+6)%7));else{d.setUTCDate(1);d.setUTCMonth(d.getUTCMonth()+1);}return d.toISOString();}
const names:Record<string,string>={day:'日',week:'周',month:'月'};
const sectionIcons:Record<string,typeof Activity>={prediction:ChartNoAxesCombined,adoption:ClipboardCheck,risk:ShieldAlert,settlement:ReceiptText,improvement:Lightbulb,experience:BookOpen};
function reportRange(p:Report){
 const lastDay=new Date(Date.parse(p.period_end)-1).toISOString().slice(0,10);
 return p.period==='day'?p.period_start.slice(0,10):p.period_start.slice(0,10)+' 至 '+lastDay;
}
function ReportSection({section:s,report:p,show,compact=false}:{section:Section;report:Report;show?:(key:string)=>void;compact?:boolean}){
 const Icon=sectionIcons[s.key]||Activity;
 const rows=s.key==='prediction'?<PredictionResults report={p}/>:s.key==='adoption'?<ManualResults report={p}/>:s.key==='risk'?<RiskResults report={p}/>:null;
 return <section className="epr-report-section" aria-label={s.name}>
  {!compact&&<header><div><Icon size={18} aria-hidden="true"/><h3>{s.name}</h3></div>{show&&<button type="button" className="energy-text-button" onClick={()=>show(s.key)} aria-label={s.name+'：查看依据'}>查看依据</button>}</header>}
  {rows||<dl>{s.rows.map(r=><div key={r.label}><dt>{r.label}</dt><dd>{s.key==='experience'&&r.label==='状态'&&p.lessons.length?'已人工留存 '+p.lessons.length+' 项结论':r.text}</dd></div>)}</dl>}
  {s.key==='improvement'&&<>{p.body.excluded.map(x=><p key={x.start}>{clock(x.start)}：{x.reason}</p>)}</>}
  {s.key==='experience'&&p.lessons.map(l=><div className="epr-saved-lesson" key={l.section_key}><b>{p.body.sections.find(x=>x.key===l.section_key)?.name} · {{supported:'本范围有样本支持',counterexample:'发现反例',uncertain:'仍需观察'}[l.conclusion]||'已留存'}</b><p>适用条件：{l.conditions}</p>{l.reason&&<p>确认理由：{l.reason}</p>}</div>)}
  {s.key==='settlement'&&p.body.business_records?.length&&<BusinessRecordEvidence rows={p.body.business_records}/>}
  {s.key==='settlement'&&!!p.body.business_plans?.length&&<EnergyBusinessReport items={p.body.business_plans} observedUntil={p.observed_until}/>}
  {s.agent_items?.map((item,index)=><div className="epr-agent-result" key={index}><b>{item.title}</b><p>{item.text}</p></div>)}
 </section>;
}
const numeric=(v:unknown):v is number=>typeof v==='number'&&Number.isFinite(v);
const measure=(v:number|null|undefined)=>!numeric(v)?'—':v!==0&&(Math.abs(v)<.001||Math.abs(v)>=1e8)?v.toExponential(4):v.toLocaleString('zh-CN',{maximumSignificantDigits:5});
const signed=(v:number|null|undefined)=>numeric(v)?(v>0?'+':'')+measure(v):'—';
const differenceName=(v:number|null)=>v===null?'未配对':v<0?'改善':v>0?'退化':'持平';
function BusinessRecordEvidence({rows}:{rows:BusinessRecordSnapshot[]}){
 return <><p className="epr-evidence-note">资料状态：待核验</p><EvidenceTable name="报告固定业务资料" labels={['业务对象与环节','覆盖时段 · UTC','登记数值','资料与依据']} rows={rows.map(r=>{const v=r.values,currency=v.currency==='USD'?'美元':v.currency==='CNY'?'人民币':'原件币种未明';return {key:r.id,cells:[<>{r.object_name}<small>{r.kind_name}{v.stage==='day_ahead'?' · 日前':v.stage==='real_time'?' · 实时':''} · 第{r.version}版</small></>,<>{clock(r.start)}<small>至 {clock(r.end)}</small></>,<>{typeof v.quantity==='number'&&<span>{String(v.quantity)} {r.contract_details?.quantity_unit||'MWh'} </span>}{typeof v.price==='number'&&<span>{String(v.price)} {currency}/{r.contract_details?.price_unit||'MWh'} </span>}{typeof v.amount==='number'&&<span>原账单 {String(v.amount)} {currency}<small>{v.amount_basis==='net'?'净额声明':v.amount_basis==='gross'?'毛额声明':'原件口径未说明'} · 未核验</small></span>}</>,<>{r.origin_name}<small>{r.basis}</small></>]};})}/></>;
}
type Measure='baseline_pv'|'updated_pv'|'model_pv'|'pv'|'baseline_price'|'updated_price'|'model_price'|'price'|'pv_actual'|'day_price_actual'|'rt_price_actual'|'price_actual'|'spread'|'spread_actual';
type Comparison={row:FixedSample;before:number;after:number;actual:number;change:number};
function paired(rows:FixedSample[],left:Measure,right:Measure,actual:Measure):Comparison[]{
 return rows.flatMap(row=>{const before=left==='model_price'&&right==='price'?beforeManual(row,'price'):row[left],after=row[right],value=row[actual];return numeric(before)&&numeric(after)&&numeric(value)?[{row,before,after,actual:value,change:Math.abs(after-value)-Math.abs(before-value)}]:[];});
}
function statistics(rows:Comparison[]){
 const count=rows.length;
 return {count,before:count?rows.reduce((n,r)=>n+Math.abs(r.before-r.actual),0)/count:null,after:count?rows.reduce((n,r)=>n+Math.abs(r.after-r.actual),0)/count:null,improved:rows.filter(r=>r.change<0).length,degraded:rows.filter(r=>r.change>0).length,unchanged:rows.filter(r=>r.change===0).length};
}
function beforeManual(row:FixedSample,key:'pv'|'price'){
 if(key==='pv')return row.model_pv;
 return row.price_anchor?.kind==='cleared_day_ahead'?row.price_anchor.business_value:row.model_price;
}
function hasManual(row:FixedSample,key:'pv'|'price'){
 const change=row.manual?.[key],before=beforeManual(row,key);
 return !!change&&numeric(before)&&change.value===row[key]&&change.value!==before;
}
function fixedRows(p:Report){return p.evidence?.status==='verified'?p.evidence.points:[];}
function forecastRows(p:Report){return p.evidence?.status==='verified'?(p.evidence.forecasts?.length?p.evidence.forecasts:p.evidence.points):[];}
function EvidenceUnavailable(_: {report:Report}){
 return <p className="energy-empty" role="status">逐时样本不可用</p>;
}
function EvidenceTable({name,labels,rows,selected,locateVersion=0}:{name:string;labels:string[];rows:{key:string;cells:ReactNode[]}[];selected?:string;locateVersion?:number}){
 const [page,setPage]=useState(0);const pages=Math.max(1,Math.ceil(rows.length/5)),current=Math.min(page,pages-1);
 const index=selected?rows.findIndex(r=>r.key===selected):-1;
 useEffect(()=>{if(index>=0)setPage(Math.floor(index/5));},[selected,index,locateVersion]);
 return <><table className="epr-evidence-table" aria-label={name}><thead><tr>{labels.map(label=><th scope="col" key={label}>{label}</th>)}</tr></thead><tbody>{rows.slice(current*5,current*5+5).map(row=><tr key={row.key} aria-selected={selected?row.key===selected:undefined}>{row.cells.map((cell,i)=>i===0?<th scope="row" key={i}>{cell}</th>:<td key={i} data-label={labels[i]}>{cell}</td>)}</tr>)}</tbody></table>{rows.length>5&&<nav className="epr-pages" aria-label={name+'分页'}><button type="button" disabled={current===0} onClick={()=>setPage(current-1)}>上一页</button><span>第{current+1}/{pages}页 · 共{rows.length}项</span><button type="button" disabled={current+1>=pages} onClick={()=>setPage(current+1)}>下一页</button></nav>}</>;
}
function SourceEvidence({report:p,focus}:{report:Report;focus:string}){
 if(p.evidence?.status!=='verified')return <EvidenceUnavailable report={p}/>;
 const known=forecastRows(p).filter(r=>r.end<=p.observed_until);
 const label=(x:boolean|undefined|null)=>x==null?'缺项':x?'一致':'异常';
 const time=(r:{start:string})=>clock(r.start).slice(5,16);
 if(focus==='market-trace'){
  const rows=p.body.forecast_diagnostics?.trace?.rows;
  if(!rows?.length)return <EvidenceUnavailable report={p}/>;
  return <EvidenceTable name="逐时执行追溯" labels={['时段 · UTC','方案','执行单据','分项计算','销项','规则依据','完整关联']} rows={rows.map((r,i)=>({key:r.start+i,cells:[time(r),'第'+r.plan_version+'版',r.original?'齐全':'待核',r.calculated?'可复算':'待核',r.closed?'已销项':'待核',r.rule?'已关联':'缺依据',r.complete?'是':'否']}))}/>;
 }
 if(focus.startsWith('direction-')){
  const day=focus==='direction-0',band=p.body.forecast_diagnostics?.scoring?.policy?.neutral_band;
  return <EvidenceTable name="逐时价差方向" labels={['时段 · UTC',day?'申报前价差 · 美元/MWh':'日内价差 · 美元/MWh','实际价差 · 美元/MWh','方向核对']} rows={known.filter(r=>numeric(day?r.predeclaration_spread:r.spread)&&numeric(r.spread_actual)).map(r=>{
   const q=day?r.predeclaration_spread:r.spread,v=r.spread_actual;
   return {key:r.start,cells:[time(r),signed(q),signed(v),!numeric(q)||!numeric(v)?'缺项':numeric(band)&&Math.abs(v)<band?'中性排除':q*v>0?'命中':'未命中']};
  })}/>;
 }
 const contexts=known.filter(r=>r.market_context);
 if(focus==='market-quality')return <EvidenceTable name="逐时观测核对" labels={['记录时标 · UTC','总辐射','直接辐射','散射辐射','辐射核对 · W/m²','两价与价差']} rows={contexts.map(r=>{const v=r.market_context!;return {key:r.start,cells:[time(r),measure(v.total),measure(v.direct),measure(v.diffuse),label(v.radiation_ok),label(v.spread_ok)]};})}/>;
 if(focus==='market-weather'){
  const previous=new Map(contexts.map(r=>[r.end,r.market_context!]));
  const error=(a:number|null,b:number|null,c:number|null)=>numeric(a)&&numeric(b)&&numeric(c)?measure(Math.abs(a-c))+' → '+measure(Math.abs(b-c)):'—';
  return <EvidenceTable name="相邻云量与修正误差" labels={['时段 · UTC','云量变化 · 百分点','总辐射变化 · W/m²','功率误差日前 → 日内 · MW','实时价误差日前 → 日内 · 美元/MWh']} rows={contexts.flatMap(r=>{
   const prev=previous.get(r.start),v=r.market_context!;
   if(!numeric(v.cloud)||!numeric(prev?.cloud)||!prev.radiation_ok||!v.radiation_ok||!numeric(v.total)||!numeric(prev.total))return [];
   const power=[r.raw_pv_actual,r.baseline_pv,r.updated_pv].every(x=>numeric(x)&&x>=0)?error(r.baseline_pv,r.updated_pv,r.raw_pv_actual):'—';
   const price=error(r.baseline_price,r.updated_price,r.rt_price_actual);
   if(power==='—'&&price==='—')return [];
   return [{key:r.start,cells:[time(r),signed(v.cloud-prev.cloud),signed(v.total-prev.total),power,price]}];
  })}/>;
 }
 return <EvidenceTable name="逐时供需与价差" labels={['时段 · UTC','风光偏差 · MW','净负荷偏差 · MW','能量','阻塞','网损','未分解','价差 · 美元/MWh']} rows={contexts.map(r=>{const v=r.market_context!,x=v.price_parts;return {key:r.start,cells:[time(r),signed(v.renewable_gap),signed(v.net_gap),signed(x?.energy),signed(x?.congestion),signed(x?.loss),signed(x?.unallocated),signed(r.spread_actual)]};})}/>;
}
function PredictionResults({report:p}:{report:Report}){
 if(p.evidence?.status!=='verified')return <EvidenceUnavailable report={p}/>;
 const all=forecastRows(p),intra=all.filter(r=>r.purpose==='intraday');
 const targets=[
  {key:'pv_day',name:'日前功率',unit:'MW',data:paired(all,'baseline_pv','baseline_pv','pv_actual'),revision:false},
  {key:'pv_update',name:'日内功率修正',unit:'MW',data:paired(intra,'baseline_pv','updated_pv','pv_actual'),revision:true},
  {key:'price_day',name:'日前电价',unit:'美元/MWh',data:paired(all,'baseline_price','baseline_price','day_price_actual'),revision:false},
  {key:'spread',name:'日前—实时价差',unit:'美元/MWh',data:paired(intra,'spread','spread','spread_actual'),revision:false},
  {key:'price_update',name:'实时参考价修正',unit:'美元/MWh',data:paired(intra,'baseline_price','updated_price','rt_price_actual'),revision:true},
 ];
 return <><EvidenceTable name="各目标共同样本结果" labels={['评价对象','共同小时','原值误差','修订误差','判断']} rows={targets.map(t=>{const d=statistics(t.data);return {key:t.key,cells:[<>{t.name}<small>{t.unit}</small></>,d.count,measure(d.before),t.revision?measure(d.after):'—',t.revision&&d.count?<>{differenceName(d.after!-d.before!)}<small>改善{d.improved} / 退化{d.degraded}</small></>:d.count?'预测误差':'未配对']};})}/><ReportHeatmap key={p.id} targets={targets}/></>;
}
function ManualResults({report:p}:{report:Report}){
 if(p.evidence?.status!=='verified')return <EvidenceUnavailable report={p}/>;
 const entries=fixedRows(p).flatMap(row=>(['pv','price'] as const).flatMap(key=>{const part=row.manual?.[key];if(!part||!hasManual(row,key))return [];const model=beforeManual(row,key),adopted=row[key],actual=key==='pv'?row.pv_actual:row.price_actual;const change=numeric(model)&&numeric(adopted)&&numeric(actual)?Math.abs(adopted-actual)-Math.abs(model-actual):null;return [{row,key,reason:part.reason,model,adopted,change,unit:key==='pv'?'MW':'美元/MWh',name:key==='pv'?'功率':row.purpose==='intraday'?'实时价格':'日前价格'}];}));
 if(!entries.length)return <p className="energy-empty">暂无人工调整</p>;
 return <><EvidenceTable name="人工修改与效果" labels={['时段 · UTC','修改对象','调整前 → 采用','当时理由','绝对误差变化']} rows={entries.map(e=>({key:e.row.start+e.key,cells:[<>{e.row.start.slice(0,10)}<small>{e.row.start.slice(11,16)} · 方案第{e.row.plan_version}版</small></>,e.name,<>{measure(e.model)} → {measure(e.adopted)}<small>{e.unit}</small></>,e.reason||'未保存理由',<>{signed(e.change)} {e.unit}<small>{differenceName(e.change)}</small></>]}))}/></>;
}
function RiskResults({report:p}:{report:Report}){
 if(p.body.scope_kind==='forecast_only'||p.body.scope_kind==='quality_only')return <p className="energy-empty">暂无采用或处置记录</p>;
 const items=p.body.risk_records;
 if(!items)return <><p>待登记处置 {p.body.pending_risks} 项。</p><p className="energy-empty">缺少风险快照</p></>;
 if(!items.length)return <p className="energy-empty">暂无触发记录</p>;
 return <><EvidenceTable name="风险触发与处置快照" labels={['触发时段 · UTC','风险与触发依据','处置及已记录结果']} rows={items.map((r,i)=>({key:String(i),cells:[r.start?<>{r.start.slice(0,10)}<small>{r.start.slice(11,16)}{r.end?'–'+r.end.slice(11,16):''}</small></>:'时段待核对',<><b>{r.name}</b><p>{r.text}</p></>,r.handling?<><b>{r.handling.state_name}</b><p>{r.handling.reason||'未保存处理理由'}</p><small>{clock(r.handling.at)}</small></>:<><b>未登记处理</b><p>暂无处理措施与结果记录</p></>]}))}/></>;
}
type CompareMode='revision'|'manual'|'day';
type Inspection={start:string;target:'pv'|'price'|'spread';comparison:CompareMode;serial:number};
function PeriodDiagnostics({report:p,inspection,choose}:{report:Report;inspection:Inspection|null;choose?:(start:string,target:Inspection['target'],comparison:CompareMode)=>void}){
 const [target,setTarget]=useState<'pv'|'price'|'spread'>('pv'),[comparison,setComparison]=useState<CompareMode>('revision'),[chosen,setChosen]=useState('');
 useEffect(()=>{if(inspection){setTarget(inspection.target);setComparison(inspection.comparison);setChosen(inspection.start);}},[inspection]);
 if(p.evidence?.status!=='verified')return null;
 const spread=target==='spread',manual=comparison==='manual'&&!spread,single=comparison==='day'||spread,points=(manual?fixedRows(p):forecastRows(p)).filter(r=>manual?hasManual(r,target as 'pv'|'price'):single||r.purpose==='intraday'),power=target==='pv',unit=power?'MW':'美元/MWh',left:Measure=spread?'spread':manual?(power?'model_pv':'model_price'):(power?'baseline_pv':'baseline_price'),right:Measure=single?left:manual?(power?'pv':'price'):(power?'updated_pv':'updated_price'),actual:Measure=spread?'spread_actual':power?'pv_actual':single?'day_price_actual':manual?'price_actual':'rt_price_actual';
 const comparisons=paired(points,left,right,actual),mapped=new Map(comparisons.map(r=>[r.row.start,r]));
 const ordered=[...points].sort((a,b)=>{const x=mapped.get(a.start),y=mapped.get(b.start);return x&&y?y.change-x.change||Math.abs(y.after-y.actual)-Math.abs(x.after-x.actual)||a.start.localeCompare(b.start):x?-1:y?1:a.start.localeCompare(b.start);});
 const point=points.find(r=>r.start===chosen)||ordered[0],match=point?mapped.get(point.start):undefined;
 return <section className="epr-diagnostics" aria-label="重点偏差与当时依据"><header><div><h3>重点偏差与当时依据</h3></div><ChoiceButtons label="偏差明细评价目标" value={target} options={[{key:'pv',name:'功率'},{key:'price',name:'价格'},{key:'spread',name:'价差'}]} choose={v=>{setTarget(v as 'pv'|'price'|'spread');setComparison(v==='spread'?'day':'revision');setChosen('');}}/></header><ChoiceButtons label="偏差比较口径" value={comparison} choose={v=>{setComparison(v as CompareMode);setChosen('');}} options={spread?[{key:'day',name:'价差预测与实绩'}]:[{key:'day',name:'日前预测与实绩'},{key:'revision',name:'日前与日内修正'},{key:'manual',name:'模型与人工采用'}]}/>
  {!!ordered.length&&<EvidenceTable key={target+comparison} name="逐时偏差明细" selected={point?.start} locateVersion={inspection?.serial} labels={single?['时段 · UTC',spread?'价差预测':'日前预测','同目标实绩','有符号偏差','绝对偏差']:['时段 · UTC',manual?'人工调整前':'日前基线',manual?'人工采用':'日内修订','共同实际',manual?'调整前 / 采用后误差':'原误差 / 修订误差','绝对误差变化']} rows={ordered.map(r=>{const m=mapped.get(r.start),hour=<button type="button" aria-pressed={point?.start===r.start} onClick={()=>{setChosen(r.start);choose?.(r.start,target,comparison);}}>{r.start.slice(0,10)}<small>{r.start.slice(11,16)}–{r.end.slice(11,16)}</small></button>;return {key:r.start,cells:single?[hour,measure(r[left]),measure(r[actual]),m?signed(m.before-m.actual):'未配对',m?measure(Math.abs(m.before-m.actual)):'未配对']:[hour,measure(manual?beforeManual(r,power?'pv':'price'):r[left]),measure(r[right]),measure(r[actual]),m?<>{signed(m.before-m.actual)} / {signed(m.after-m.actual)}</>:'未配对',m?<>{signed(m.change)}<small>{differenceName(m.change)}</small></>:'未配对']};})}/> }
  {!ordered.length&&<EvidencePanelEmpty title="暂无对应时段" detail={manual?'本报告未保存符合当前口径的人工调整。':'本报告没有符合当前口径的固定样本。'}/>}
  {point&&<div className="epr-point-details" aria-live="polite"><div><h4>{point.start.slice(0,10)} {point.start.slice(11,16)}–{point.end.slice(11,16)} UTC</h4><p>{point.sample_kind==='forecast'?'已保存模型预测':`固定方案第${point.plan_version}版`} · {match?single?'已配对':differenceName(match.change):'缺共同实际'}</p><dl><div><dt>核对结果</dt><dd>{match?single?`绝对偏差 ${measure(Math.abs(match.before-match.actual))} ${unit}`:`绝对误差 ${measure(Math.abs(match.before-match.actual))} → ${measure(Math.abs(match.after-match.actual))} ${unit}`:'预测或实际未齐，本时段不计入评价。'}</dd></div>{power&&<div><dt>原始功率实际</dt><dd>{measure(point.raw_pv_actual)} MW</dd></div>}{manual&&<div><dt>人工修改理由</dt><dd>{point.manual?.[power?'pv':'price']?.reason||'该分项未保存人工修改理由'}</dd></div>}</dl></div><div><h4>{power?'原因核对':spread?'价差依据':'价格误差拆分'}</h4>{!power&&!spread&&point.price_error_parts?<dl><div><dt>日前价误差</dt><dd>{signed(point.price_error_parts.day)} 美元/MWh</dd></div><div><dt>价差预测误差</dt><dd>{signed(point.price_error_parts.spread)} 美元/MWh</dd></div>{point.price_error_parts.automatic!=null&&<div><dt>出清价自动换锚</dt><dd>{signed(point.price_error_parts.automatic)} 美元/MWh</dd></div>}<div><dt>{point.price_error_parts.automatic==null?'旧版采用差量（未拆分）':'人工价格差量'}</dt><dd>{signed(point.price_error_parts.manual)} 美元/MWh</dd></div></dl>:<p className="energy-empty">缺天气、运行及事件证据</p>}</div></div>}
 </section>;
}
type OriginalTarget='power'|'day_price'|'rt_price'|'spread';
function OriginalReportRecords({report:p,selected,targetContext,choose}:{report:Report;selected?:string;targetContext:OriginalTarget;choose:(start:string,target:OriginalTarget)=>void}){
 const [target,setTarget]=useState<OriginalTarget>(targetContext);
 useEffect(()=>setTarget(targetContext),[targetContext]);
 if(p.evidence?.status!=='verified')return <EvidenceUnavailable report={p}/>;
 const rows=[...forecastRows(p)].sort((a,b)=>a.start.localeCompare(b.start)),adoptions=new Map(fixedRows(p).map(r=>[Date.parse(r.start),r]));
 const power=target==='power',day=target==='day_price',spread=target==='spread',unit=power?'MW':'美元/MWh';
 const labels=power?['原始时段 · UTC','日前功率','日内功率修正','采用功率','原始实绩','评价实绩']:day?['原始时段 · UTC','日前预测价格','日前出清价格','采用价格']:spread?['原始时段 · UTC','预测价差','实际价差']:['原始时段 · UTC','日前价格参考','日内实时参考','采用价格','实时实绩'];
 return <section className="report-original-records" aria-label="本报告原始记录"><div className="report-original-controls"><label>记录分项<select aria-label="原始记录分项" value={target} onChange={e=>setTarget(e.target.value as OriginalTarget)}><option value="power">功率</option><option value="day_price">日前价格</option><option value="rt_price">实时价格</option><option value="spread">实时减日前价差</option></select></label><span className="report-original-unit">单位：{unit}</span></div>
  {rows.length?<EvidenceTable name="报告固定原始数值" selected={selected} labels={labels} rows={rows.map(r=>{const adopted=adoptions.get(Date.parse(r.start)),hour=<button type="button" aria-pressed={selected===r.start} onClick={()=>choose(r.start,target)}>{r.start.slice(0,10)}<small>{r.start.slice(11,16)}–{r.end.slice(11,16)}</small></button>;const values=power?[r.baseline_pv,r.updated_pv,adopted?.pv,r.raw_pv_actual,r.pv_actual]:day?[r.baseline_price,r.day_price_actual,adopted?.purpose==='day_ahead'?adopted.price:null]:spread?[r.spread,r.spread_actual]:[r.baseline_price,r.updated_price,adopted?.purpose==='intraday'?adopted.price:null,r.rt_price_actual];return {key:r.start,cells:[hour,...values.map(measure)]};})}/>:<p className="energy-empty">本报告未保存逐时原始记录</p>}
 </section>;
}
function ChoiceButtons({label,value,options,choose}:{label:string;value:string;options:{key:string;name:string;disabled?:boolean}[];choose:(key:string)=>void}){
 return <div className="epr-choice-buttons" role="group" aria-label={label}>{options.map(option=><button type="button" key={option.key} aria-pressed={value===option.key} disabled={option.disabled} onClick={()=>choose(option.key)}>{option.name}</button>)}</div>;
}
type DecisionPart={key:'pv'|'price';name:string;unit:string;before:number|null;after:number|null;actual:number|null;change:number|null;reason:string};
type DecisionCase={key:string;row:FixedSample;kind:'manual'|'revision';parts:DecisionPart[];context?:DecisionContext};
function decisionCases(p:Report):DecisionCase[]{
 const plans=p.evidence?.plans||[];
 return fixedRows(p).flatMap(row=>{
  const keys=(['pv','price'] as const).filter(k=>hasManual(row,k));
  const manual=keys.length>0;
  const chosen=manual?keys:(['pv','price'] as const).filter(k=>{const baseline=k==='pv'?row.baseline_pv:row.baseline_price,updated=k==='pv'?row.updated_pv:row.updated_price;return row.purpose==='intraday'&&numeric(baseline)&&numeric(updated)&&baseline!==updated&&row[k]===updated;});
  if(!chosen.length)return [];
  const parts:DecisionPart[]=chosen.map(key=>{const before=manual?beforeManual(row,key):(key==='pv'?row.baseline_pv:row.baseline_price),after=row[key],actual=key==='pv'?row.pv_actual:row.price_actual;return {key,name:key==='pv'?'出力参考':row.purpose==='intraday'?'实时价格参考':'日前价格参考',unit:key==='pv'?'MW':'美元/MWh',before,after,actual,change:numeric(before)&&numeric(after)&&numeric(actual)?Math.abs(after-actual)-Math.abs(before-actual):null,reason:manual?row.manual[key].reason:''};});
  return [{key:row.start+':'+(manual?'manual':'revision'),row,kind:manual?'manual' as const:'revision' as const,parts,context:plans.find(plan=>plan.plan_ref===row.plan_ref&&plan.status==='verified')}];
 }).sort((a,b)=>{const rank=(x:DecisionCase)=>x.kind==='manual'?(x.parts.some(p=>numeric(p.change)&&p.change>0)?0:1):2;return rank(a)-rank(b)||a.row.start.localeCompare(b.row.start);});
}
function caseTitle(c:DecisionCase){
 const action=c.kind==='manual'?(c.parts.length>1?'人工修改量价参考':numeric(c.parts[0].after)&&numeric(c.parts[0].before)?'人工'+(c.parts[0].after!>c.parts[0].before!?'上调':'下调')+c.parts[0].name:'人工修改参考'):'采用日内修订作研究参考';
 return c.row.start.slice(11,16)+' '+action;
}
function caseVerdict(c:DecisionCase){
 const known=c.parts.filter(p=>p.change!==null),improved=known.some(p=>p.change!<0),degraded=known.some(p=>p.change!>0);
 return !known.length?'尚无共同实际，暂不能检验这次选择':improved&&degraded?'不同分项表现相反，需要分别复查':degraded?'所选参考比原参考偏离实绩更多':improved?'所选参考比原参考更接近实绩':'已配对分项未比原参考更接近实绩';
}

function DecisionReview({cases,chosen,choose,inspect}:{cases:DecisionCase[];chosen:string;choose:(key:string)=>void;inspect:(start:string,target:'pv'|'price',comparison:'manual'|'revision')=>void}){
 const index=Math.max(0,cases.findIndex(c=>c.key===chosen)),c=cases[index];
 if(!c)return <p className="epr-empty" role="status">暂无调整事件</p>;
 const ctx=c.context,ready=ctx?.analysis?.mode==='llm_assisted'&&ctx.analysis.status==='succeeded'&&!ctx.analysis.manual_revision;
 return <section className="epr-decision-review" aria-label="关键决策逐件复盘"><div className="epr-case-topline"><header className="epr-case-heading" aria-live="polite"><h3>{caseTitle(c)}</h3><p>{c.row.start.slice(0,10)} UTC · 固定方案第{c.row.plan_version}版 · {ctx?.mode==='strict'?'严格截止范围记录':'历史研究记录'}</p>{ctx?.status==='verified'&&c.row.plan_ref&&<a href={'/?'+new URLSearchParams({page:'plan',plan:c.row.plan_ref,hour:c.row.start.slice(11,13)})}>查看该方案版本</a>}</header><div className="epr-case-pagination"><span>第 {index+1} / {cases.length} 件</span><div><button type="button" disabled={index===0} onClick={()=>choose(cases[index-1].key)}>上一件</button><button type="button" disabled={index+1===cases.length} onClick={()=>choose(cases[index+1].key)}>下一件</button></div></div></div>
  <div className="epr-decision-story"><section><h4>调整依据</h4><dl><div><dt>保存的理由</dt><dd>{c.kind==='manual'?[...new Set(c.parts.map(p=>p.reason).filter(Boolean))].join('；')||'未保存具体理由':'未保存分时采用理由'}</dd></div><div><dt>方案信息截止</dt><dd>{ctx?.cutoff_at?clock(ctx.cutoff_at):'未随原报告保存'}</dd></div><div><dt>原保存的研判</dt><dd>{ready?ctx.analysis?.summary:ctx?.analysis?.manual_revision?'采用值已变更，待重新研判':'缺对应研判'}</dd></div></dl></section>
   <section><h4>采用参考与实绩</h4>{c.parts.map(part=><div className="epr-decision-part" key={part.key}><b>{part.name}</b><p>{c.kind==='manual'?'人工调整前':'日前基线'} {measure(part.before)} → 所选参考 {measure(part.after)} {part.unit}</p><p>后续实际 {measure(part.actual)} {part.unit} · {part.change===null?'尚不能配对检验':part.change<0?'本时段偏离实绩更少':part.change>0?'本时段偏离实绩更多':'本时段偏离实绩相同'}</p><button type="button" className="energy-text-button" onClick={()=>inspect(c.row.start,part.key,c.kind==='manual'?'manual':'revision')}>查看这个时段的数值依据</button></div>)}</section>
   <section><h4>同点比较结果</h4><p className="epr-case-verdict">{caseVerdict(c)}。</p>{ctx?.archive_reason&&<p>{ctx.archive_reason}</p>}</section>
</div>
 </section>;
}
export type PeriodReportData=Report;
export function PeriodReportToolbar({report:p,period,observed,pending=false,submitting=false,choosePeriod,history,generate,dateControl,navigation,versionControl}:{report:Report|null;period:string;observed:string;pending?:boolean;submitting?:boolean;choosePeriod?:(period:string)=>void;history?:()=>void;generate?:()=>void;dateControl?:ReactNode;navigation?:ReactNode;versionControl?:ReactNode}){
 return <header className="epr-toolbar" aria-label="复盘报告工具栏"><div className="epr-toolbar-top">{navigation}
  <div className="epr-toolbar-actions">{p&&<EnergyDocumentDownload path={'/api/v1/energy/period-reports/'+p.id+'/document?'+new URLSearchParams({workspace_hash:p.instance_review.hash,archived:String(!!p.archive)})} name="总结" disabled={!!submitting||p.evidence?.status!=='verified'}/>}<button type="button" title="历史报告" aria-label="历史报告" disabled={submitting||!history} onClick={history}><History size={15} aria-hidden="true"/><span className="epr-history-label">历史报告</span></button><button type="button" className="primary-button" title={"按当前观察截止 "+clock(observed)+" 生成新报告"} disabled={pending||!generate} onClick={generate}><FilePlus2 size={15} aria-hidden="true"/>{pending?'生成中…':'生成复盘'}</button></div>
  </div><div className="epr-toolbar-scope">
  {dateControl?<div className="epr-toolbar-date">{dateControl}</div>:!navigation?<h2>业务复盘</h2>:null}
  <div className="epr-period" role="group" aria-label="复盘周期">{Object.entries(names).map(([key,name])=><button type="button" key={key} aria-pressed={period===key} disabled={pending||!choosePeriod} onClick={()=>choosePeriod?.(key)}>{name}报</button>)}</div>
  {p&&!dateControl&&<span className="epr-toolbar-record">{reportRange(p)}<small>UTC · 第{p.revision}版 · {p.simulation_id?'本轮观察':p.mode==='strict'?'固定截止':'历史研究'}</small></span>}
  {versionControl}<span className="epr-toolbar-cutoff">{p?"报告截止":"观察截止"} <time>{clock(p?.observed_until||observed)}</time></span>
  </div>
 </header>;
}
export function PeriodReportReader({report:p,children,changed,editingChanged,keepExperience}:{report:Report;children?:ReactNode;changed:()=>void;editingChanged:(value:boolean)=>void;keepExperience:(item:ReportInstance)=>void}){
 const [view,setView]=useState(''),[inspection,setInspection]=useState<Inspection|null>(null),[chosen,setChosen]=useState('');
 const cases=decisionCases(p),noPairs=!Object.values(p.body.metrics).some(metric=>metric.count>0);
 const [focus,setFocus]=useState('');
 function evidence(item:ReportInstance){
  if(item.id.startsWith('market-')||item.id.startsWith('direction-')){setFocus(item.id);setView('source');return;}
  setFocus('');
  if(item.id==='joint-coverage'||item.id.startsWith('event-')||item.id.startsWith('monitor-')){setView('diagnostics');return;}
  if(item.section==='risk'){setView('risk');return;}
  if(item.section==='settlement'){setView('business');return;}
  if(item.section==='adoption'){setView(item.id==='adoption-scope'&&p.trade?.length?'business':'records');return;}
  if(item.id.includes('spread')){const point=forecastRows(p)[0];if(point){setInspection({start:point.start,target:'spread',comparison:'day',serial:Date.now()});setView('hours');}else setView('results');return;}
  const points=forecastRows(p),point=points[0];
  if(point&&item.section==='prediction'){setInspection({start:point.start,target:item.id.includes('price')?'price':'pv',comparison:item.id.includes('day')?'day':'revision',serial:Date.now()});setView('hours');return;}
  setView('results');
 }
 return <>{p.trade?.map((t,i)=><section className="desk-review" key={i} aria-label="本期履约与资金">
   <strong>隔离演练 · 采用 {t.hours} 小时</strong><span>实物安排 <b>{t.volume}</b> MWh</span><span>实物交付 <b>{t.delivered}</b> MWh</span><span>绿电交付 <b>{t.green}</b> MWh</span>
   <span>待处理差异 <b>{t.issues}</b> 笔</span>{t.cash&&<span>待收 <b>{(t.cash.receivable/100).toFixed(2)}</b> 美元　待付 <b>{(t.cash.payable/100).toFixed(2)}</b> 美元</span>}
   <button type="button" className="energy-text-button" onClick={()=>setView('business')}>核对分项</button></section>)}<EnergyReportInstances report={p} changed={changed} editingChanged={editingChanged} evidence={evidence} keepExperience={keepExperience}>{children}</EnergyReportInstances>
  {view&&<EnergyReportEvidence reportId={p.id} scope={`${names[p.period]}报 · 第${p.revision}版 · ${reportRange(p)} · 观察截止 ${clock(p.observed_until)}`} view={view} choose={setView} close={()=>setView('')} panels={[
   ...(focus?[{key:'source',name:'本项明细',content:<SourceEvidence key={focus} report={p} focus={focus}/>}]:[]),
   {key:'diagnostics',name:'分层评价',content:<EnergyForecastEvaluation data={p.body.forecast_diagnostics}/>},
   {key:'results',name:'效果汇总',empty:noPairs?{title:'暂无共同样本',detail:'本报告尚无可配对的预测与实绩。'}:undefined,content:<PredictionResults report={p}/>},
   {key:'records',name:'调整记录',empty:cases.length?undefined:{title:'暂无调整记录',detail:'本报告未保存人工调整或采用差异。'},content:<DecisionReview cases={cases} chosen={chosen} choose={setChosen} inspect={(start,target,comparison)=>{setInspection({start,target,comparison,serial:Date.now()});setView('hours');}}/>},
   {key:'hours',name:'同点核对',content:<PeriodDiagnostics report={p} inspection={inspection} choose={(start,target,comparison)=>setInspection({start,target,comparison,serial:Date.now()})}/>},
   {key:'risk',name:'风险记录',empty:!p.body.risk_records?.length?{title:p.body.risk_records?'暂无风险记录':'风险快照未保存',detail:p.body.risk_records?'本报告没有记录风险触发或处置。':'本报告未保存可查阅的风险快照。'}:undefined,content:<RiskResults report={p}/>},
   {key:'business',name:'业务原件',empty:!p.trade?.length&&!p.body.business_records?.length&&!p.body.business_plans?.length?{title:'暂无关联业务原件',detail:'本报告未关联对应的合同或执行资料。'}:undefined,content:<>{!!p.trade?.length&&<EvidenceBook records={p.trade}/>}{!!p.body.business_records?.length&&<BusinessRecordEvidence rows={p.body.business_records}/>} {!!p.body.business_plans?.length&&<EnergyBusinessReport items={p.body.business_plans} observedUntil={p.observed_until}/>} {!p.trade?.length&&!p.body.business_records?.length&&!p.body.business_plans?.length&&<p className="energy-empty">本报告未关联业务原件</p>}</>},
   {key:'original',name:'原始记录',empty:forecastRows(p).length?undefined:{title:'暂无原始记录',detail:'本报告没有可查阅的逐时原始值。'},content:<OriginalReportRecords report={p} selected={inspection?.start} targetContext={inspection?.target==='spread'?'spread':inspection?.target==='price'?inspection.comparison==='day'?'day_price':'rt_price':'power'} choose={(start,target)=>setInspection(old=>({start,target:target==='power'?'pv':target==='spread'?'spread':'price',comparison:target==='day_price'||target==='spread'?'day':old?.comparison==='manual'?'manual':'revision',serial:Date.now()}))}/>}
  ].map(panel=>p.evidence?.status==='verified'?panel:{...panel,empty:{title:'逐时样本不可用',detail:'当前报告的固定依据暂不可核验。'}})}/>}
 </>;
}
function ReportApproval({report:p,opinion,setOpinion,confirmed,setConfirmed,pending,archive,openLesson}:{report:Report;opinion:string;setOpinion:(v:string)=>void;confirmed:boolean;setConfirmed:(v:boolean)=>void;pending:boolean;archive:()=>void;openLesson:()=>void}){
 return <div className="epr-approval-dialog">{p.archive?<div className="epr-confirmed"><div><b>{p.archive.operator_name}</b><p>{p.archive.opinion}</p><span>确认于 {clock(p.archive.confirmed_at)}</span></div><div><span>已留存 {p.lessons.length} 项结论</span>{(p.instance_review.items.some(i=>i.state==='approved'&&!p.lessons.some(l=>l.instance_id===i.id))||p.body.sections.some(s=>!p.lessons.some(l=>l.section_key===s.key)))&&<button type="button" disabled={!p.can_confirm||pending} onClick={openLesson}>留存报告结论</button>}</div></div>:<div className="epr-approval"><label className="epr-opinion">复核意见<input aria-label="报告复核意见" value={opinion} onChange={e=>setOpinion(e.target.value)} disabled={pending||!p.can_confirm} placeholder="填写核对结果、经验适用范围与待改进项"/></label><div className="epr-confirm-action"><label className="epr-check"><input type="checkbox" checked={confirmed} onChange={e=>setConfirmed(e.target.checked)} disabled={pending||!p.can_confirm}/>已核对报告及依据</label><button type="button" className="primary-button" disabled={pending||!p.can_confirm||!confirmed||opinion.trim().length<3||!p.instance_review.can_archive||p.body.analysis.status==='provider_failed'} onClick={archive}>确认并归档</button></div></div>}</div>;
}
export default function EnergyPeriodReport({ctx,relatedEvidence,dateControl,navigation}:{ctx:EContext;openPlan?:()=>void;relatedEvidence?:ReactNode;dateControl?:ReactNode;navigation?:ReactNode}){
 return <ReportScope key={ctx.source_id+':'+ctx.day+':'+(ctx.simulation?.id||'history')+':'+ctx.mode} ctx={ctx} relatedEvidence={relatedEvidence} dateControl={dateControl} navigation={navigation}/>;
}
function ReportScope({ctx,relatedEvidence,dateControl,navigation}:{ctx:EContext;relatedEvidence?:ReactNode;dateControl?:ReactNode;navigation?:ReactNode}){
 const [period,setPeriod]=useState('day'),[rid,setRid]=useState(''),[job,setJob]=useState(''),[busy,setBusy]=useState(false),[problem,setProblem]=useState(''),[revision,setRevision]=useState(0),[dialog,setDialog]=useState(''),[historyPage,setHistoryPage]=useState(0),[opinion,setOpinion]=useState(''),[confirmed,setConfirmed]=useState(false);
 const [lessonInstance,setLessonInstance]=useState('');
 const [modelScope,setModelScope]=useState('');
 const [matchConditions,setMatchConditions]=useState<MatchCondition[]>([]);
 const [lessonKey,setLessonKey]=useState('prediction'),[lessonKind,setLessonKind]=useState(''),[conditions,setConditions]=useState(''),[lessonReason,setLessonReason]=useState(''),[lessonPurpose,setLessonPurpose]=useState('');
 const [restored,setRestored]=useState(false),[notice,setNotice]=useState(''),[dirty,setDirty]=useState(false);
 const live=useRef(true),epoch=useRef(0),followJob=useRef(true),command=useRef<{fingerprint:string;key:string}|null>(null);
 const mutations=useRef<Record<string,{fingerprint:string;key:string}>>({});
 function mutationKey(kind:string,payload:unknown){const fingerprint=JSON.stringify(payload);if(mutations.current[kind]?.fingerprint!==fingerprint)mutations.current[kind]={fingerprint,key:operationKey()};return mutations.current[kind].key;}
 useEffect(()=>{live.current=true;return()=>{live.current=false;epoch.current++;};},[]);
 const scopeKey='period-report:'+ctx.source_id+':'+ctx.day+':'+(ctx.simulation?.id||'history')+':'+ctx.mode;
 useEffect(()=>{const prior=sessionStorage.getItem(scopeKey);if(prior)setJob(prior);const saved=sessionStorage.getItem(scopeKey+':selected');if(saved)setRid(saved);followJob.current=sessionStorage.getItem(scopeKey+':follow-job')!=='false';setRestored(true);},[scopeKey]);
 const task=useResource<{state:string;stage:number;stages:string[];message?:string;report_id?:string}>(job?'/api/v1/energy/period-reports/jobs/'+encodeURIComponent(job):null,0,1500);
 const report=useResource<Report>(rid?'/api/v1/energy/period-reports/'+encodeURIComponent(rid):null,revision,10000);
 const history=useResource<{items:{id:string;period:string;period_start:string;observed_until:string;revision:number;confirmed_at:string|null}[];total:number;page_size:number}>(dialog==='history'?'/api/v1/energy/period-reports?'+new URLSearchParams({source_id:ctx.source_id,page:String(historyPage)}):null,revision);
 useEffect(()=>{if(task.data?.state==='succeeded'&&task.data.report_id){if(followJob.current){setRid(task.data.report_id);sessionStorage.setItem(scopeKey+':selected',task.data.report_id);setOpinion('');setConfirmed(false);}sessionStorage.removeItem(scopeKey);sessionStorage.removeItem(scopeKey+':follow-job');setJob('');}else if(task.data?.state==='failed'){setProblem(task.data.message||'报告生成未完成');sessionStorage.removeItem(scopeKey);sessionStorage.removeItem(scopeKey+':follow-job');setJob('');}},[task.data]);
 const current=ctx.simulation?.current_business_time||ctx.simulation?.business_time||endOfPeriod(ctx.day,period);
 const observed=new Date(Math.min(Date.parse(current),Date.parse(endOfPeriod(ctx.day,period)))).toISOString();
 const available=useResource<{items:SavedReport[];total:number}>(restored?'/api/v1/energy/period-reports?'+new URLSearchParams({source_id:ctx.source_id,date:ctx.day,period,mode:ctx.mode,observed_until:observed,...(ctx.simulation?{simulation_id:ctx.simulation.id}:{})}):null,revision);
 useEffect(()=>{if(restored&&!rid&&!job&&available.data?.items.length){const id=available.data.items[0].id;setRid(id);sessionStorage.setItem(scopeKey+':selected',id);}},[restored,rid,job,available.data,scopeKey]);
 const pending=busy||!!job,p=report.data;
 const lessonChoices=p?.instance_review.items.filter(item=>item.state==='approved'&&!!item.fields.conclusion.trim()&&item.section===lessonKey&&!p.lessons.some(l=>l.instance_id===item.id))||[];
 const selectedLesson=lessonChoices.find(item=>item.id===lessonInstance)||lessonChoices[0];

 useEffect(()=>{if(p)setPeriod(p.period);},[p?.id]);
 async function generate(){if(pending)return;const token=++epoch.current;followJob.current=true;sessionStorage.setItem(scopeKey+':follow-job','true');setBusy(true);setProblem('');const payload={source_id:ctx.source_id,period,date:ctx.day,observed_until:observed,mode:ctx.mode,...(ctx.simulation?{simulation_id:ctx.simulation.id}:{})};const fingerprint=JSON.stringify(payload);if(command.current?.fingerprint!==fingerprint)command.current={fingerprint,key:operationKey()};try{const r=await request<{job_id:string}>('/api/v1/energy/period-reports',{key:command.current.key,payload});sessionStorage.setItem(scopeKey,r.job_id);if(!live.current||epoch.current!==token)return;setJob(r.job_id);command.current=null;}catch(e){if(live.current&&epoch.current===token)setProblem((e as Error).message);}finally{if(live.current&&epoch.current===token)setBusy(false);}}
 async function archive(){if(!p||pending||dirty||!p.instance_review.can_archive||!confirmed||opinion.trim().length<3)return;const token=++epoch.current;setBusy(true);setProblem('');const payload={confirmed:true,opinion:opinion.trim(),content_hash:p.content_hash,workspace_hash:p.instance_review.hash};try{await request('/api/v1/energy/period-reports/'+encodeURIComponent(p.id)+'/archive',{key:mutationKey('archive:'+p.id,payload),payload});if(live.current&&epoch.current===token){setRevision(n=>n+1);setConfirmed(false);setDialog('');}}catch(e){if(live.current&&epoch.current===token)setProblem((e as Error).message);}finally{if(live.current&&epoch.current===token)setBusy(false);}}
 async function lesson(){if(!p?.archive||pending||!lessonPurpose||!lessonKind)return;const token=++epoch.current;setBusy(true);setProblem('');const payload={section_key:lessonKey,...(selectedLesson?{instance_id:selectedLesson.id}:{}),conclusion:lessonKind,conditions,reason:lessonReason,purpose:lessonPurpose,model_scope:modelScope,match_conditions:matchConditions,confirmed:true};try{await request('/api/v1/energy/period-reports/'+encodeURIComponent(p.id)+'/lessons',{key:mutationKey('lesson:'+p.id,payload),payload});if(live.current&&epoch.current===token){setRevision(n=>n+1);setDialog('');setLessonPurpose('');}}catch(e){if(live.current&&epoch.current===token)setProblem((e as Error).message);}finally{if(live.current&&epoch.current===token)setBusy(false);}}
 function openLesson(item?:ReportInstance){if(!p)return;const first=item||p.instance_review.items.find(i=>i.state==='approved'&&i.fields.conclusion.trim()&&!p.lessons.some(l=>l.instance_id===i.id));setLessonKey(first?.section||p.body.sections.find(s=>!p.lessons.some(l=>l.section_key===s.key))?.key||'prediction');setLessonInstance(first?.id||'');setLessonKind('');setLessonPurpose('');setModelScope('');setMatchConditions([]);setConditions('');setLessonReason('');setDialog('lesson');}
 function open(id:string){epoch.current++;followJob.current=false;sessionStorage.setItem(scopeKey+':follow-job','false');setRid(id);sessionStorage.setItem(scopeKey+':selected',id);setDialog('');setOpinion('');setConfirmed(false);setProblem('');}
 function choosePeriod(value:string){epoch.current++;setPeriod(value);setRid('');sessionStorage.removeItem(scopeKey+':selected');setProblem('');setNotice('');command.current=null;}
 const choices=available.data?.items||[],versions=p&&!choices.some(r=>r.id===p.id)?[p,...choices]:choices;
 const versionControl=p?(versions.length>1?<BusinessSelect className="epr-version-picker" aria-label="选择保存复盘版本" value={p.id} disabled={busy||dirty} onChange={e=>open(e.target.value)}>{versions.map(r=><option value={r.id} key={r.id}>第{r.revision}版 · {clock(r.created_at).slice(5)}</option>)}</BusinessSelect>:<span className="epr-single-version">第{p.revision}版</span>):null;
 const stage=task.data?.stage??0;
 return <section className="energy-period-report epr-saved-workspace" aria-label="日周月业务复盘报告">
  <PeriodReportToolbar report={p} period={period} observed={observed} pending={pending||dirty} submitting={busy||dirty} dateControl={dateControl} navigation={navigation} versionControl={<>{versionControl}{p&&(p.period!=='day'||p.period_start.slice(0,10)!==ctx.day)&&<span className="epr-origin-range">报告期间 {reportRange(p)} UTC</span>}{p?.simulation_id&&p.simulation_id!==ctx.simulation?.id&&<span className="epr-historical-report">历史轮次</span>}</>} choosePeriod={choosePeriod} history={()=>setDialog('history')} generate={()=>void generate()}/>
  {job&&<ol className="epr-progress" aria-label="报告实际生成进度">{['汇总记录','计算效果','核对处置','形成报告'].map((s,i)=><li key={s} data-state={stage>i?'done':stage===i?'current':'pending'} aria-current={stage===i?'step':undefined}>{stage>i&&<Check size={14} aria-hidden="true"/>}{s}</li>)}</ol>}
  {notice&&<p role="status" className="energy-success">{notice}</p>}{(problem||task.error||report.error||available.error)&&<p role="alert" className="energy-error">{problem||task.error||report.error||available.error}</p>}
  {p?<>
   {p.body.analysis.status==='provider_failed'&&<p role="alert" className="energy-error">文字分析未完成，请重新生成。</p>}
   <PeriodReportReader key={p.id} report={p} changed={()=>setRevision(n=>n+1)} editingChanged={setDirty} keepExperience={openLesson}>
    <footer className="epr-review-footer"><EnergyFeedbackTrial key={p.id} rid={p.id} hash={p.content_hash} archived={!!p.archive} disabled={pending||dirty}/><div><strong>{p.archive?'报告已归档':'待人工复核'}</strong><small>生成 {clock(p.created_at)}</small></div><EnergyDocumentDownload path={'/api/v1/energy/period-reports/'+p.id+'/document?'+new URLSearchParams({workspace_hash:p.instance_review.hash,archived:String(!!p.archive),full:'true'})} name="审核明细" disabled={pending||dirty||p.evidence?.status!=='verified'}/>{p.can_confirm&&p.source_id===ctx.source_id&&<button type="button" disabled={pending} onClick={()=>{setNotice('');setDialog('improvement');}}>登记改进</button>}<button type="button" disabled={!p.archive&&(dirty||!p.instance_review.can_archive)} className={p.archive?'':'primary-button'} onClick={()=>setDialog('approval')}>{p.archive?'归档与经验':'确认归档'}</button></footer>
   </PeriodReportReader>
  </>:<div className="epr-empty-state" role="status"><BookOpen size={20} aria-hidden="true"/><h3>{job?'正在生成本期复盘':report.loading||available.loading||!restored?'正在读取保存报告':available.error?'保存报告读取失败':'暂无已保存复盘'}</h3></div>}
 {!p&&relatedEvidence&&<section className="epr-original-record"><h3>本轮原记录</h3>{relatedEvidence}</section>}
 {dialog&&<EnergyDialog title={dialog==='approval'?(p?.archive?'报告归档记录':'复核并归档报告'):dialog==='history'?'历史复盘报告':dialog==='improvement'?'登记改进事项':dialog==='lesson'?'留存报告结论':p?.body.sections.find(s=>s.key===dialog)?.name||'本报告计算依据'} close={()=>{if(!busy)setDialog('');}}>
 {dialog==='improvement'&&p?<EnergyReviewImprovement reportId={p.id} instances={p.instance_review.items} sourceId={p.source_id} reportName={names[p.period]+'报 · '+reportRange(p)+' · 第'+p.revision+'版 · 观察至 '+clock(p.observed_until)} close={()=>setDialog('')} saved={()=>{setDialog('');setNotice('改进事项已登记，待处理。');}}/>:dialog==='approval'&&p?<ReportApproval report={p} opinion={opinion} setOpinion={setOpinion} confirmed={confirmed} setConfirmed={setConfirmed} pending={pending} archive={()=>void archive()} openLesson={()=>openLesson()}/>:dialog==='lesson'&&p?<div className="epr-lesson"><fieldset><legend>报告模块</legend><ChoiceButtons label="留存结论所属模块" value={lessonKey} choose={key=>{setLessonKey(key);setLessonInstance('');setConditions('');setLessonReason('');}} options={p.body.sections.map(s=>({key:s.key,name:s.name,disabled:p.instance_review.items.some(i=>i.state==='approved')?!p.instance_review.items.some(i=>i.section===s.key&&i.state==='approved'&&!p.lessons.some(l=>l.instance_id===i.id)):p.lessons.some(x=>x.section_key===s.key)}))}/></fieldset>{!!lessonChoices.length&&<label>复盘实例<BusinessSelect aria-label="选择经验来源实例" value={selectedLesson?.id||''} onChange={e=>{setLessonInstance(e.target.value);setConditions('');setLessonReason('');}}>{lessonChoices.map(item=><option key={item.id} value={item.id}>{item.title}{item.facts.find(f=>f.label==='原始时段')?' · '+item.facts.find(f=>f.label==='原始时段')!.text:''}</option>)}</BusinessSelect></label>}<fieldset><legend>结论</legend><ChoiceButtons label="经验结论" value={lessonKind} choose={setLessonKind} options={[{key:"uncertain",name:"仍需观察"},{key:"supported",name:"本范围有样本支持"},{key:"counterexample",name:"发现反例"}]}/></fieldset><label>复用范围<select aria-label="经验模型适用范围" value={modelScope} onChange={e=>setModelScope(e.target.value)}><option value="">请选择</option><option value="source_version">同一来源数据版本，逐次核对适用条件</option><option value="same_models">仅相同模型版本</option></select></label><EnergyExperienceConditions rows={matchConditions} set={setMatchConditions}/><label>适用条件<input aria-label="报告结论适用条件" value={conditions} onChange={e=>setConditions(e.target.value)}/></label><label>确认理由<input aria-label="报告结论确认理由" value={lessonReason} onChange={e=>setLessonReason(e.target.value)}/></label><label>适用业务<select aria-label="报告经验适用业务" value={lessonPurpose} onChange={e=>setLessonPurpose(e.target.value)}><option value="">请选择</option><option value="day_ahead">日前量价</option><option value="intraday">日内调整</option><option value="both">日前与日内</option></select></label><button className="primary-button" disabled={pending||!lessonPurpose||!lessonKind||!modelScope||conditions.trim().length<3||lessonReason.trim().length<3||(selectedLesson?p.lessons.some(x=>x.instance_id===selectedLesson.id):p.lessons.some(x=>x.section_key===lessonKey))} onClick={()=>void lesson()}>确认经验并供后续核对</button></div>:<>
 {dialog==='history'?<>{history.error&&<p role="alert">{history.error}</p>}{history.data?.items.map(r=><button className="epr-history-item" key={r.id} onClick={()=>open(r.id)}><b>{r.period_start.slice(0,10)} · {names[r.period]}复盘 · 第{r.revision}版</b><span>观察至{clock(r.observed_until)} · {r.confirmed_at?'已归档':'待复核'}</span></button>)}{history.loading&&<p role="status">正在读取历史报告…</p>}{history.data?.total===0&&!history.error&&<p>当前来源尚无报告。</p>}<div className="epr-pages"><button disabled={historyPage===0} onClick={()=>setHistoryPage(n=>n-1)}>上一页</button><span>{historyPage+1} / {Math.max(1,Math.ceil((history.data?.total||0)/5))}</span><button disabled={(historyPage+1)*5>=(history.data?.total||0)} onClick={()=>setHistoryPage(n=>n+1)}>下一页</button></div></>:p?<div className="energy-period-report epr-evidence-dialog">{dialog==='metrics'?<><h3>原报告保存的汇总指标</h3><EvidenceTable name="原报告汇总指标" labels={['评价对象','共同小时','原值平均绝对误差','修订平均绝对误差']} rows={Object.entries(p.body.metrics).map(([k,v])=>({key:k,cells:[{power_revision:'功率修正',power_adoption:'模型与采用功率',price_revision:'实时价格修正',price_adoption:'模型与采用价格',day_price:'日前价格',spread:'直接价差'}[k]||'评价分项',v.count,<>{measure(v.before_mae)}<small>{v.unit}</small></>,<>{measure(v.after_mae)}<small>{v.unit}</small></>]}))}/></>:p.body.sections.filter(s=>s.key===dialog).map(s=><ReportSection key={s.key} report={p} section={s}/>)}</div>:null}
 </>}
 </EnergyDialog>}
 </section>;
}
