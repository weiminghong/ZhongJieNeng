import {useEffect,useState,type ReactNode} from 'react';
import {ArrowUpRight} from 'lucide-react';
import Chart,{baseOption,color} from './Chart';
import {fmt} from './api';
import BusinessSelect from './BusinessSelect';
import type {EvidenceItem} from './evidenceTypes';
import type {Theme} from './types';
import {simTaskName,simTime,type SimAdvice,type SimDetail,type SimReviewPoint} from './simulationTypes';

type Row={point_id:string;slot:number;target_start:string;prediction:number;reference_value:number|null;unit:string};
function IntervalRows({rows,slot,select,review,disabled,modify}:{rows:Row[];slot:number|null;select:(n:number)=>void;review?:boolean;disabled?:boolean;modify?:(row:Row)=>void}){
 const [page,setPage]=useState(0);
 const found=rows.findIndex(r=>r.slot===slot),pages=Math.max(1,Math.ceil(rows.length/12));
 useEffect(()=>{if(found>=0)setPage(Math.floor(found/12));},[found]);
 const current=Math.min(page,pages-1);
 return <><div className="table-wrap"><table><thead><tr><th>时段</th><th>模型预测 / {rows[0]?.unit.replace('CNY','元')}</th><th>采用参考</th><th>{review?'实际值':'调整差值'}</th>{review&&<th>采用偏差</th>}<th>操作</th></tr></thead><tbody>{rows.slice(current*12,(current+1)*12).map(r=><tr key={r.point_id} aria-selected={r.slot===slot}><td><button className="simulation-text-button" onClick={()=>select(r.slot)}>{simTime(r)}</button></td><td>{fmt(r.prediction,2)}</td><td>{fmt(r.reference_value,2)}</td><td>{fmt(review?(r as SimReviewPoint).actual:r.reference_value===null?null:r.reference_value-r.prediction,2)}</td>{review&&<td>{fmt((r as SimReviewPoint).reference_error,2)}</td>}<td>{modify?<button disabled={disabled} onClick={()=>modify(r)}>修改</button>:<button className="simulation-text-button" onClick={()=>select(r.slot)}>定位</button>}</td></tr>)}</tbody></table></div>{pages>1&&<nav className="business-table-pages" aria-label="方案时段独立分页"><button disabled={!current} onClick={()=>setPage(n=>n-1)}>上一页</button><span>{current+1}/{pages}页 · {rows.length}个时段</span><button disabled={current+1>=pages} onClick={()=>setPage(n=>n+1)}>下一页</button></nav>}</>;
}
export default function SimulationPlanView({detail,stage,task,slot,theme,candidateId,chooseCandidate,selectTask,selectSlot,disabled,archived,open,modify,curve,original,nextAnalysis}:{detail:SimDetail;stage:string;task:string;slot:number|null;theme:Theme;candidateId:string;chooseCandidate:(id:string)=>void;selectTask:(id:string)=>void;selectSlot:(n:number)=>void;disabled:boolean;archived:boolean;open:(action:string,title:string,extra?:Record<string,unknown>,advice?:SimAdvice)=>void;modify:(task:string,slot:number)=>void;curve:(a:SimAdvice)=>void;original:(item:EvidenceItem)=>void;nextAnalysis?:()=>void}){
 const [section,setSection]=useState('comparison'),[changesOnly,setChangesOnly]=useState(false);
 const d=detail,candidate=d.candidates.find(c=>c.id===candidateId)||d.candidates[0],review=d.reviews[0],isReview=stage==='review';
 const ids=isReview?Object.keys(review?.result.tasks||{}):[...new Set(candidate?.advice.map(a=>a.task_id))];
 const active=ids.includes(task)?task:ids[0];
 const changes=candidate?.advice.filter(a=>a.reference_value!==null&&a.reference_value!==a.prediction)||[];
 const rows=(isReview?review?.points:candidate?.advice)?.filter(a=>a.task_id===active&&(!changesOnly||isReview||a.reference_value!==null&&a.reference_value!==a.prediction)).map(a=>({...a,reference_value:a.reference_value??a.prediction}))||[];
 const picked=rows.find(a=>a.slot===slot)||rows[0];
 const stats=review?.result.tasks[active];
 const change=stats?.model_mae!=null&&stats.chosen_mae!=null?stats.chosen_mae-stats.model_mae:null;
 const unit=rows[0]?.unit.replace('CNY','元')||'';
 const canConfirm=!!review&&Object.values(review.result.tasks).some(t=>t.n>0);
 const actions:ReactNode=isReview?(review?<button className="primary-button" disabled={disabled||!canConfirm} onClick={()=>open('confirm_review','确认复盘意见',{review_id:review.id})}>保存复盘意见</button>:<button className="primary-button" disabled={disabled} onClick={()=>archived?open('review','配对归档实际',{archive_id:d.archives[0].id}):open('archive','确认方案并归档',{version_id:d.version.id,candidate_id:candidate?.id})}>{archived?'配对实际':'确认归档'}</button>):<button className="primary-button" disabled={disabled||archived} onClick={()=>open('archive','确认方案并归档',{version_id:d.version.id,candidate_id:candidate?.id})}>{archived?'已归档':'确认归档'}</button>;
 return <section className="simulation-plan-document" aria-label={isReview?'归档复盘工作区':'量价方案工作区'}>
  <header className="simulation-document-heading"><div><h2>{isReview?'实际对照':'方案对照'}</h2><span>第{d.version.version}版 · 截止 {d.version.logical_cutoff.slice(11,16)} · {archived?'已归档':'待确认'}</span></div>{actions}</header>
  {!isReview&&<nav className="simulation-inline-tabs" aria-label="方案分区">{[['comparison','量价与修改'],['evidence','依据与经验'],['analysis','分析全文']].map(([id,name])=><button key={id} aria-pressed={section===id} onClick={()=>setSection(id)}>{name}</button>)}</nav>}
  {(!isReview&&section==='comparison'||isReview)&&<>
   {!isReview&&<div className="simulation-plan-highlights"><span>{ids.length}项任务 · {candidate?.advice.length||0}个建议时段 · 人工修改{changes.length}处</span>{changes.slice(0,3).map(a=><button key={a.point_id} className="simulation-text-button" onClick={()=>{selectTask(a.task_id);selectSlot(a.slot);}}>{simTaskName(a.task_id)} {simTime(a)} · {fmt(a.delta,2)} {a.unit.replace('CNY','元')}</button>)}{!!changes.length&&<label><input type="checkbox" checked={changesOnly} onChange={e=>setChangesOnly(e.target.checked)}/>只看修改</label>}</div>}
   {!rows.length?<div className="simulation-empty"><h3>{isReview?'尚未配对实际':'暂无分时建议'}</h3><p>{isReview?'点击“配对实际”开始本次复盘。':'请查看分析全文和依据。'}</p></div>:<>
    <nav className="simulation-inline-tabs" aria-label={isReview?'复盘任务':'方案任务'}>{ids.map(id=><button key={id} aria-pressed={active===id} onClick={()=>{selectTask(id);const first=(isReview?review?.points:candidate?.advice)?.find(a=>a.task_id===id);if(first)selectSlot(first.slot);}}>{simTaskName(id)}</button>)}</nav>
    {candidate&&d.candidates.length>1&&!isReview&&<label>候选<BusinessSelect aria-label="方案候选" value={candidate.id} onChange={e=>chooseCandidate(e.target.value)}>{d.candidates.map(c=><option key={c.id} value={c.id}>{c.name}</option>)}</BusinessSelect></label>}
    <div className="simulation-document-grid"><div className="simulation-document-chart">
     {isReview&&stats&&<dl className="simulation-comparison-summary"><div><dt>原模型误差</dt><dd>{fmt(stats.model_mae,2)} <small>{unit}</small></dd></div><div><dt>采用参考误差</dt><dd>{fmt(stats.chosen_mae,2)} <small>{unit}</small></dd></div><div><dt>配对覆盖</dt><dd>{stats.n}/{stats.expected}</dd></div></dl>}
     <Chart theme={theme} label={isReview?'归档模型、采用参考与实际对照':'保存模型与人工参考对照'} onPoint={i=>{if(rows[i])selectSlot(rows[i].slot);}} option={()=>({...baseOption(),grid:{left:64,right:20,top:48,bottom:34},legend:{top:0,left:55,textStyle:{color:color('on-surface-variant')}},xAxis:{type:'category',boundaryGap:false,data:rows.map(simTime)},yAxis:{type:'value',name:unit,scale:true,splitLine:{lineStyle:{color:color('outline'),type:'dashed'}}},series:[{name:'模型预测',type:'line',showSymbol:false,lineStyle:{width:2,color:color('data')},itemStyle:{color:color('data')},data:rows.map(r=>r.prediction)},{name:'采用参考',type:'line',showSymbol:false,lineStyle:{width:2.5,color:color('primary')},itemStyle:{color:color('primary')},data:rows.map(r=>r.reference_value),markLine:{silent:true,symbol:'none',data:picked?[{xAxis:simTime(picked),lineStyle:{color:color('on-surface'),type:'dotted'},label:{formatter:simTime(picked)}}]:[]}},...(isReview?[{name:'配对实际',type:'line' as const,showSymbol:false,lineStyle:{type:'dashed' as const,color:color('warning')},itemStyle:{color:color('warning')},data:(rows as SimReviewPoint[]).map(r=>r.actual)}]:[])]})}/>
    </div><aside className="simulation-document-detail" aria-label="方案所选时段"><span>所选时段</span><h3>{picked&&simTime(picked)}</h3><dl><div><dt>模型预测</dt><dd>{fmt(picked?.prediction,2)}</dd></div><div><dt>采用参考</dt><dd>{fmt(picked?.reference_value,2)}</dd></div><div><dt>{isReview?'配对实际':'调整差值'}</dt><dd>{fmt(isReview?(picked as SimReviewPoint)?.actual:picked?.reference_value==null?null:picked.reference_value-picked.prediction,2)}</dd></div></dl><small>{unit}</small>
     {isReview?<p className="simulation-review-change">{change===null?'尚不能评价':change===0?'平均误差未变':`平均误差${change>0?'增加':'减少'} ${fmt(Math.abs(change),2)} ${unit}`}</p>:<><p>{(picked as SimAdvice)?.reference_reason||(picked as SimAdvice)?.reason}</p><button disabled={disabled||archived||!picked} onClick={()=>picked&&modify(active,picked.slot)}>修改本时段</button><button className="simulation-text-button" onClick={()=>picked&&curve(picked as SimAdvice)}>查看输入与依据<ArrowUpRight size={14}/></button></>}
    </aside></div>
    <IntervalRows key={active+':'+d.version.id+':'+(review?.id||'plan')} rows={rows} slot={picked?.slot??null} select={selectSlot} review={isReview} disabled={disabled||archived} modify={isReview?undefined:r=>modify(active,r.slot)}/>
   </>}
   {isReview&&review&&<section className="simulation-review-notes"><header className="simulation-section-heading"><h3>已确认意见</h3><span>{review.cases.length}条</span></header>{review.cases.length?review.cases.map((c,i)=><div key={i}><strong>{{uncertain:'尚不确定',supported:'本次对照支持',counterexample:'本次对照不支持'}[c.case_kind]||'已确认'}</strong><p>{c.text}</p></div>):<p>尚未保存复盘意见。</p>}{!!review.cases.length&&nextAnalysis&&<button onClick={nextAnalysis}>进入下一业务日分析</button>}</section>}
  </>}
  {!isReview&&section==='analysis'&&<div className="simulation-analysis-copy"><h3>智能体分析</h3>{d.agent?.status==='provider_failed'&&<p role="status">文字分析未完成。</p>}<p>{d.version.summary}</p>{d.version.limitations&&<p>{d.version.limitations}</p>}</div>}
  {!isReview&&section==='evidence'&&<div className="simulation-reference-document"><h3>原文依据</h3>{d.evidence.filter(e=>e.citation).map(e=><div key={e.id}><strong>{e.title}</strong><p>{e.text?.slice(0,160)}</p><button className="simulation-text-button" onClick={()=>original({id:e.id,kind:'clause',title:e.title||'原文依据',summary:e.text||'',citation:e.citation})}>查看原文<ArrowUpRight size={14}/></button></div>)}<h3>经验引用</h3>{d.experience_retrievals.length?d.experience_retrievals.map((e,i)=><div key={i}><strong>{e.disposition==='used'?'已引用':'未引用'}</strong><p>{e.text}</p><small>{e.reason}</small></div>):<p>暂无符合范围的历史经验。</p>}</div>}
 </section>;
}
