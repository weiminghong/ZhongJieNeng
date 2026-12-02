import {requestKey} from './requestKey';
import './styles/simulation.css';
import {useEffect,useRef,useState} from 'react';
import {createPortal} from 'react-dom';
import {request,useResource,fmt} from './api';
import {Panel,Status} from './components';
import BusinessSelect from './BusinessSelect';
import BusinessTable from './BusinessTable';
import Chart,{baseOption} from './Chart';
import EvidenceOriginalDialog from './EvidenceOriginalDialog';
import type {Theme} from './types';
import type {EvidenceItem} from './evidenceTypes';
import {businessText} from './presentation';

type Point={id:string;slot:number;target_start:string;prediction:number;logical_cutoff:string};
type Task={id:string;name:string;unit:string;points:Point[]};
type Advice={point_id:string;name:string;unit:string;slot:number;target_start:string;prediction:number;reference_value:number|null;delta:number|null;reason:string;reference_reason:string|null};
type Evidence={id:string;title?:string;text?:string;explanation:string;citation?:EvidenceItem['citation'];facts?:{supply?:{name:string;n:number;actual_mean:number|null;source_mae:number|null}[];calendar?:{days:number;mean_price:number|null;mean_pv:number|null};notice?:string}};
type Detail={version:{id:string;version:number;summary:string;limitations:string;logical_cutoff:string};candidates:{id:string;name:string;advice:Advice[]}[];evidence:Evidence[];archives:{id:string}[];reviews:{id:string;result:{tasks:Record<string,{n:number;expected:number;model_mae:number|null;chosen_mae:number|null;unit:string}>};cases:{text:string;case_kind:string}[]}[];agent:{mode:string;status:string}|null;notice:string};
function EditDialog({item,close,save}:{item:Advice;close:()=>void;save:(value:number,reason:string)=>Promise<void>}){
 const ref=useRef<HTMLDialogElement>(null),[value,setValue]=useState(''),[why,setWhy]=useState(''),[busy,setBusy]=useState(false),[error,setError]=useState('');
 useEffect(()=>{const previous=document.activeElement as HTMLElement;ref.current?.showModal();return()=>{ref.current?.close();previous?.focus();};},[]);
 return createPortal(<dialog ref={ref} className="evidence-original-dialog" onCancel={close}><header><h2>修改人工参考值</h2><button onClick={close}>关闭</button></header><p>{item.name} · {item.target_start.slice(11,16)} · 原模型值 {fmt(item.prediction,3)} {item.unit}</p><p>原模型预测保留；修改另存新版本，差值由系统重算。</p><label>人工参考值<input type="number" value={value} onChange={e=>setValue(e.target.value)}/></label><label>修改理由<textarea value={why} onChange={e=>setWhy(e.target.value)}/></label>{error&&<p role="alert">{error}</p>}<button disabled={busy||!value||!why.trim()||!Number.isFinite(Number(value))} onClick={async()=>{setBusy(true);try{await save(Number(value),why);close();}catch(e){setError((e as Error).message);}finally{setBusy(false);}}}>保存新版本并重算</button></dialog>,document.body);
}

export default function SimulationWorkflow({day,theme}:{day:string;theme:Theme}){
 const [until,setUntil]=useState('12:00'),[revision,setRevision]=useState(0),[selected,setSelected]=useState(''),[task,setTask]=useState(''),[step,setStep]=useState('forecast'),[reason,setReason]=useState(''),[text,setText]=useState(''),[caseKind,setCaseKind]=useState('uncertain'),[busy,setBusy]=useState(false),[error,setError]=useState(''),[message,setMessage]=useState(''),[edit,setEdit]=useState<Advice|null>(null),[original,setOriginal]=useState<EvidenceItem|null>(null);
 const data=useResource<{tasks:Task[];plans:{id:string;version:number;summary:string;archived:number}[];observations:{slot:number;pv_actual:number;rt_price:number}[];notice:string}>('/api/v1/simulation/context?'+new URLSearchParams({day,until}),revision,30000);
 const detail=useResource<Detail>(selected?'/api/v1/simulation/plans/'+encodeURIComponent(selected):null,revision);
 const d=detail.data,candidate=d?.candidates[0],current=data.data?.tasks.find(t=>t.id===task)||data.data?.tasks[0];
 async function act(action:string,extra:Record<string,unknown>={}){
  setBusy(true);setError('');setMessage('');
  try{const out=await request<{version_id?:string}>('/api/v1/simulation/commands',{action,day,until,reason:reason.trim(),key:requestKey(),...extra});if(out.version_id){setSelected(out.version_id);setStep(['archive','review','confirm_review'].includes(action)?'review':'plan');}setRevision(v=>v+1);setMessage('操作已保存，相关结果已更新。');return out;}catch(e){setError((e as Error).message);throw e;}finally{setBusy(false);}
 }
 const run=(action:string,extra:Record<string,unknown>={})=>{void act(action,extra).catch(()=>{});};
 const reviewed=d?.reviews[0];
 return <div className="simulation-flow">
  <Panel title="公开数据模拟电厂" subtitle="已有21列数据 → 六项模型预测 → 有依据的方案 → 人工修改 → 确认归档 → 实际配对复盘 → 经验复用">
   <Status loading={data.loading} error={data.error}/>{data.data&&<p>{data.data.notice}</p>}
   <div className="research-filters"><label>模拟业务截止<input type="time" value={until} onChange={e=>setUntil(e.target.value)}/></label><label>操作依据<textarea value={reason} onChange={e=>setReason(e.target.value)} placeholder="说明本次预测、方案或确认的目的"/></label><button disabled={busy||!reason.trim()||!data.data} onClick={()=>run('predict')}>调用已有六项模型</button><button disabled={busy||!reason.trim()||!data.data} onClick={()=>run('plan')}>按当前截止生成方案</button></div>
   <p>操作身份取自当前登录会话。截止约束预测可用时间；观测采用明确的一小时模拟延迟，不能视为真实在线时延。</p>
   {error&&<p role="alert">{businessText(error)}</p>}{message&&<p role="status">{message}</p>}{busy&&<p role="status">正在处理本次业务操作，请稍候…</p>}
   <nav className="workspace-section-tabs" aria-label="模拟电厂工作流程">{[['forecast','预测与输入'],['plan','方案与修改'],['review','归档与复盘']].map(([id,name])=><button key={id} aria-current={step===id?'page':undefined} onClick={()=>setStep(id)}>{name}</button>)}</nav>
  </Panel>
  {step==='forecast'&&<Panel title="当前截止可用的六项预测" subtitle="日内逐点预测仅展示其输入截止已经到达的结果；未来尚未产生的日内预测不提前展示。">
   <div className="research-filters">{data.data?.tasks.map(t=><button key={t.id} onClick={()=>setTask(t.id)}>{t.name} · {t.points.length}点</button>)}</div>
   {current?.points.length?<><h3>{current.name} · {current.unit}</h3><Chart theme={theme} label="模拟电厂保存预测与可见观测" option={()=>({...baseOption(),xAxis:{type:'category',data:current.points.map(p=>p.target_start.slice(11,16))},yAxis:{type:'value',name:current.unit,scale:true},series:[{name:'已有模型预测',type:'line',symbol:'none',data:current.points.map(p=>p.prediction)},{name:'截止内可见实际',type:'line',symbol:'none',lineStyle:{type:'dashed'},data:current.points.map(p=>{const obs=data.data?.observations.find(o=>o.slot===p.slot);return current.id.includes('pv_')?obs?.pv_actual??null:current.id==='rt_price_day_ahead_reference'?obs?.rt_price??null:null;})}]})}/><BusinessTable><thead><tr><th>时段</th><th>模型预测 / {current.unit}</th><th>模拟可用时点</th></tr></thead><tbody>{current.points.map(p=><tr key={p.id}><td>{p.target_start.slice(11,16)}</td><td>{fmt(p.prediction,3)}</td><td>{p.logical_cutoff.slice(0,16).replace('T',' ')}</td></tr>)}</tbody></BusinessTable></>:<p className="research-empty">此日期及截止没有可用预测。填写操作依据后可调用已有模型。</p>}
  </Panel>}
  {step!=='forecast'&&<Panel title="选择保存方案"><label>当前日期方案<BusinessSelect value={selected} onChange={e=>setSelected(e.target.value)}><option value="">请选择方案</option>{data.data?.plans.map(p=><option key={p.id} value={p.id}>第{p.version}版 · {p.archived?'已归档':'待确认'} · {p.summary.slice(0,40)}</option>)}</BusinessSelect></label><Status loading={detail.loading} error={detail.error}/></Panel>}
  {step==='plan'&&d&&<>
   <Panel title={'方案 · 第'+d.version.version+'版'}><p>{d.version.summary}</p><p>{d.version.limitations}</p><p>{d.agent?.mode==='llm_assisted'?'智能体文字分析已生成，数值引用保存模型输出。':'当前为规则工具分析。'}{d.agent?.status==='provider_failed'?'文字服务未完成，工具事实保留；请人工核对。':''}</p><p>本版截止 {d.version.logical_cutoff.slice(0,16).replace('T',' ')}。{d.archives.length?'本版已归档，不能覆盖；需调整时另存新版本。':'核对后在“归档与复盘”确认保存。'}</p>
    <BusinessTable><thead><tr><th>任务与时段</th><th>模型原值</th><th>人工参考值</th><th>相对模型差值</th><th>依据与操作</th></tr></thead><tbody>{candidate?.advice.map(p=><tr key={p.point_id}><td>{p.name}<br/>{p.target_start.slice(11,16)} · {p.unit}</td><td>{fmt(p.prediction,3)}</td><td>{fmt(p.reference_value,3)}</td><td>{fmt(p.delta,3)}</td><td>{p.reference_reason||p.reason}<br/><button onClick={()=>setEdit(p)}>修改参考值</button></td></tr>)}</tbody></BusinessTable>
   </Panel>
   <Panel title="方案证据与输入背景"><p>供需与日历只作有明确截止的分析背景；是否参与模型由既有输入合同决定，不能当成因果贡献。</p>{d.evidence.filter(e=>e.citation||e.text||e.facts?.supply).map(e=><section key={e.id}><h3>{e.title||'保存依据'}</h3><p>{e.text||e.explanation}</p>{e.citation&&<button onClick={()=>setOriginal({id:e.id,kind:'clause',title:e.title||'原文依据',summary:e.text||'',citation:e.citation})}>查看原文依据</button>}{e.facts?.supply&&<><BusinessTable><thead><tr><th>供需背景</th><th>已知时段</th><th>源实际均值</th><th>源预测平均绝对误差</th></tr></thead><tbody>{e.facts.supply.map(g=><tr key={g.name}><td>{g.name}</td><td>{g.n}</td><td>{fmt(g.actual_mean,3)}</td><td>{fmt(g.source_mae,3)}</td></tr>)}</tbody></BusinessTable><p>相同日历历史 {e.facts.calendar?.days??0}天；实时均价 {fmt(e.facts.calendar?.mean_price,2)} 元/MWh。{e.facts.notice}</p></>}</section>)}</Panel>
  </>}
  {step==='review'&&d&&<Panel title="确认归档与实际配对复盘"><p>本流程保存研究参考值，不对外申报、不产生正式经营账目。归档后可用真实历史观测配对，并由登录用户确认经验。</p>{!d.archives.length?<button disabled={busy||!reason.trim()} onClick={()=>run('archive',{version_id:selected,candidate_id:candidate?.id})}>确认本版方案并归档</button>:<><p>此版已经确认归档。</p><button disabled={busy||!reason.trim()} onClick={()=>run('review',{archive_id:d.archives[0].id})}>按归档时段配对实际值</button></>}{reviewed&&<><BusinessTable><thead><tr><th>任务</th><th>实际配对</th><th>模型误差</th><th>人工参考误差</th></tr></thead><tbody>{Object.entries(reviewed.result.tasks).map(([id,t])=><tr key={id}><td>{data.data?.tasks.find(x=>x.id===id)?.name||'预测任务'}</td><td>{t.n}/{t.expected}</td><td>{fmt(t.model_mae,3)} {t.unit.replace('CNY','元')}</td><td>{fmt(t.chosen_mae,3)} {t.unit.replace('CNY','元')}</td></tr>)}</tbody></BusinessTable><p>仅评价归档建议覆盖的共同配对时段；误差变化不等于正式收益改善。</p><label>经验结论<select value={caseKind} onChange={e=>setCaseKind(e.target.value)}><option value="uncertain">尚不确定</option><option value="supported">本次对照支持</option><option value="counterexample">本次对照不支持</option></select></label><label>复盘意见<textarea value={text} onChange={e=>setText(e.target.value)}/></label><button disabled={busy||!text.trim()||!reason.trim()} onClick={()=>run('confirm_review',{review_id:reviewed.id,text,case_kind:caseKind})}>确认复盘并保存经验</button>{reviewed.cases.map((c,i)=><p key={i}>已保存经验：{c.text}</p>)}</>}</Panel>}
  {edit&&<EditDialog item={edit} close={()=>setEdit(null)} save={async(value,why)=>{await act('revise',{version_id:selected,reason:why,changes:[{point_id:edit.point_id,reference_value:value,reason:why}]});}}/>}
  {original&&<EvidenceOriginalDialog evidence={original} close={()=>setOriginal(null)}/>}
 </div>;
}
