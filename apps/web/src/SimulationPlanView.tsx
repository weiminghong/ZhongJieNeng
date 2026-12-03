import PriceConsistency from './PriceConsistency';
import RevisionEvaluation from './RevisionEvaluation';
import {replayStorageKey} from './replayContext';
import SimulationVersionComparison from './SimulationVersionComparison';
import SimulationDifference from './SimulationDifference';
import SimulationEvidenceWorkspace from './SimulationEvidenceWorkspace';
import SimulationReviewCharts from './SimulationReviewCharts';
import './styles/simulation-plan-layout.css';
import SimulationEvidence from './SimulationEvidence';
import {useEffect,useState,type ReactNode} from 'react';
import {ArrowUpRight} from 'lucide-react';
import Chart,{baseOption,color} from './Chart';
import {fmt,stamp} from './api';
import BusinessTable from './BusinessTable';
import BusinessSelect from './BusinessSelect';
import type {EvidenceItem} from './evidenceTypes';
import type {Theme} from './types';
import {simTaskName,simTime,type SimAdvice,type SimDetail,type SimReviewPoint} from './simulationTypes';

type Row={point_id:string;slot:number;target_start:string;prediction:number;reference_value:number|null;unit:string;reference_reason?:string|null};
export function analysisPresentation(agent:SimDetail['agent']){
 if(agent?.status==='provider_failed')return {title:'分析未完成',description:'大模型分析未完成；以下保留数据工具事实供核对。',verified:false};
 if(agent?.mode==='deterministic_tools_only')return {title:'工具整理（未启用大模型）',description:'预测、数值与事实由数据工具整理，可逐项核对。',verified:false};
 if(agent?.mode==='llm_assisted'&&agent.protocol==='evidence_selection_v1')return {title:'大模型辅助分析',description:'大模型选择分析重点；数值与事实由数据工具核对。',verified:true};
 if(agent?.mode==='llm_assisted')return {title:'旧文字草案 · 待核对',description:'旧记录未保存逐条选用的依据关系，仅作可查上下文。',verified:false};
 return {title:'保存整理记录',description:'生成方式尚未完整登记，请结合保存依据核对。',verified:false};
}
export function adviceSupportText(advice:SimAdvice|undefined,agent:SimDetail['agent']){
 if(advice?.reference_reason)return '人工参考修改 · 按保存理由核对';
 if(advice?.support_kind==='selected_support'&&analysisPresentation(agent).verified)return '大模型选中重点 · 已关联核验依据';
 if(advice?.support_kind==='tool_evidence')return '数据工具整理 · 可核对依据';
 return '保存建议上下文 · 待核对';
}
export function SimulationAnalysis({detail:d}:{detail:SimDetail}){
 const presentation=analysisPresentation(d.agent),claims=presentation.verified?d.agent?.selected_claims||[]:[];
 const [selected,setSelected]=useState('');
 const picked=claims.find(c=>c.key===selected)||claims[0];
 const evidence=(d.business_evidence||[]).filter(e=>picked?.evidence_ids.includes(e.id));
 const toolFacts=(d.business_evidence||[]).filter(e=>e.kind==='statistic'||e.kind==='rule_check');
 const evidenceKind=(kind:string|undefined)=>kind==='clause'?'clause':kind==='rule_check'?'rule':kind==='experience'?'experience':'numbers';
 return <div className="simulation-analysis-copy"><h3>{presentation.title}</h3><p role={d.agent?.status==='provider_failed'?'status':undefined}>{presentation.description}</p>
  {claims.length?<><ol aria-label="已选分析重点">{claims.map(claim=><li key={claim.key}><button className="simulation-text-button" aria-pressed={picked?.key===claim.key} onClick={()=>setSelected(claim.key)}>{claim.text}</button></li>)}</ol><section aria-label="本条概要对应依据"><h4>对应保存依据</h4>{evidence.length?<SimulationEvidence key={picked?.key} initialKind={evidenceKind(evidence[0].kind)} planId={d.version.id} items={evidence}/>:<p>这条概要的保存依据暂不能读取，请核对原记录。</p>}</section></>:<><p>{d.version.summary}</p>{toolFacts.length>0&&<section aria-label="保留的数据工具事实"><h4>保存工具事实</h4><SimulationEvidence initialKind={evidenceKind(toolFacts[0].kind)} planId={d.version.id} items={toolFacts}/></section>}</>}
  {presentation.verified&&d.agent?.selected_advice_count!==undefined&&<p>已选分时重点 {d.agent.selected_advice_count} 处</p>}
  {d.version.limitations&&<p>{d.version.limitations}</p>}
 </div>;
}
function IntervalRows({rows,slot,select,review,disabled,modify}:{rows:Row[];slot:number|null;select:(n:number)=>void;review?:boolean;disabled?:boolean;modify?:(row:Row)=>void}){
 const [page,setPage]=useState(0);
 const found=rows.findIndex(r=>r.slot===slot),pages=Math.max(1,Math.ceil(rows.length/6));
 useEffect(()=>{if(found>=0)setPage(Math.floor(found/6));},[found]);
 const current=Math.min(page,pages-1);
 return <><div className="table-wrap"><table><thead><tr><th>时段</th><th>模型参考 / {rows[0]?.unit.replace('CNY','元')}</th><th>采用参考</th><th>{review?'实际值':'调整差值'}</th>{review?<th>采用偏差</th>:<th>修改依据</th>}<th>操作</th></tr></thead><tbody>{rows.slice(current*6,(current+1)*6).map(r=><tr key={r.point_id} aria-selected={r.slot===slot}><td><button className="simulation-text-button" onClick={()=>select(r.slot)}>{simTime(r)}</button></td><td>{fmt(r.prediction,2)}</td><td>{fmt(r.reference_value,2)}</td><td>{fmt(review?(r as SimReviewPoint).actual:r.reference_value===null?null:r.reference_value-r.prediction,2)}</td>{review?<td>{fmt((r as SimReviewPoint).reference_error,2)}</td>:<td>{r.reference_reason||'尚未调整'}</td>}<td>{modify?<button disabled={disabled} onClick={()=>modify(r)}>修改</button>:<button className="simulation-text-button" onClick={()=>select(r.slot)}>定位</button>}</td></tr>)}</tbody></table></div>{pages>1&&<nav className="business-table-pages" aria-label="方案时段独立分页"><button disabled={!current} onClick={()=>setPage(n=>n-1)}>上一页</button><span>{current+1}/{pages}页 · {rows.length}个时段</span><button disabled={current+1>=pages} onClick={()=>setPage(n=>n+1)}>下一页</button></nav>}</>;
}
export default function SimulationPlanView({detail,stage,task,slot,theme,candidateId,chooseCandidate,selectTask,selectSlot,disabled,archived,open,modify,curve,nextAnalysis,chooseVersion}:{detail:SimDetail;stage:string;task:string;slot:number|null;theme:Theme;candidateId:string;chooseCandidate:(id:string)=>void;selectTask:(id:string)=>void;selectSlot:(n:number)=>void;disabled:boolean;archived:boolean;open:(action:string,title:string,extra?:Record<string,unknown>,advice?:SimAdvice)=>void;modify:(task:string,slot:number)=>void;curve:(a:SimAdvice)=>void;original:(item:EvidenceItem)=>void;nextAnalysis?:()=>void;chooseVersion:(id:string)=>void}){
 const mode=stage==='review'?'review':'plan';
 const defaults=()=>({historyPart:'versions',panel:'chart',section:'comparison',changesOnly:false,reviewFilter:'all'});
 const viewKey=replayStorageKey('plan-view:'+detail.version.plan_id);
 const restoreViews=()=>{
  const result={plan:defaults(),review:defaults()};
  try{const saved=typeof sessionStorage==='undefined'?null:JSON.parse(sessionStorage.getItem(viewKey)||'null');for(const kind of ['plan','review'] as const){const row=saved?.[kind];if(!row)continue;result[kind]={historyPart:['versions','actions','pairing'].includes(row.historyPart)?row.historyPart:'versions',panel:['chart','rows','changes',...(kind==='review'?['notes']:[])].includes(row.panel)?row.panel:'chart',section:['comparison','history','evidence','prices',...(kind==='plan'?['analysis']:[])].includes(row.section)?row.section:'comparison',changesOnly:row.changesOnly===true,reviewFilter:['all','modified','largest'].includes(row.reviewFilter)?row.reviewFilter:'all'};}}catch{}return result;
 };
 const [savedViews,setViews]=useState(()=>({key:viewKey,value:restoreViews()}));
 const views=savedViews.key===viewKey?savedViews.value:restoreViews();
 useEffect(()=>{if(savedViews.key===viewKey)sessionStorage.setItem(viewKey,JSON.stringify(savedViews.value));},[savedViews,viewKey]);
 const {panel,section,changesOnly,reviewFilter}=views[mode];
 const setField=(field:string,value:string|boolean)=>setViews(saved=>{const v=saved.key===viewKey?saved.value:restoreViews();return {key:viewKey,value:{...v,[mode]:{...v[mode],[field]:value}}};});
 const setPanel=(v:string)=>setField('panel',v),setSection=(v:string)=>setField('section',v),setChangesOnly=(v:boolean)=>setField('changesOnly',v),setReviewFilter=(v:string)=>setField('reviewFilter',v);
 const d=detail,candidate=d.candidates.find(c=>c.id===candidateId)||d.candidates[0],review=d.reviews[0],isReview=stage==='review';
 const ids=isReview?Object.keys(review?.result.tasks||{}):[...new Set(candidate?.advice.map(a=>a.task_id))];
 const active=ids.includes(task)?task:ids[0];
 const changes=candidate?.advice.filter(a=>a.reference_value!==null&&a.reference_value!==a.prediction)||[];
 const reviewPoints=review?.points.filter(p=>p.task_id===active)||[];
 const filtered=reviewFilter==='modified'?reviewPoints.filter(p=>p.modified):reviewFilter==='largest'?[...reviewPoints].filter(p=>p.reference_error!==null).sort((a,b)=>Math.abs(b.reference_error!)-Math.abs(a.reference_error!)).slice(0,3):reviewPoints;
 const reviewRows=[...filtered].sort((a,b)=>(b.reference_error===null?-1:Math.abs(b.reference_error))-(a.reference_error===null?-1:Math.abs(a.reference_error)));
 const rows=(isReview?reviewRows:candidate?.advice)?.filter(a=>a.task_id===active&&(!changesOnly||isReview||a.reference_value!==null&&a.reference_value!==a.prediction)).map(a=>({...a,reference_value:a.reference_value??a.prediction}))||[];
 const picked=rows.find(a=>a.slot===slot)||rows[0];
 const advice=candidate?.advice.find(a=>a.task_id===active&&a.slot===picked?.slot);
 const stats=review?.result.tasks[active];
 const change=stats?.model_mae!=null&&stats.chosen_mae!=null?stats.chosen_mae-stats.model_mae:null;
 const intradayReference=active?.includes('intraday');
 const unit=(rows[0]?.unit||stats?.unit||'').replace('CNY','元');
 const canConfirm=!!review&&Object.values(review.result.tasks).some(t=>t.n>0);
 const actions:ReactNode=isReview&&review?.cases.length&&nextAnalysis?<button className="primary-button" onClick={nextAnalysis}>进入下一业务日分析</button>:isReview?(review?<button className="primary-button" disabled={disabled||!canConfirm||!!review.cases.length} onClick={()=>open('confirm_review','确认复盘意见',{review_id:review.id})}>{review.cases.length?'意见已确认':'保存复盘意见'}</button>:<button className="primary-button" disabled={disabled} onClick={()=>archived?open('review','配对归档实际',{archive_id:d.archives[0].id}):open('archive','确认方案并归档',{version_id:d.version.id,candidate_id:candidate?.id})}>{archived?'配对实际':'确认归档'}</button>):<button className="primary-button" disabled={disabled||archived} onClick={()=>open('archive','确认方案并归档',{version_id:d.version.id,candidate_id:candidate?.id})}>{archived?'已归档':'确认归档'}</button>;
 const step=review?4:archived?3:d.version.version>1?2:1;
 const interval=picked?simTime(picked)+'—'+(()=>{const minutes=Number(picked.target_start.slice(11,13))*60+Number(picked.target_start.slice(14,16))+(active==='rt_price_day_ahead_reference'||active?.includes('pv_')?15:60);return String(Math.floor(minutes/60)).padStart(2,'0')+':'+String(minutes%60).padStart(2,'0');})():'';
 const taskSelector=<label className="surface-document-task">{isReview?'复盘任务':'方案任务'}<BusinessSelect aria-label={isReview?'复盘任务':'方案任务'} value={active||''} onChange={e=>{const id=e.target.value;selectTask(id);const first=(isReview?review?.points:candidate?.advice)?.find(a=>a.task_id===id);if(first)selectSlot(first.slot);}}>{ids.map(id=><option key={id} value={id}>{simTaskName(id)}</option>)}</BusinessSelect></label>;
 function pointDetails(){return <aside className="simulation-document-detail" aria-label="方案所选时段"><span>所选区间</span><h3>{interval}</h3><span className="simulation-reference-state">{picked?.reference_value===picked?.prediction?(intradayReference?'沿用保存曲线':'沿用模型参考'):'已有人工调整'}</span><div className="simulation-adopted-value"><strong>{fmt(picked?.reference_value,2)}</strong> <small>{unit}</small></div><dl><div><dt>{intradayReference?'保存采用曲线':'原模型预测'}</dt><dd>{fmt(picked?.prediction,2)}</dd></div><div><dt>人工差量</dt><dd>{fmt(picked?picked.reference_value-picked.prediction:null,2)}</dd></div>{isReview&&<><div><dt>配对实际</dt><dd>{fmt((picked as SimReviewPoint)?.actual,2)}</dd></div><div><dt>采用参考减实际</dt><dd>{fmt((picked as SimReviewPoint)?.reference_error,2)}</dd></div></>}</dl>{isReview&&<div className="surface-review-opinion"><span>复盘结论</span><strong>{review?.cases[0]?({uncertain:'尚不确定',supported:'本次对照支持',counterexample:'本次对照不支持'}[review.cases[0].case_kind]||'已确认'):'待确认'}</strong></div>}{advice&&<><small>{adviceSupportText(advice,d.agent)}</small></>}{!isReview&&<button className="primary-button" disabled={disabled||archived||!picked} onClick={()=>picked&&modify(active,picked.slot)}>修改本时段</button>}<button className="simulation-text-button" disabled={!advice} onClick={()=>setSection('evidence')}>核对本时段依据<ArrowUpRight size={14}/></button><button className="simulation-text-button" disabled={!advice} onClick={()=>advice&&curve(advice)}>{isReview?'核对归档输入':'预测输入'}<ArrowUpRight size={14}/></button></aside>;}
 return <section className={'simulation-plan-document four-page-document'+(isReview?' four-page-review':'')} aria-label={isReview?'归档复盘工作区':'量价方案工作区'}>
  <header className="simulation-document-heading"><div><h2>{isReview?'实际对照':'方案对照'}</h2><span>第{d.version.version}版 · 信息截止 {d.version.logical_cutoff.slice(0,16).replace('T',' ')} · {archived?'已归档':'待确认'} · {d.scope?.knowledge_mode==='as_known'?'仅当时已知经验':d.scope?.knowledge_mode==='retrospective_learning'?'回顾研究经验':'旧记录知识时点待核'}</span></div>{actions}</header>
  {slot!==null&&rows.length>0&&!rows.some(row=>row.slot===slot)&&<p className="simulation-scope-notice" role="status">当前保存范围或筛选未包含所选时段；当前显示 {picked?simTime(picked):'可用时段'}。{picked&&<button onClick={()=>selectSlot(picked.slot)}>定位可用时段</button>}</p>}
  {isReview&&review?.observed_until&&<p className="simulation-scope-notice">本次实绩截至 {review.observed_until.slice(0,16).replace('T',' ')} · 原预测与人工参考保持归档版本。<button disabled={disabled} onClick={()=>open('review','追加当前实绩复盘',{archive_id:d.archives[0].id})}>追加当前实绩复盘</button></p>}
  <div className="surface-document-navigation"><div><button aria-pressed={section==='comparison'&&panel==='chart'} onClick={()=>{setSection('comparison');setPanel('chart');}}>{isReview?'实际对照':'方案核对'}</button></div>{taskSelector}<label>详细内容<BusinessSelect aria-label="方案详细内容" value={section==='comparison'?panel:section} onChange={e=>{const id=e.target.value;if(['evidence','analysis','history','prices'].includes(id))setSection(id);else{setSection('comparison');setPanel(id);}}}><option value="chart">{isReview?'实际对照':'方案核对'}</option><option value="rows">分时明细</option><option value="changes">人工修改差量</option>{isReview&&<option value="notes">完整复盘意见</option>}<option value="prices">价格与价差对照</option><option value="history">版本与操作记录</option>{!isReview&&<option value="analysis">完整分析</option>}<option value="evidence">依据与经验</option></BusinessSelect></label></div>

  {section==='comparison'&&<>
   {!isReview?<div className="desktop-plan-status"><ol className="simulation-version-steps" aria-label="方案处理进度">{['核对预测','人工参考','确认归档','结果复盘'].map((name,i)=><li key={name} aria-current={i+1===step?'step':undefined} className={i<step?'is-done':''}><b>{i+1}</b>{name}</li>)}</ol><div className="simulation-plan-state-row"><strong>{changes.length?'人工修改 '+changes.length+' 处':'尚未人工调整'}</strong><span>{ids.length}项任务 · 当前任务 {rows.length}个参考时段</span>{changes.length>0&&<label><input type="checkbox" checked={changesOnly} onChange={e=>setChangesOnly(e.target.checked)}/>只看修改</label>}</div></div>:stats&&<div className="simulation-review-verdict"><div><span>本任务共同样本</span><h3>{stats.modified_paired?`人工调整：${stats.improved_points??0}处改善，${stats.worsened_points??0}处退化`:'尚无人工调整，先定位模型偏差'}</h3><small>{stats.n}/{stats.expected}时段配对 · {simTaskName(active)}</small></div><dl><div><dt>{intradayReference?'保存曲线平均绝对误差':'原模型平均绝对误差'}</dt><dd>{fmt(stats.model_mae,2)} <small>{unit}</small></dd></div><div><dt>采用参考平均绝对误差</dt><dd>{fmt(stats.chosen_mae,2)} <small>{unit}</small></dd><small>{change===null?'尚不能评价':change===0?'与原模型相同':`${change>0?'增加':'减少'} ${fmt(Math.abs(change),2)} ${unit}`}</small></div></dl></div>}
   {isReview&&intradayReference&&<RevisionEvaluation value={review?.evaluations?.[active]} unit={unit}/>}

   {candidate&&d.candidates.length>1&&!isReview&&<label>候选<BusinessSelect aria-label="方案候选" value={candidate.id} onChange={e=>chooseCandidate(e.target.value)}>{d.candidates.map(c=><option key={c.id} value={c.id}>{c.name}</option>)}</BusinessSelect></label>}
   {isReview&&panel==='chart'&&review&&<>{!!reviewPoints.length&&<div className="surface-review-workspace"><SimulationReviewCharts rows={reviewPoints} slot={picked?.slot??slot} selectSlot={s=>{setReviewFilter('all');selectSlot(s);}} theme={theme} unit={unit}/>{pointDetails()}</div>}</>}
   {!rows.length?<div className="simulation-empty"><h3>{reviewFilter==='modified'||changesOnly?'当前任务没有人工修改点':isReview?'尚未配对实际':'暂无分时建议'}</h3><p>{isReview&&!review?'点击“配对实际”开始本次复盘。':'可切换任务或查看范围。'}</p>{(reviewFilter!=='all'||changesOnly)&&<button onClick={()=>{setReviewFilter('all');setChangesOnly(false);}}>查看全部时段</button>}</div>:<>
    {(panel==='rows'||!isReview&&panel==='chart')&&<div className="simulation-document-grid"><div className="simulation-document-chart">
    {panel==='rows'?<><div className="simulation-review-focus"><h3>重点时段明细</h3>{isReview&&<label className="surface-runtime-range">明细范围<select aria-label="复盘重点范围" value={reviewFilter} onChange={e=>setReviewFilter(e.target.value)}><option value="all">全部时段</option><option value="modified">人工修改时段</option><option value="largest">偏差前三时段</option></select></label>}</div><IntervalRows key={active+':'+d.version.id+':'+review?.id} rows={rows} slot={picked?.slot??null} select={selectSlot} review={isReview} disabled={disabled||archived} modify={isReview?undefined:r=>modify(active,r.slot)}/></>:<><h3>{simTaskName(active)} · {intradayReference?'保存采用曲线（含基线延续）':'剩余时段参考'}</h3><Chart theme={theme} label="保存模型与人工参考对照" onPoint={i=>rows[i]&&selectSlot(rows[i].slot)} option={()=>({...baseOption(),grid:{left:64,right:20,top:48,bottom:34},legend:{top:0,left:55,textStyle:{color:color('on-surface-variant')}},xAxis:{type:'category',boundaryGap:false,data:rows.map(simTime)},yAxis:{type:'value',name:unit,scale:true,splitLine:{lineStyle:{color:color('outline'),type:'dashed'}}},series:[{name:intradayReference?'保存采用曲线':'模型预测',type:'line',showSymbol:false,lineStyle:{width:2,color:color('data')},itemStyle:{color:color('data')},data:rows.map(r=>r.prediction)},{name:'采用参考',type:'line',showSymbol:false,lineStyle:{width:2.5,color:color('primary')},itemStyle:{color:color('primary')},data:rows.map(r=>r.reference_value),markLine:{silent:true,symbol:'none',data:picked?[{xAxis:simTime(picked),lineStyle:{color:color('on-surface'),type:'dotted'},label:{formatter:simTime(picked)}}]:[]}}]})}/></>}
    </div>{pointDetails()}</div>}
    {panel==='changes'&&<SimulationDifference rows={rows} review={isReview} theme={theme} unit={unit} select={s=>{selectSlot(s);setPanel('rows');}}/>}
   </>}
   {isReview&&review&&panel==='notes'&&<section className="simulation-review-notes"><header className="simulation-section-heading"><h3>复盘意见与适用条件</h3><span>{review.cases.length}条已确认</span></header>{review.cases.length?review.cases.map((c,i)=><div key={i}><strong>{{uncertain:'尚不确定',supported:'本次对照支持',counterexample:'本次对照不支持'}[c.case_kind]||'已确认'}</strong><p>{c.text}</p>{c.conditions&&<p>适用条件：{c.conditions}</p>}{c.actor_name&&<small>{c.actor_name} · {c.known_at?stamp(c.known_at):'时间待核'}</small>}</div>):<p>尚未保存复盘意见。</p>}</section>}
  </>}
  {section==='prices'&&<div className="surface-price-comparison" aria-label="模型与采用参考同时对照"><PriceConsistency report={candidate?.price_comparison} hour={Math.floor((picked?.slot??slot??48)/4)} choose={h=>selectSlot(h*4+(active?.includes('pv_')||active==='rt_price_day_ahead_reference'?0:3))} title="模型原值价格与价差"/><PriceConsistency report={candidate?.adopted_price_comparison} hour={Math.floor((picked?.slot??slot??48)/4)} choose={h=>selectSlot(h*4+(active?.includes('pv_')||active==='rt_price_day_ahead_reference'?0:3))} title="采用参考价格与价差"/></div>}
  {!isReview&&section==='analysis'&&<SimulationAnalysis key={d.version.id} detail={d}/>}
  {section==='history'&&<section className="desktop-detail-pane" aria-label="方案版本与操作记录"><SimulationVersionComparison detail={d} chooseVersion={chooseVersion}/><><h3>版本与人工操作</h3><BusinessTable><thead><tr><th>动作</th><th>版本</th><th>操作人</th><th>时间</th><th>依据</th></tr></thead><tbody>{d.history?.map((h,i)=><tr key={i}><td>{h.action}</td><td>{h.parent_version?'第'+h.parent_version+'版 → ':''}第{h.version}版</td><td>{h.actor_name}</td><td>{stamp(h.created_at)}</td><td>{h.reason}</td></tr>)}</tbody></BusinessTable>{!d.history?.length&&<p>尚无人工修改或确认记录。</p>}</>{review?.pairing&&<><h3>固定实际配对</h3><BusinessTable><thead><tr><th>任务</th><th>固定配对时间</th><th>实际覆盖</th><th>单位</th></tr></thead><tbody>{review.pairing.map((p,i)=><tr key={i}><td>{p.task_name}</td><td>{stamp(p.created_at)}</td><td>{p.paired}/{p.total}</td><td>{p.unit.replace('CNY','元')}</td></tr>)}</tbody></BusinessTable></>}</section>}
  {section==='evidence'&&<SimulationEvidenceWorkspace key={d.version.id+':'+active+':'+picked?.slot} detail={d} advice={advice} reviewPoint={isReview?picked as SimReviewPoint:undefined} back={()=>setSection('comparison')} inputs={curve}/>}
 </section>;
}
