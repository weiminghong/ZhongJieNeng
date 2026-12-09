import {useEffect,useId,useRef,useState} from 'react';
import {Activity,BookOpen,ChartNoAxesCombined,Check,ClipboardCheck,FilePlus2,History,Lightbulb,ReceiptText,ShieldAlert} from 'lucide-react';
import {request,useResource,operationKey} from './api';
import EnergyDialog from './EnergyDialog';
import EnergyReviewImprovement from './EnergyReviewImprovement';
import type {ReactNode} from 'react';
import type {EContext,ReviewSample} from './energyTypes';
import './styles/energy-period-report.css';

type Section={key:string;name:string;rows:{label:string;text:string}[];agent_items?:{title:string;text:string;evidence:string[]}[]};
type FixedSample=ReviewSample & {day_price_actual:number|null;rt_price_actual:number|null;plan_ref?:string;plan_version:number|null;purpose:string;sample_kind?:string};
type DecisionContext={plan_ref:string;version:number;status:string;purpose?:string;mode?:string;created_at?:string;cutoff_at?:string;reason?:string;archived_at?:string;archive_reason?:string;analysis?:{mode?:string;status?:string;intent?:string;summary?:string;manual_revision?:boolean;recommendations?:{title:string;text:string;evidence:string[]}[];counterview?:{title:string;text:string;evidence:string[]}[]};evidence?:{id:string;name:string;text:string;start:string|null;kind:string}[]};
type RiskRecord={start:string|null;end:string|null;name:string;text:string;handling:{at:string;state_name:string;reason:string}|null};
type BusinessRecordSnapshot={id:string;object_name:string;kind_name:string;version:number;start:string;end:string;origin_name:string;basis:string;values:Record<string,string|number>};
type Report={id:string;source_id:string;period:string;period_start:string;period_end:string;observed_until:string;revision:number;created_at:string;content_hash:string;operator_name:string;can_confirm:boolean;mode?:string;simulation_id?:string|null;lessons:{section_key:string;conditions:string;conclusion:string;reason?:string}[];archive:{confirmed_at:string;opinion:string;operator_name:string}|null;evidence?:{status:'verified'|'unavailable';points:FixedSample[];forecasts?:FixedSample[]|null;plans?:DecisionContext[];issues:{start:string|null;reason:string}[]};body:{business_records?:BusinessRecordSnapshot[];summary:string;covered_hours:number;expected_hours:number;pending_risks:number;scope_kind?:string;prediction_hours?:number;actual_hours?:number;risk_records?:RiskRecord[];sections:Section[];metrics:Record<string,{count:number;before_mae:number|null;after_mae:number|null;change:number|null;unit:string}>;analysis:{mode:string;status:string;summary:string};excluded:{start:string;reason:string}[]}};
const clock=(v:string)=>v.replace('T',' ').slice(0,16)+' UTC';
function endOfPeriod(day:string,period:string){const d=new Date(day+'T00:00:00Z');if(period==='day')d.setUTCDate(d.getUTCDate()+1);else if(period==='week')d.setUTCDate(d.getUTCDate()+7-((d.getUTCDay()+6)%7));else{d.setUTCDate(1);d.setUTCMonth(d.getUTCMonth()+1);}return d.toISOString();}
const names:Record<string,string>={day:'日',week:'周',month:'月'};
const sectionIcons:Record<string,typeof Activity>={prediction:ChartNoAxesCombined,adoption:ClipboardCheck,risk:ShieldAlert,settlement:ReceiptText,improvement:Lightbulb,experience:BookOpen};
const experienceCategories:Record<string,string>={power:'出力校正',price:'价格校正',day_power:'出力偏差',day_price:'电价偏差',adoption:'人工干预',risk:'研判衔接',evidence:'依据留存',prediction:'数据质量'};
function reportRange(p:Report){
 const lastDay=new Date(Date.parse(p.period_end)-1).toISOString().slice(0,10);
 return p.period==='day'?p.period_start.slice(0,10):p.period_start.slice(0,10)+' 至 '+lastDay;
}
function ReportSection({section:s,report:p,show}:{section:Section;report:Report;show?:(key:string)=>void}){
 const Icon=sectionIcons[s.key]||Activity;
 const rows=s.key==='prediction'?<PredictionResults report={p}/>:s.key==='adoption'?<ManualResults report={p}/>:s.key==='risk'?<RiskResults report={p}/>:null;
 return <section className="epr-report-section" aria-label={s.name}>
  <header><div><Icon size={18} aria-hidden="true"/><h3>{s.name}</h3></div>{show&&<button type="button" className="energy-text-button" onClick={()=>show(s.key)} aria-label={s.name+'：查看依据'}>查看依据</button>}</header>
  {rows||<dl>{s.rows.map(r=><div key={r.label}><dt>{r.label}</dt><dd>{s.key==='experience'&&r.label==='状态'&&p.lessons.length?'已人工留存 '+p.lessons.length+' 项结论':r.text}</dd></div>)}</dl>}
  {s.key==='improvement'&&<>{p.body.excluded.map(x=><p className="epr-evidence-note" key={x.start}>{clock(x.start)}：{x.reason}</p>)}<p className="epr-evidence-note">原因确认、责任人和完成期限尚未登记，不能视为改进已经完成。</p></>}
  {s.key==='experience'&&p.lessons.map(l=><div className="epr-saved-lesson" key={l.section_key}><b>{p.body.sections.find(x=>x.key===l.section_key)?.name} · {{supported:'本范围有样本支持',counterexample:'发现反例',uncertain:'仍需观察'}[l.conclusion]||'已留存'}</b><p>适用条件：{l.conditions}</p>{l.reason&&<p>确认理由：{l.reason}</p>}</div>)}
  {s.key==='settlement'&&p.body.business_records?.length&&<BusinessRecordEvidence rows={p.body.business_records}/>}
  {s.agent_items?.map((item,index)=><div className="epr-agent-result" key={index}><b>{item.title}</b><p>{item.text}</p></div>)}
 </section>;
}
const numeric=(v:unknown):v is number=>typeof v==='number'&&Number.isFinite(v);
const measure=(v:number|null|undefined)=>!numeric(v)?'—':v!==0&&Math.abs(v)<.005?'≈0':v.toLocaleString('zh-CN',{maximumFractionDigits:2});
const signed=(v:number|null|undefined)=>numeric(v)?(v>0?'+':'')+measure(v):'—';
const differenceName=(v:number|null)=>v===null?'未配对':v<0?'改善':v>0?'退化':'持平';
function BusinessRecordEvidence({rows}:{rows:BusinessRecordSnapshot[]}){
 return <><p className="epr-evidence-note">以下固定为生成时登记的研究资料或原件声明；不作为已核验的结算、交易主体或收益。</p><EvidenceTable name="报告固定业务资料" labels={['业务对象与环节','覆盖时段 · UTC','登记数值','资料与依据']} rows={rows.map(r=>{const v=r.values,currency=v.currency==='USD'?'美元':v.currency==='CNY'?'人民币':'原件币种未明';return {key:r.id,cells:[<>{r.object_name}<small>{r.kind_name}{v.stage==='day_ahead'?' · 日前':v.stage==='real_time'?' · 实时':''} · 第{r.version}版</small></>,<>{clock(r.start)}<small>至 {clock(r.end)}</small></>,<>{typeof v.quantity==='number'&&<span>{measure(v.quantity)} MWh </span>}{typeof v.price==='number'&&<span>{measure(v.price)} {currency}/MWh </span>}{typeof v.amount==='number'&&<span>原账单 {measure(v.amount)} {currency}<small>{v.amount_basis==='net'?'净额声明':v.amount_basis==='gross'?'毛额声明':'原件口径未说明'} · 未核验</small></span>}</>,<>{r.origin_name}<small>{r.basis}</small></>]};})}/></>;
}
type Measure='baseline_pv'|'updated_pv'|'model_pv'|'pv'|'baseline_price'|'updated_price'|'model_price'|'price'|'pv_actual'|'day_price_actual'|'rt_price_actual'|'price_actual'|'spread'|'spread_actual';
type Comparison={row:FixedSample;before:number;after:number;actual:number;change:number};
function paired(rows:FixedSample[],left:Measure,right:Measure,actual:Measure):Comparison[]{
 return rows.flatMap(row=>{const before=row[left],after=row[right],value=row[actual];return numeric(before)&&numeric(after)&&numeric(value)?[{row,before,after,actual:value,change:Math.abs(after-value)-Math.abs(before-value)}]:[];});
}
function statistics(rows:Comparison[]){
 const count=rows.length;
 return {count,before:count?rows.reduce((n,r)=>n+Math.abs(r.before-r.actual),0)/count:null,after:count?rows.reduce((n,r)=>n+Math.abs(r.after-r.actual),0)/count:null,improved:rows.filter(r=>r.change<0).length,degraded:rows.filter(r=>r.change>0).length,unchanged:rows.filter(r=>r.change===0).length};
}
function fixedRows(p:Report){return p.evidence?.status==='verified'?p.evidence.points:[];}
function forecastRows(p:Report){return p.evidence?.status==='verified'?(p.evidence.forecasts?.length?p.evidence.forecasts:p.evidence.points):[];}
function reportConclusion(p:Report){
 if(p.body.analysis.mode!=='deterministic_tools_only'||p.evidence?.status!=='verified')return p.body.summary;
 const points=forecastRows(p).filter(r=>r.purpose==='intraday');
 return [{name:'功率修正',values:statistics(paired(points,'baseline_pv','updated_pv','pv_actual'))},{name:'实时价格修正',values:statistics(paired(points,'baseline_price','updated_price','rt_price_actual'))}].map(t=>t.values.count?`${t.name}在本期共同样本上${t.values.after!<t.values.before!?'误差减少':t.values.after!>t.values.before!?'误差增加':'误差持平'}`:`${t.name}缺少共同样本`).join('；')+'。人工干预效果及未处置风险需分别核对。';
}
function EvidenceUnavailable({report:p}:{report:Report}){
 return <p className="epr-evidence-note" role="status">{p.evidence?.issues[0]?.reason||'此报告尚无可核验的固定逐时样本，保留原汇总；不从最新记录补齐。'}</p>;
}
function EvidenceTable({name,labels,rows,selected,locateVersion=0}:{name:string;labels:string[];rows:{key:string;cells:ReactNode[]}[];selected?:string;locateVersion?:number}){
 const [page,setPage]=useState(0);const pages=Math.max(1,Math.ceil(rows.length/5)),current=Math.min(page,pages-1);
 const index=selected?rows.findIndex(r=>r.key===selected):-1;
 useEffect(()=>{if(index>=0)setPage(Math.floor(index/5));},[selected,index,locateVersion]);
 return <><table className="epr-evidence-table" aria-label={name}><thead><tr>{labels.map(label=><th scope="col" key={label}>{label}</th>)}</tr></thead><tbody>{rows.slice(current*5,current*5+5).map(row=><tr key={row.key} aria-selected={selected?row.key===selected:undefined}>{row.cells.map((cell,i)=>i===0?<th scope="row" key={i}>{cell}</th>:<td key={i} data-label={labels[i]}>{cell}</td>)}</tr>)}</tbody></table>{rows.length>5&&<nav className="epr-pages" aria-label={name+'分页'}><button type="button" disabled={current===0} onClick={()=>setPage(current-1)}>上一页</button><span>第{current+1}/{pages}页 · 共{rows.length}项</span><button type="button" disabled={current+1>=pages} onClick={()=>setPage(current+1)}>下一页</button></nav>}</>;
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
 return <><p className="epr-evidence-note">误差单位见各行。日内价格两侧都对照同一实时实际；“—”表示无此对比或缺样本。</p><EvidenceTable name="各目标共同样本结果" labels={['评价对象','共同小时','原值误差','修订误差','判断']} rows={targets.map(t=>{const d=statistics(t.data);return {key:t.key,cells:[<>{t.name}<small>{t.unit}</small></>,d.count,measure(d.before),t.revision?measure(d.after):'—',t.revision&&d.count?<>{differenceName(d.after!-d.before!)}<small>改善{d.improved} / 退化{d.degraded}</small></>:d.count?'基线误差':'未配对']};})}/><p className="epr-evidence-note">以上为平均绝对误差。功率沿用原模型截零比较口径，原始实际保留在同点详情。</p></>;
}
function ManualResults({report:p}:{report:Report}){
 if(p.evidence?.status!=='verified')return <EvidenceUnavailable report={p}/>;
 const entries=fixedRows(p).flatMap(row=>(['pv','price'] as const).flatMap(key=>{const part=row.manual?.[key];if(!part||part.value===part.original)return [];const model=key==='pv'?row.model_pv:row.model_price,adopted=row[key],actual=key==='pv'?row.pv_actual:row.price_actual;const change=numeric(model)&&numeric(adopted)&&numeric(actual)?Math.abs(adopted-actual)-Math.abs(model-actual):null;return [{row,key,reason:part.reason,model,adopted,change,unit:key==='pv'?'MW':'美元/MWh',name:key==='pv'?'功率':row.purpose==='intraday'?'实时价格':'日前价格'}];}));
 if(!entries.length)return <p className="epr-evidence-note">本期未记录实际改变采用值的人工调整，不能把模型整体误差变化记作人工贡献。</p>;
 return <><p className="epr-evidence-note">逐条比较“固定模型值 → 人工采用值”，只在本次实际修改且有共同实际的点上评价。</p><EvidenceTable name="人工修改与效果" labels={['时段 · UTC','修改对象','模型 → 采用','当时理由','绝对误差变化']} rows={entries.map(e=>({key:e.row.start+e.key,cells:[<>{e.row.start.slice(0,10)}<small>{e.row.start.slice(11,16)} · 方案第{e.row.plan_version}版</small></>,e.name,<>{measure(e.model)} → {measure(e.adopted)}<small>{e.unit}</small></>,e.reason||'未保存理由',<>{signed(e.change)} {e.unit}<small>{differenceName(e.change)}</small></>]}))}/></>;
}
function RiskResults({report:p}:{report:Report}){
 if(p.body.scope_kind==='forecast_only'||p.body.scope_kind==='quality_only')return <p className="epr-evidence-note">本报告已独立核对预测与实绩；方案采用和人工处置记录尚未提供，可后续补充。</p>;
 const items=p.body.risk_records;
 if(!items)return <><p>待登记处置 {p.body.pending_risks} 项。</p><p className="epr-evidence-note">旧报告未保存逐项风险与处置快照，无法从当前状态补写历史处理结果。</p></>;
 if(!items.length)return <p className="epr-evidence-note">本报告纳入的固定时段没有已登记触发记录；不据此推断其他时段无风险。</p>;
 return <><EvidenceTable name="风险触发与处置快照" labels={['触发时段 · UTC','风险与触发依据','处置及已记录结果']} rows={items.map((r,i)=>({key:String(i),cells:[r.start?<>{r.start.slice(0,10)}<small>{r.start.slice(11,16)}{r.end?'–'+r.end.slice(11,16):''}</small></>:'时段待核对',<><b>{r.name}</b><p>{r.text}</p></>,r.handling?<><b>{r.handling.state_name}</b><p>{r.handling.reason||'未保存处理理由'}</p><small>{clock(r.handling.at)}</small></>:<><b>未登记处理</b><p>暂无处理措施与结果记录</p></>]}))}/><p className="epr-evidence-note">以上状态固定在报告生成时；“已知悉”或已写意见不等于风险解除。</p></>;
}
type CompareMode='revision'|'manual'|'day';
type Inspection={start:string;target:'pv'|'price';comparison:CompareMode;serial:number};
function PeriodDiagnostics({report:p,inspection}:{report:Report;inspection:Inspection|null}){
 const [target,setTarget]=useState<'pv'|'price'>('pv'),[comparison,setComparison]=useState<CompareMode>('revision'),[chosen,setChosen]=useState('');
 useEffect(()=>{if(inspection){setTarget(inspection.target);setComparison(inspection.comparison);setChosen(inspection.start);}},[inspection]);
 if(p.evidence?.status!=='verified')return null;
 const manual=comparison==='manual',single=comparison==='day',points=(manual?fixedRows(p):forecastRows(p)).filter(r=>manual?!!r.manual?.[target]&&r.manual[target].value!==r.manual[target].original:single||r.purpose==='intraday'),power=target==='pv',unit=power?'MW':'美元/MWh',left:Measure=manual?(power?'model_pv':'model_price'):(power?'baseline_pv':'baseline_price'),right:Measure=single?left:manual?(power?'pv':'price'):(power?'updated_pv':'updated_price'),actual:Measure=power?'pv_actual':single?'day_price_actual':manual?'price_actual':'rt_price_actual';
 const comparisons=paired(points,left,right,actual),mapped=new Map(comparisons.map(r=>[r.row.start,r]));
 const ordered=[...points].sort((a,b)=>{const x=mapped.get(a.start),y=mapped.get(b.start);return x&&y?y.change-x.change||Math.abs(y.after-y.actual)-Math.abs(x.after-x.actual)||a.start.localeCompare(b.start):x?-1:y?1:a.start.localeCompare(b.start);});
 const point=points.find(r=>r.start===chosen)||ordered[0],match=point?mapped.get(point.start):undefined;
 return <section className="epr-diagnostics" aria-label="重点偏差与当时依据"><header><div><h3>重点偏差与当时依据</h3><p>{single?'优先列出绝对偏差较大的时段。':'同一目标内优先列出退化时段。'}点击时段核对原值与当时记录。</p></div><ChoiceButtons label="偏差明细评价目标" value={target} options={[{key:'pv',name:'功率'},{key:'price',name:'价格'}]} choose={v=>{setTarget(v as 'pv'|'price');setChosen('');}}/></header><ChoiceButtons label="偏差比较口径" value={comparison} choose={v=>{setComparison(v as CompareMode);setChosen('');}} options={[{key:'day',name:'日前预测与实绩'},{key:'revision',name:'日前与日内修正'},{key:'manual',name:'模型与人工采用'}]}/>
  <EvidenceTable key={target+comparison} name="逐时偏差明细" selected={point?.start} locateVersion={inspection?.serial} labels={single?['时段 · UTC','日前预测','同目标实绩','有符号偏差','绝对偏差']:['时段 · UTC',manual?'原模型参考':'日前基线',manual?'人工采用':'日内修订','共同实际',manual?'模型误差 / 采用误差':'原误差 / 修订误差','绝对误差变化']} rows={ordered.map(r=>{const m=mapped.get(r.start),hour=<button type="button" aria-pressed={point?.start===r.start} onClick={()=>setChosen(r.start)}>{r.start.slice(0,10)}<small>{r.start.slice(11,16)}–{r.end.slice(11,16)}</small></button>;return {key:r.start,cells:single?[hour,measure(r[left]),measure(r[actual]),m?signed(m.before-m.actual):'未配对',m?measure(Math.abs(m.before-m.actual)):'未配对']:[hour,measure(r[left]),measure(r[right]),measure(r[actual]),m?<>{signed(m.before-m.actual)} / {signed(m.after-m.actual)}</>:'未配对',m?<>{signed(m.change)}<small>{differenceName(m.change)}</small></>:'未配对']};})}/>
  {!ordered.length&&<p className="epr-evidence-note">当前比较口径没有已保存的对应时段。</p>}<p className="epr-evidence-note">数值单位：{unit}。有符号误差 = 预测 − 实际；缺测不计作零误差。明细仅包含本报告纳入的小时。</p>
  {point&&<div className="epr-point-details" aria-live="polite"><div><h4>{point.start.slice(0,10)} {point.start.slice(11,16)}–{point.end.slice(11,16)} UTC</h4><p>{point.sample_kind==='forecast'?'已保存模型预测':`固定方案第${point.plan_version}版`} · {match?single?'已配对':differenceName(match.change):'缺共同实际'}</p><dl><div><dt>核对结果</dt><dd>{match?single?`绝对偏差 ${measure(Math.abs(match.before-match.actual))} ${unit}`:`绝对误差 ${measure(Math.abs(match.before-match.actual))} → ${measure(Math.abs(match.after-match.actual))} ${unit}`:'预测或实际未齐，本时段不计入评价。'}</dd></div>{power&&<div><dt>原始功率实际</dt><dd>{measure(point.raw_pv_actual)} MW</dd></div>}{manual&&<div><dt>人工修改理由</dt><dd>{point.manual?.[power?'pv':'price']?.reason||'该分项未保存人工修改理由'}</dd></div>}</dl></div><div><h4>{power?'原因核对':'价格误差拆分'}</h4>{!power&&point.price_error_parts?<dl><div><dt>日前价误差</dt><dd>{signed(point.price_error_parts.day)} 美元/MWh</dd></div><div><dt>价差预测误差</dt><dd>{signed(point.price_error_parts.spread)} 美元/MWh</dd></div><div><dt>人工价格差量</dt><dd>{signed(point.price_error_parts.manual)} 美元/MWh</dd></div></dl>:<p>本报告尚未绑定该时段天气、运行与事件等原因证据。</p>}<p className="epr-evidence-note">先定位偏差环节，具体业务原因待对应资料核验。</p></div></div>}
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
  const keys=(['pv','price'] as const).filter(k=>row.manual?.[k]&&row.manual[k].value!==row.manual[k].original);
  const manual=keys.length>0;
  const chosen=manual?keys:(['pv','price'] as const).filter(k=>{const baseline=k==='pv'?row.baseline_pv:row.baseline_price,updated=k==='pv'?row.updated_pv:row.updated_price;return row.purpose==='intraday'&&numeric(baseline)&&numeric(updated)&&baseline!==updated&&row[k]===updated;});
  if(!chosen.length)return [];
  const parts:DecisionPart[]=chosen.map(key=>{const before=manual?(key==='pv'?row.model_pv:row.model_price):(key==='pv'?row.baseline_pv:row.baseline_price),after=row[key],actual=key==='pv'?row.pv_actual:row.price_actual;return {key,name:key==='pv'?'出力参考':row.purpose==='intraday'?'实时价格参考':'日前价格参考',unit:key==='pv'?'MW':'美元/MWh',before,after,actual,change:numeric(before)&&numeric(after)&&numeric(actual)?Math.abs(after-actual)-Math.abs(before-actual):null,reason:manual?row.manual[key].reason:''};});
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
function caseFollowup(c:DecisionCase){
 return c.parts.some(p=>numeric(p.change)&&p.change>0)?'复核这次调整所依据的信息，再判断是否作为反例留存。':c.parts.some(p=>numeric(p.change)&&p.change<0)?'核对调整理由与适用条件，确认后再作为候选经验留存。':'补齐实际和当时依据，再确认这次选择是否值得沿用。';
}
type ExperienceBasis='risk'|'power'|'price'|'day_power'|'day_price';
type ExperienceNote={key:string;title:string;finding:string;action:string;basis:string;caseKey?:string};
const noteBasis=(note:ExperienceNote):ExperienceBasis|undefined=>['risk','power','price','day_power','day_price'].includes(note.key)?note.key as ExperienceBasis:undefined;
function experienceNotes(p:Report,cases:DecisionCase[]):ExperienceNote[]{
 const result:ExperienceNote[]=[],manual=cases.filter(c=>c.kind==='manual'),bad=manual.find(c=>c.parts.some(x=>numeric(x.change)&&x.change>0)),good=manual.find(c=>c.parts.some(x=>numeric(x.change)&&x.change<0));
 if(bad&&good){
  result.push({key:'adoption',title:bad.key===good.key?'量、价调整的效果应分别核验':'人工调整需逐时核验后再沿用',finding:bad.key===good.key?'本次人工调整的不同分项表现相反，整体平均值会掩盖需要复查的选择。':`${bad.row.start.slice(11,16)}的人工调整偏离实绩更多，${good.row.start.slice(11,16)}的调整更接近实绩；不同调整的结果应按时段保留，不能只用一次表现概括。`,action:'优先复核失准时段的原始依据，确认有效条件后再沿用表现较好的记录。',basis:`${bad.row.start.slice(0,10)} UTC · 方案第${bad.row.plan_version}版 · 原理由与固定实绩`,caseKey:bad.key});
 }else if(bad){result.push({key:'adoption',title:'人工修订需要保留原参考作为对照',finding:'本期有人工采用值比原模型参考偏离实绩更多，原修改理由尚不足以确认调整有效。',action:'复查失准时段，补齐调整依据后再决定该做法是否继续采用。',basis:caseTitle(bad),caseKey:bad.key});}
 else if(good){result.push({key:'adoption',title:'保留有效调整记录并明确适用条件',finding:'本期部分人工采用值更接近后来实际，已有记录可作为候选经验。',action:'确认触发条件及适用时段后留存，继续核对后续同类记录。',basis:caseTitle(good),caseKey:good.key});}
 if(p.body.risk_records?.some(r=>r.name.includes('分析待复核'))){result.push({key:'risk',title:'采用值变更后应同步更新研判',finding:'本报告仍有采用参考已修改、原分析待复核的记录。',action:'先更新与当前采用版本匹配的研判和依据，再办理确认。',basis:'本报告固定的风险触发与处置快照'});}
 if(manual.length){result.push({key:'evidence',title:'修改理由应关联可核验的信息',finding:'人工修改理由已保留，原始输入、事件与调整动作之间的原因证据仍需补全。',action:'后续调整同时保存触发信息与对应时段，便于复查正确或失准的条件。',basis:'原方案修改理由与当前报告的依据关联情况',caseKey:manual[0].key});}
 const forecast=forecastRows(p);
 for(const target of [{key:'power',name:'日内功率修正',left:'baseline_pv',right:'updated_pv',actual:'pv_actual'},{key:'price',name:'实时价格修正',left:'baseline_price',right:'updated_price',actual:'rt_price_actual'}] as const){
  const stats=statistics(paired(forecast,target.left,target.right,target.actual));
  if(!stats.count)continue;
  const improved=stats.after!<stats.before!,degraded=stats.after!>stats.before!;
  result.push({key:target.key,title:target.name+(improved?'使平均绝对偏差收敛':degraded?'未带来平均绝对偏差收敛':'与日前基线的平均偏差持平'),finding:`${stats.count}个共同小时中，${stats.improved}个改善、${stats.degraded}个退化、${stats.unchanged}个持平。`+(degraded?'应分时复核修正方向与幅度。':stats.degraded?'总体收敛仍包含局部退化，需保留分时反例。':'本期结果可作为后续同类时段的对照。'),action:stats.degraded?'复核退化时段的修正方向、幅度及当时输入，明确可沿用条件。':'保留基线与修订对照，补充其他日期的同类样本后再确认适用条件。',basis:target.key==='price'?'日前参考与日内修订均对照同一实时实际价格':'日前基线与日内修订对照同一实际出力'});
 }
 for(const target of [{key:'day_power',revision:'power',name:'日前出力',value:'baseline_pv',actual:'pv_actual'},{key:'day_price',revision:'price',name:'日前电价',value:'baseline_price',actual:'day_price_actual'}] as const){if(result.some(r=>r.key===target.revision))continue;const samples=paired(forecast,target.value,target.value,target.actual);if(!samples.length)continue;const bias=samples.reduce((sum,row)=>sum+row.before-row.actual,0)/samples.length;result.push({key:target.key,title:target.name+(bias>0?'在本期样本中呈平均高估':bias<0?'在本期样本中呈平均低估':'在本期样本中平均有符号偏差为零'),finding:`已有 ${samples.length} 个小时完成预测与实绩核对，日内修正缺项单独保留。`,action:'优先复查绝对偏差较大的小时，区分预测方向性偏差与局部异常。',basis:'日前保存预测与对应的日前电价或实际出力'});}
 if(result.length&&forecast.some(r=>!numeric(r.pv_actual)||!numeric(r.day_price_actual)||!numeric(r.rt_price_actual))){result.push({key:'prediction',title:'实绩缺项按目标剔除，保持评价口径一致',finding:'部分时段尚缺完整出力或价格实绩，已有有效配对继续用于对应分项复盘。',action:'核对观测到达和字段质量；补齐后生成新版本，保留本次结论。',basis:'本报告的逐时预测、观测与缺项记录'});}
 if(!result.length&&p.evidence?.status==='verified'){result.push({key:'prediction',title:'本期尚缺可检验的预测与实绩配对',finding:`已保存预测覆盖 ${p.body.prediction_hours||0} 个小时，合格实际覆盖 ${p.body.actual_hours||0} 个小时；缺项已独立保留。`,action:'核对预测保存记录、观测到达和字段质量后，再评价模型修正效果。',basis:'当前期间的保存预测与观测质量快照'});}
 return result;
}
function ExperienceSummary({report:p,notes,openEvidence}:{report:Report;notes:ExperienceNote[];openEvidence:(key?:string,basis?:ExperienceBasis)=>void}){
 const forecasts=forecastRows(p),adopted=fixedRows(p);
 return <div className="epr-summary-layout"><section className="epr-experience-summary" aria-label="本期经验总结"><header><h3>本期核心经验</h3><span>{p.lessons.length?'已留存 '+p.lessons.length+' 项':'待确认'}</span></header>
  {notes.length?<div className="epr-experience-list">{notes.slice(0,3).map(note=><article key={note.key}><span className="epr-experience-category">{experienceCategories[note.key]||'经验记录'}</span><div><h4>{note.title}</h4><p>{note.finding}</p></div><button type="button" className="energy-text-button" onClick={()=>openEvidence(note.caseKey,noteBasis(note))}>查看依据</button></article>)}</div>:<EvidenceUnavailable report={p}/>}
  <p className="epr-summary-scope">适用范围：{reportRange(p)} UTC · 本报告已配对时段。天气、限电等原因待对应证据核验。</p>
 </section><aside className="epr-summary-aside" aria-label="改进与复盘范围"><section><h3>改进跟进</h3><p className="epr-aside-caption">本期建议 · 待复核落实</p>{notes.length?<ul>{notes.slice(0,3).map(note=><li key={note.key}><b>{experienceCategories[note.key]||'经验记录'}</b><p>{note.action}</p></li>)}</ul>:<p>先核对当前报告的样本与缺项。</p>}</section><section><h3>本次复盘范围</h3><dl><div><dt>预测与实绩</dt><dd>{p.body.covered_hours}/{p.body.expected_hours} 小时已配对</dd></div><div><dt>量价方案</dt><dd>{adopted.length?'补充 '+adopted.length+' 个采用时段':'可选补充，不影响预测复盘'}</dd></div><div><dt>人工干预</dt><dd>{adopted.some(r=>Object.keys(r.manual||{}).length)?'按已保存调整记录核对':'尚无调整记录'}</dd></div><div><dt>结算资料</dt><dd>未绑定，单独提示</dd></div></dl>{!forecasts.length&&<p className="epr-evidence-note">当前缺少可核验的逐时预测。</p>}</section></aside></div>;
}
function ExperienceActions({report:p,notes,openEvidence}:{report:Report;notes:ExperienceNote[];openEvidence:(key?:string,basis?:ExperienceBasis)=>void}){
 return <section className="epr-experience-actions" aria-label="改进清单"><header><h3>改进清单</h3><p>围绕出力校正、价格研判与人工干预沉淀经验，确认后保留适用条件。</p></header>
  <EvidenceTable name="经验与改进清单" labels={['经验主题','复盘发现','改进建议','适用范围与依据']} rows={notes.map(note=>({key:note.key,cells:[note.title,note.finding,note.action,<>{reportRange(p)} UTC · 本期配对样本。{note.basis}<button type="button" className="energy-text-button" onClick={()=>openEvidence(note.caseKey,noteBasis(note))}>查看依据</button></>]}))}/>
  <p className="epr-evidence-note">适用范围：本期保存结果与已配对时段，具体条件由人工确认后留存。</p>
  {p.lessons.map(lesson=><article className="epr-confirmed-experience" key={lesson.section_key}><h4>已确认经验 · {p.body.sections.find(x=>x.key===lesson.section_key)?.name}</h4><p>{lesson.reason||'已保存人工确认记录'}</p><p>适用条件：{lesson.conditions}</p></article>)}
  {p.body.sections.filter(x=>x.key==='improvement'||x.key==='experience').flatMap(x=>x.agent_items||[]).map((item,index)=><article key={index}><h4>{item.title}</h4><p>{item.text}</p></article>)}
 </section>;
}
function DecisionReview({cases,chosen,choose,inspect}:{cases:DecisionCase[];chosen:string;choose:(key:string)=>void;inspect:(start:string,target:'pv'|'price',comparison:'manual'|'revision')=>void}){
 const index=Math.max(0,cases.findIndex(c=>c.key===chosen)),c=cases[index];
 if(!c)return <p className="epr-empty" role="status">当前报告没有可还原的调整事件；请保留原数值核对结果，补录方案依据后再形成决策复盘。</p>;
 const ctx=c.context,ready=ctx?.analysis?.mode==='llm_assisted'&&ctx.analysis.status==='succeeded'&&!ctx.analysis.manual_revision;
 return <section className="epr-decision-review" aria-label="关键决策逐件复盘"><div className="epr-case-topline"><header className="epr-case-heading" aria-live="polite"><h3>{caseTitle(c)}</h3><p>{c.row.start.slice(0,10)} UTC · 固定方案第{c.row.plan_version}版 · {ctx?.mode==='strict'?'严格截止范围记录':'历史研究记录'}</p></header><div className="epr-case-pagination"><span>第 {index+1} / {cases.length} 件</span><div><button type="button" disabled={index===0} onClick={()=>choose(cases[index-1].key)}>上一件</button><button type="button" disabled={index+1===cases.length} onClick={()=>choose(cases[index+1].key)}>下一件</button></div></div></div>
  <div className="epr-decision-story"><section><h4>调整依据</h4><dl><div><dt>保存的理由</dt><dd>{c.kind==='manual'?[...new Set(c.parts.map(p=>p.reason).filter(Boolean))].join('；')||'未保存具体理由':'未保存这一小时采纳修订的单独理由，不能用整版方案说明替代。'}</dd></div><div><dt>方案信息截止</dt><dd>{ctx?.cutoff_at?clock(ctx.cutoff_at):'未随原报告保存'}</dd></div><div><dt>原保存的研判</dt><dd>{ready?ctx.analysis?.summary:ctx?.analysis?.manual_revision?'采用值已变更，原文字尚待重新核对。':'未保存与当前选择匹配的专业研判，不能补写为当时已经给出的建议。'}</dd></div></dl></section>
   <section><h4>采用参考与实绩</h4>{c.parts.map(part=><div className="epr-decision-part" key={part.key}><b>{part.name}</b><p>{c.kind==='manual'?'原模型参考':'日前基线'} {measure(part.before)} → 所选参考 {measure(part.after)} {part.unit}</p><p>后续实际 {measure(part.actual)} {part.unit} · {part.change===null?'尚不能配对检验':part.change<0?'本时段偏离实绩更少':part.change>0?'本时段偏离实绩更多':'本时段偏离实绩相同'}</p><button type="button" className="energy-text-button" onClick={()=>inspect(c.row.start,part.key,c.kind==='manual'?'manual':'revision')}>查看这个时段的数值依据</button></div>)}</section>
   <section><h4>复盘结论</h4><p className="epr-case-verdict">{caseVerdict(c)}。</p><p>能检验的是本次参考值与实绩的差异。调整理由与原始输入尚未形成对应的原因证据，业务判断仍待人工核实。</p>{ctx?.archive_reason&&<p className="epr-evidence-note">原方案归档意见：{ctx.archive_reason}</p>}</section>
   <section><h4>改进动作</h4><p>{caseFollowup(c)}</p><p className="epr-evidence-note">请在“经验归档”中明确结论与适用条件；尚未关联申报或执行回执。</p></section></div>
 </section>;
}
export type PeriodReportData=Report;
export function PeriodReportToolbar({report:p,period,observed,pending=false,choosePeriod,history,generate,dateControl}:{report:Report|null;period:string;observed:string;pending?:boolean;choosePeriod?:(period:string)=>void;history?:()=>void;generate?:()=>void;dateControl?:ReactNode}){
 return <header className="epr-toolbar" aria-label="复盘报告工具栏">
  {dateControl?<div className="epr-toolbar-date">{dateControl}</div>:<h2>业务复盘</h2>}
  <div className="epr-period" role="group" aria-label="复盘周期">{Object.entries(names).map(([key,name])=><button type="button" key={key} aria-pressed={period===key} disabled={pending||!choosePeriod} onClick={()=>choosePeriod?.(key)}>{name}报</button>)}</div>
  {p&&!dateControl&&<span className="epr-toolbar-record">{reportRange(p)}<small>UTC · 第{p.revision}版 · {p.simulation_id?'本轮观察':p.mode==='strict'?'固定截止':'历史研究'}</small></span>}
  <span className="epr-toolbar-cutoff">观察截止 <time>{clock(observed)}</time></span>
  <div className="epr-toolbar-actions"><button type="button" disabled={pending||!history} onClick={history}><History size={15} aria-hidden="true"/>历史报告</button><button type="button" className="primary-button" disabled={pending||!generate} onClick={generate}><FilePlus2 size={15} aria-hidden="true"/>{pending?'生成中…':'生成复盘'}</button></div>
 </header>;
}
export function PeriodReportReader({report:p,children,relatedEvidence}:{report:Report;children?:ReactNode;relatedEvidence?:ReactNode}){
 const [chapter,setChapter]=useState(0),[chosen,setChosen]=useState(''),[evidenceView,setEvidenceView]=useState('results'),[inspection,setInspection]=useState<Inspection|null>(null);
 const id=useId(),tabs=useRef<(HTMLButtonElement|null)[]>([]),cases=decisionCases(p),notes=experienceNotes(p,cases);
 const chapters=[{name:'本期结论',description:'先看本期经验结论，再核对适用范围。'},{name:'改进清单',description:'保留经验结论，明确后续改进动作。'},{name:'风险与异常',description:'固定风险状态、原处理意见与待跟进记录。'},{name:'依据明细',description:'按需核对分目标结果、调整记录与原时段。'}];
 function turn(index:number,focus=false){setChapter(index);if(focus)tabs.current[index]?.focus();}
 function inspect(start:string,target:'pv'|'price',comparison:'manual'|'revision'){setInspection(old=>({start,target,comparison,serial:(old?.serial||0)+1}));setEvidenceView('hours');turn(3,true);}
 function openEvidence(key?:string,basis?:ExperienceBasis){if(basis==='risk'){turn(2,true);return;}if(basis){const power=basis==='power'||basis==='day_power',single=basis.startsWith('day_'),left=power?'baseline_pv':'baseline_price',items=paired(forecastRows(p),left,single?left:power?'updated_pv':'updated_price',power?'pv_actual':single?'day_price_actual':'rt_price_actual').sort((a,b)=>b.change-a.change||Math.abs(b.after-b.actual)-Math.abs(a.after-a.actual));if(items[0]){setInspection(old=>({start:items[0].row.start,target:power?'pv':'price',comparison:single?'day':'revision',serial:(old?.serial||0)+1}));setEvidenceView('hours');turn(3,true);return;}}if(key){setChosen(key);setEvidenceView('records');}else setEvidenceView('results');turn(3,true);}
 const section=(key:string)=>p.body.sections.find(s=>s.key===key);
 return <div className="epr-reader"><div className="epr-chapter-tabs" role="tablist" aria-label="复盘报告章节">{chapters.map((item,index)=><button type="button" role="tab" key={item.name} id={id+'-tab-'+index} aria-controls={id+'-panel-'+index} aria-selected={chapter===index} tabIndex={chapter===index?0:-1} ref={node=>{tabs.current[index]=node;}} onClick={()=>turn(index)} onKeyDown={e=>{const next=e.key==='ArrowRight'?(index+1)%chapters.length:e.key==='ArrowLeft'?(index+chapters.length-1)%chapters.length:e.key==='Home'?0:e.key==='End'?chapters.length-1:null;if(next!==null){e.preventDefault();turn(next,true);}}}><span>{index+1}</span>{item.name}</button>)}</div>
  {chapters.map((item,index)=><div key={item.name} id={id+'-panel-'+index} className="epr-chapter-panel" role="tabpanel" aria-labelledby={id+'-tab-'+index} hidden={chapter!==index}>
   <header className="business-report-chapter-heading"><h3>{item.name}</h3><p>{item.description}</p></header>{index===0&&<ExperienceSummary report={p} notes={notes} openEvidence={openEvidence}/>}
   {index===1&&<ExperienceActions report={p} notes={notes} openEvidence={openEvidence}/>}
   {index===2&&<><div className="epr-risk-reader">{section('risk')&&<ReportSection section={section('risk')!} report={p}/>}</div><div className="epr-execution-gap">{p.body.business_records?.length&&section('settlement')?<ReportSection section={section('settlement')!} report={p}/>:<><h4>执行与结算资料</h4><p>真实申报、成交、执行回执与结算资料待补充；本期预测与实绩核对独立保留。</p></>}</div></>}
   {index===3&&<><ChoiceButtons label="数值依据内容" value={evidenceView} choose={setEvidenceView} options={[{key:'results',name:'效果汇总'},{key:'records',name:'调整记录'},{key:'hours',name:'同点核对'},...(relatedEvidence?[{key:'original',name:'原记录'}]:[])]}/><div className="epr-evidence-view" hidden={evidenceView!=='results'}><p className="epr-evidence-note">{reportConclusion(p)}</p>{section('prediction')&&<ReportSection section={section('prediction')!} report={p}/>}</div><div className="epr-evidence-view" hidden={evidenceView!=='records'}><DecisionReview cases={cases} chosen={chosen} choose={setChosen} inspect={inspect}/></div><div className="epr-evidence-view" hidden={evidenceView!=='hours'}><PeriodDiagnostics report={p} inspection={inspection}/></div>{relatedEvidence&&<div className="epr-evidence-view" hidden={evidenceView!=='original'}><p className="epr-evidence-note">所选原记录独立查看，保留其原版本与观察范围。</p>{relatedEvidence}</div>}</>}
  </div>)}
  <div className="epr-reader-footer">{children}<nav className="epr-chapter-pagination" aria-label="报告章节翻页"><button type="button" disabled={chapter===0} onClick={()=>turn(chapter-1,true)}>上一页</button><span aria-live="polite">第 {chapter+1} / {chapters.length} 页</span><button type="button" disabled={chapter+1===chapters.length} onClick={()=>turn(chapter+1,true)}>下一页</button></nav></div>
 </div>;
}
function ReportApproval({report:p,opinion,setOpinion,confirmed,setConfirmed,pending,archive,openLesson}:{report:Report;opinion:string;setOpinion:(v:string)=>void;confirmed:boolean;setConfirmed:(v:boolean)=>void;pending:boolean;archive:()=>void;openLesson:()=>void}){
 return <div className="epr-approval-dialog">{p.archive?<div className="epr-confirmed"><div><b>{p.archive.operator_name}</b><p>{p.archive.opinion}</p><span>确认于 {clock(p.archive.confirmed_at)}</span></div><div><span>已留存 {p.lessons.length} 项结论</span>{p.body.sections.some(s=>!p.lessons.some(l=>l.section_key===s.key))&&<button type="button" disabled={!p.can_confirm||pending} onClick={openLesson}>留存报告结论</button>}</div></div>:<div className="epr-approval"><label className="epr-opinion">复核意见<input aria-label="报告复核意见" value={opinion} onChange={e=>setOpinion(e.target.value)} disabled={pending||!p.can_confirm} placeholder="填写核对结果、经验适用范围与待改进项"/></label><div className="epr-confirm-action"><label className="epr-check"><input type="checkbox" checked={confirmed} onChange={e=>setConfirmed(e.target.checked)} disabled={pending||!p.can_confirm}/>已核对报告及依据</label><button type="button" className="primary-button" disabled={pending||!p.can_confirm||!confirmed||opinion.trim().length<3||p.body.analysis.status==='provider_failed'} onClick={archive}>确认并归档</button></div></div>}</div>;
}
export default function EnergyPeriodReport({ctx,relatedEvidence,dateControl}:{ctx:EContext;openPlan?:()=>void;relatedEvidence?:ReactNode;dateControl?:ReactNode}){
 return <ReportScope key={ctx.source_id+':'+ctx.day+':'+(ctx.simulation?.id||'history')} ctx={ctx} relatedEvidence={relatedEvidence} dateControl={dateControl}/>;
}
function ReportScope({ctx,relatedEvidence,dateControl}:{ctx:EContext;relatedEvidence?:ReactNode;dateControl?:ReactNode}){
 const [period,setPeriod]=useState('day'),[rid,setRid]=useState(''),[job,setJob]=useState(''),[busy,setBusy]=useState(false),[problem,setProblem]=useState(''),[revision,setRevision]=useState(0),[dialog,setDialog]=useState(''),[historyPage,setHistoryPage]=useState(0),[opinion,setOpinion]=useState(''),[confirmed,setConfirmed]=useState(false);
 const [lessonKey,setLessonKey]=useState('prediction'),[lessonKind,setLessonKind]=useState(''),[conditions,setConditions]=useState(''),[lessonReason,setLessonReason]=useState(''),[lessonPurpose,setLessonPurpose]=useState('');
 const [showOriginal,setShowOriginal]=useState(false),[notice,setNotice]=useState('');
 const live=useRef(true),epoch=useRef(0),command=useRef<{fingerprint:string;key:string}|null>(null);
 const mutations=useRef<Record<string,{fingerprint:string;key:string}>>({});
 function mutationKey(kind:string,payload:unknown){const fingerprint=JSON.stringify(payload);if(mutations.current[kind]?.fingerprint!==fingerprint)mutations.current[kind]={fingerprint,key:operationKey()};return mutations.current[kind].key;}
 useEffect(()=>{live.current=true;return()=>{live.current=false;epoch.current++;};},[]);
 const scopeKey='period-report:'+ctx.source_id+':'+ctx.day+':'+(ctx.simulation?.id||'history');
 useEffect(()=>{const prior=sessionStorage.getItem(scopeKey);if(prior)setJob(prior);const saved=sessionStorage.getItem(scopeKey+':selected');if(saved)setRid(saved);},[scopeKey]);
 const task=useResource<{state:string;stage:number;stages:string[];message?:string;report_id?:string}>(job?'/api/v1/energy/period-reports/jobs/'+encodeURIComponent(job):null,0,1500);
 const report=useResource<Report>(rid?'/api/v1/energy/period-reports/'+encodeURIComponent(rid):null,revision);
 const history=useResource<{items:{id:string;period:string;period_start:string;observed_until:string;revision:number;confirmed_at:string|null}[];total:number;page_size:number}>(dialog==='history'?'/api/v1/energy/period-reports?'+new URLSearchParams({source_id:ctx.source_id,page:String(historyPage)}):null,revision);
 useEffect(()=>{if(task.data?.state==='succeeded'&&task.data.report_id){setRid(task.data.report_id);sessionStorage.setItem(scopeKey+':selected',task.data.report_id);sessionStorage.removeItem(scopeKey);setJob('');setOpinion('');setConfirmed(false);}else if(task.data?.state==='failed'){setProblem(task.data.message||'报告生成未完成');sessionStorage.removeItem(scopeKey);setJob('');}},[task.data]);
 const current=ctx.simulation?.current_business_time||ctx.simulation?.business_time||endOfPeriod(ctx.day,period);
 const observed=new Date(Math.min(Date.parse(current),Date.parse(endOfPeriod(ctx.day,period)))).toISOString();
 const pending=busy||!!job,p=report.data;
 const sameObservation=!!p&&period===p.period&&Date.parse(observed)===Date.parse(p.observed_until);
 useEffect(()=>{if(p)setPeriod(p.period);},[p?.id]);
 async function generate(){if(pending)return;const token=++epoch.current;setBusy(true);setProblem('');const payload={source_id:ctx.source_id,period,date:ctx.day,observed_until:observed,mode:ctx.mode,...(ctx.simulation?{simulation_id:ctx.simulation.id}:{})};const fingerprint=JSON.stringify(payload);if(command.current?.fingerprint!==fingerprint)command.current={fingerprint,key:operationKey()};try{const r=await request<{job_id:string}>('/api/v1/energy/period-reports',{key:command.current.key,payload});if(!live.current||epoch.current!==token)return;setJob(r.job_id);sessionStorage.setItem(scopeKey,r.job_id);command.current=null;}catch(e){if(live.current&&epoch.current===token)setProblem((e as Error).message);}finally{if(live.current&&epoch.current===token)setBusy(false);}}
 async function archive(){if(!p||pending||!confirmed||opinion.trim().length<3)return;const token=++epoch.current;setBusy(true);setProblem('');const payload={confirmed:true,opinion:opinion.trim(),content_hash:p.content_hash};try{await request('/api/v1/energy/period-reports/'+encodeURIComponent(p.id)+'/archive',{key:mutationKey('archive:'+p.id,payload),payload});if(live.current&&epoch.current===token){setRevision(n=>n+1);setConfirmed(false);setDialog('');}}catch(e){if(live.current&&epoch.current===token)setProblem((e as Error).message);}finally{if(live.current&&epoch.current===token)setBusy(false);}}
 async function lesson(){if(!p?.archive||pending||!lessonPurpose||!lessonKind)return;const token=++epoch.current;setBusy(true);setProblem('');const payload={section_key:lessonKey,conclusion:lessonKind,conditions,reason:lessonReason,purpose:lessonPurpose,confirmed:true};try{await request('/api/v1/energy/period-reports/'+encodeURIComponent(p.id)+'/lessons',{key:mutationKey('lesson:'+p.id,payload),payload});if(live.current&&epoch.current===token){setRevision(n=>n+1);setDialog('');setLessonPurpose('');}}catch(e){if(live.current&&epoch.current===token)setProblem((e as Error).message);}finally{if(live.current&&epoch.current===token)setBusy(false);}}
 function openLesson(){if(!p)return;setLessonKey(p.body.sections.find(s=>!p.lessons.some(l=>l.section_key===s.key))?.key||'prediction');setLessonKind('');setLessonPurpose('');setConditions('');setLessonReason('');setDialog('lesson');}
 function open(id:string){epoch.current++;setRid(id);sessionStorage.setItem(scopeKey+':selected',id);setDialog('');setOpinion('');setConfirmed(false);setProblem('');}
 const stage=task.data?.stage??0;
 return <section className="energy-period-report" aria-label="日周月业务复盘报告">
  <PeriodReportToolbar report={p} period={period} observed={observed} pending={pending} dateControl={dateControl} choosePeriod={value=>{setPeriod(value);command.current=null;}} history={()=>setDialog('history')} generate={()=>void generate()}/>
  {job&&<ol className="epr-progress" aria-label="报告实际生成进度">{['汇总记录','计算效果','核对处置','形成报告'].map((s,i)=><li key={s} data-state={stage>i?'done':stage===i?'current':'pending'} aria-current={stage===i?'step':undefined}>{stage>i&&<Check size={14} aria-hidden="true"/>}{s}</li>)}</ol>}
  {notice&&<p role="status" className="energy-success">{notice}</p>}{(problem||task.error||report.error)&&<p role="alert" className="energy-error">{problem||task.error||report.error}</p>}
  {p?<>
   {!sameObservation&&<p className="epr-scope-difference">所选报告的实绩观察截止为 {clock(p.observed_until)}；生成新报告将使用工具栏中的截止。</p>}
   {p.body.analysis.status==='provider_failed'&&<p role="alert" className="energy-error">文字分析未完成，固定记录与数值依据已保留；请核对后重新生成。</p>}
<section className="business-report-summary" aria-label="本期复盘摘要"><div><span>{names[p.period]}报 · 第{p.revision}版</span><h2>{reportConclusion(p)}</h2><p>{reportRange(p)} UTC · {p.archive?'已归档报告':'保存报告 · 待人工复核'}</p></div><dl><div><dt>已配对时段</dt><dd>{p.body.covered_hours}<small> / {p.body.expected_hours} 小时</small></dd></div><div><dt>实绩观察截止</dt><dd>{clock(p.observed_until)}</dd></div></dl></section><PeriodReportReader key={p.id} report={p} relatedEvidence={relatedEvidence}>
    <footer className="epr-review-footer"><div><strong>{p.archive?'报告已归档':'待人工复核'}</strong><span>{reportRange(p)} · 第{p.revision}版 · 已配对 {p.body.covered_hours}/{p.body.expected_hours} 小时</span><small>生成 {clock(p.created_at)}</small></div>{p.can_confirm&&p.source_id===ctx.source_id&&<button type="button" disabled={pending} onClick={()=>{setNotice('');setDialog('improvement');}}>登记改进</button>}<button type="button" className={p.archive?'':'primary-button'} onClick={()=>setDialog('approval')}>{p.archive?'归档与经验':'确认归档'}</button></footer>
   </PeriodReportReader>
  </>:<div className="business-report-preparation" role="status"><header><BookOpen size={24} aria-hidden="true"/><div><h3>{job?'正在生成本期复盘':report.loading?'正在读取所选报告':'暂无复盘报告'}</h3><p>{job?'正在核对保存预测与可见实绩，完成后自动显示。':report.loading?'正在恢复报告内容与固定范围。':'选择周期后，可生成本期报告，或从历史报告中打开保存版本。'}</p></div></header></div>}
 {!p&&relatedEvidence&&<section className="epr-original-record"><button type="button" aria-pressed={showOriginal} onClick={()=>setShowOriginal(v=>!v)}>{showOriginal?'返回报告准备':'查看所选原记录'}</button>{showOriginal&&<div>{relatedEvidence}</div>}</section>}
 {dialog&&<EnergyDialog title={dialog==='approval'?(p?.archive?'报告归档记录':'复核并归档报告'):dialog==='history'?'历史复盘报告':dialog==='improvement'?'登记改进事项':dialog==='lesson'?'留存报告结论':p?.body.sections.find(s=>s.key===dialog)?.name||'本报告计算依据'} close={()=>{if(!busy)setDialog('');}}>
 {dialog==='improvement'&&p?<EnergyReviewImprovement sourceId={p.source_id} reportName={names[p.period]+'报 · '+reportRange(p)+' · 第'+p.revision+'版 · 观察至 '+clock(p.observed_until)} close={()=>setDialog('')} saved={()=>{setDialog('');setNotice('改进事项已登记到现有提案台账，待人工处理。');}}/>:dialog==='approval'&&p?<ReportApproval report={p} opinion={opinion} setOpinion={setOpinion} confirmed={confirmed} setConfirmed={setConfirmed} pending={pending} archive={()=>void archive()} openLesson={openLesson}/>:dialog==='lesson'&&p?<div className="epr-lesson"><fieldset><legend>报告模块</legend><ChoiceButtons label="留存结论所属模块" value={lessonKey} choose={setLessonKey} options={p.body.sections.map(s=>({key:s.key,name:s.name,disabled:p.lessons.some(x=>x.section_key===s.key)}))}/></fieldset><fieldset><legend>结论</legend><ChoiceButtons label="经验结论" value={lessonKind} choose={setLessonKind} options={[{key:"uncertain",name:"仍需观察"},{key:"supported",name:"本范围有样本支持"},{key:"counterexample",name:"发现反例"}]}/></fieldset><label>适用条件<input aria-label="报告结论适用条件" value={conditions} onChange={e=>setConditions(e.target.value)}/></label><label>确认理由<input aria-label="报告结论确认理由" value={lessonReason} onChange={e=>setLessonReason(e.target.value)}/></label><label>适用业务<select aria-label="报告经验适用业务" value={lessonPurpose} onChange={e=>setLessonPurpose(e.target.value)}><option value="">请选择</option><option value="day_ahead">日前量价</option><option value="intraday">日内调整</option><option value="both">日前与日内</option></select></label><button className="primary-button" disabled={pending||!lessonPurpose||!lessonKind||conditions.trim().length<3||lessonReason.trim().length<3||p.lessons.some(x=>x.section_key===lessonKey)} onClick={()=>void lesson()}>确认经验并供后续核对</button></div>:<>
 {dialog==='history'?<>{history.error&&<p role="alert">{history.error}</p>}{history.data?.items.map(r=><button className="epr-history-item" key={r.id} onClick={()=>open(r.id)}><b>{r.period_start.slice(0,10)} · {names[r.period]}复盘 · 第{r.revision}版</b><span>观察至{clock(r.observed_until)} · {r.confirmed_at?'已归档':'待复核'}</span></button>)}{history.loading&&<p role="status">正在读取历史报告…</p>}{history.data?.total===0&&!history.error&&<p>当前来源尚无报告。</p>}<div className="epr-pages"><button disabled={historyPage===0} onClick={()=>setHistoryPage(n=>n-1)}>上一页</button><span>{historyPage+1} / {Math.max(1,Math.ceil((history.data?.total||0)/5))}</span><button disabled={(historyPage+1)*5>=(history.data?.total||0)} onClick={()=>setHistoryPage(n=>n+1)}>下一页</button></div></>:p?<div className="energy-period-report epr-evidence-dialog"><p className="epr-evidence-note">固定期间 {reportRange(p)} UTC，实绩观察截至 {clock(p.observed_until)}。</p>{dialog==='metrics'?<><h3>原报告保存的汇总指标</h3><EvidenceTable name="原报告汇总指标" labels={['评价对象','共同小时','原值平均绝对误差','修订平均绝对误差']} rows={Object.entries(p.body.metrics).map(([k,v])=>({key:k,cells:[{power_revision:'功率修正',power_adoption:'模型与采用功率',price_revision:'实时价格修正',price_adoption:'模型与采用价格',day_price:'日前价格',spread:'直接价差'}[k]||'评价分项',v.count,<>{measure(v.before_mae)}<small>{v.unit}</small></>,<>{measure(v.after_mae)}<small>{v.unit}</small></>]}))}/><p className="epr-evidence-note">此表保留生成时的汇总。人工干预效果以本报告实际修改时段的逐条对照为准；误差变化不直接表示收益变化。</p></>:p.body.sections.filter(s=>s.key===dialog).map(s=><ReportSection key={s.key} report={p} section={s}/>)}</div>:null}
 </>}
 </EnergyDialog>}
 </section>;
}
