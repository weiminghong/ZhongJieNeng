import BusinessTable from "./BusinessTable";
import BoundedSelect from "./BoundedSelect";
import { useEffect,useRef,useState } from 'react';
import { Panel,Status } from './components';
import { request,stamp,useResource } from './api';
import { requestKey } from './requestKey';
import { businessText } from './presentation';
import OperatingImportForm from './OperatingImportForm';
import OperatingBatch,{type ImportDraft} from './OperatingBatch';
import OperatingRecordDetail from './OperatingRecordDetail';
import PolicyReadiness from './PolicyReadiness';
import OperatingSettlementForm from './OperatingSettlementForm';
import PredictionDataPreparation from './PredictionDataPreparation';
import type {OperatingSummary,OperatingRecord,OperatingModel} from './operatingTypes';
import type {Theme} from './types';
const kinds:Record<string,string>={receipt_batch:'资料接入批次',profile:'经营画像',rule:'业务规则卡',contract:'合同成交与分解',right:'权益与机制资格',reservation:'权益在途占用',right_use:'权益履约分配',model_input:'现有模型输入',forecast:'保存的模型预测',bid:'报价方案',submission:'实际申报记录',receipt:'平台回执',clearing:'市场出清',meter:'结算计量',reference:'参考价格',assessment:'官方费用依据',bill:'官方账单',calculation:'分项核算',reconciliation:'账单对账',review:'业务复核',workflow_task:'智能体业务任务'};
const groups=[{id:'readiness',name:'就绪与待办',kinds:[]},{id:'intake',name:'接入批次',kinds:['receipt_batch']},{id:'profile',name:'经营底账',kinds:['profile']},{id:'rules',name:'政策规则',kinds:['rule']},{id:'rights',name:'合同权益',kinds:['contract','right','reservation','right_use','reference']},{id:'forecast',name:'预测与报价',kinds:['model_input','forecast','bid']},{id:'submission',name:'申报与回执',kinds:['submission','receipt']},{id:'actuals',name:'出清与计量',kinds:['clearing','meter','reference','assessment']},{id:'settlement',name:'账单与对账',kinds:['calculation','bill','reconciliation']},{id:'review',name:'复核与证据',kinds:['review']},{id:'tasks',name:'业务任务',kinds:['workflow_task']}];
const importable=['profile','rule','contract','right','reservation','right_use','model_input','bid','submission','receipt','clearing','meter','reference','assessment','bill','review'];
type Catalog={records:OperatingSummary[];notice:string;capabilities:{can_write:boolean;can_review:boolean;identity_verified:boolean;can_activate_business_rules:boolean;formal_submission_connected:boolean}};
type WorkspaceProps={theme:Theme;navigate:(tab:string)=>void;initialSection?:string};
export default function OperatingWorkspace(props:WorkspaceProps){
 const [view,setView]=useState(props.initialSection&&props.initialSection!=='readiness'?'records':'prediction');
 useEffect(()=>{if(props.initialSection&&props.initialSection!=='readiness')setView('records');},[props.initialSection]);
 return <><nav className="workspace-section-tabs" aria-label="扩展接入用途">
  <button type="button" aria-current={view==='prediction'?'page':undefined} onClick={()=>setView('prediction')}>预测数据准备</button>
  <button type="button" aria-current={view==='records'?'page':undefined} onClick={()=>setView('records')}>经营资料</button>
 </nav>{view==='prediction'?<PredictionDataPreparation/>:<OperatingRecords {...props}/>}</>;
}
function OperatingRecords({theme,navigate,initialSection='readiness'}:WorkspaceProps){
 const [profileId,setProfileId]=useState(()=>sessionStorage.getItem('cecep-operating-profile')||'');const [section,setSection]=useState(initialSection);const [kind,setKind]=useState('profile');
 const [batch,setBatch]=useState<ImportDraft[]>([]);
 const [revision,setRevision]=useState(0);const [chosen,setChosen]=useState('');const [showForm,setShowForm]=useState(false);const [formKind,setFormKind]=useState('profile');
 const [actor,setActor]=useState(()=>localStorage.getItem('cecep-research-actor')||'');const [reason,setReason]=useState('');const [confirmed,setConfirmed]=useState(false);const [busy,setBusy]=useState(false);const [error,setError]=useState('');const [message,setMessage]=useState('');
 const today=new Date().toLocaleDateString('sv-SE',{timeZone:'Asia/Shanghai'});const [start,setStart]=useState(today);const [end,setEnd]=useState(today);const [page,setPage]=useState(0);const [input,setInput]=useState('');const [rule,setRule]=useState('');
 const pendingAction=useRef<{fingerprint:string;key:string}|null>(null);const executing=useRef(false);
 const active=useRef(profileId);active.current=profileId;
 const profiles=useResource<Catalog>('/api/v1/operations/catalog?kind=profile',revision,15000);
 const profile=profiles.data?.records.find(p=>p.id===profileId)||null;
 const all=useResource<Catalog>(profile?'/api/v1/operations/catalog?profile_id='+encodeURIComponent(profile.id):null,revision,3000);
 const records=all.data?.records||[];const caps=all.data?.capabilities||profiles.data?.capabilities;
 const models=useResource<{models:OperatingModel[]}>('/api/v1/operations/models',revision);
 const scope=new URLSearchParams({profile_id:profileId,period_start:start,period_end:end});
 const ready=useResource<{overall:string;notice:string;stages:{name:string;ready:boolean;missing:string[]}[];counts:Record<string,number>;identity_mode:string}>(profile&&start&&end&&start<=end?'/api/v1/operations/readiness?'+scope:null,revision,10000);
 const runningDetail=records.some(r=>r.id===chosen&&r.kind==='workflow_task'&&['queued','running','cancel_requested'].includes(r.state));
 const detail=useResource<OperatingRecord>(chosen?'/api/v1/operations/records/'+encodeURIComponent(chosen):null,revision,runningDetail?2000:0);
 useEffect(()=>{setSection(initialSection);setKind(initialSection==='tasks'?'workflow_task':'profile');setShowForm(false);},[initialSection]);
 useEffect(()=>{setChosen('');setConfirmed(false);setShowForm(false);setInput('');setRule('');setMessage('');setError('');setPage(0);if(profileId)sessionStorage.setItem('cecep-operating-profile',profileId);},[profileId]);
 function selectGroup(id:string){const g=groups.find(x=>x.id===id)!;setSection(id);setKind(g.kinds[0]||'profile');setChosen('');setConfirmed(false);setShowForm(false);setPage(0);}
 function open(id:string){setChosen(id);setConfirmed(false);setShowForm(false);}
 function saved(id:string){setRevision(v=>v+1);setShowForm(false);setChosen(id);setConfirmed(false);setMessage('已保存独立资料版本；请核对来源、内容和下游适用状态。');if(formKind==='profile')setProfileId(id);}
 async function run(action:string,extra:Record<string,any>={}){if(executing.current)return;if(!actor.trim()||!reason.trim()){setError('请先填写本次操作人和业务依据。');return;}if(['check','approve','reject','withdraw','release','dispute','close'].includes(action)&&!confirmed){setError('请明确勾选已经核对当前保存版本与来源。');return;}const current=profileId;const fingerprint=JSON.stringify({action,extra,chosen,current,actor,reason,confirmed});if(pendingAction.current?.fingerprint!==fingerprint)pendingAction.current={fingerprint,key:requestKey()};executing.current=true;setBusy(true);setError('');setMessage('');try{const result=await request<any>('/api/v1/operations/commands',{action,record_id:chosen||undefined,actor:actor.trim(),reason:reason.trim(),key:pendingAction.current!.key,confirmed,...extra});pendingAction.current=null;if(active.current!==current)return;setRevision(v=>v+1);if(result.id)setChosen(result.id);setConfirmed(false);setMessage(action==='test_rule'?(result.passed?'独立算例实际执行通过，请继续核对适用范围与审核授权。':'独立算例未通过，规则不能启用。'):'操作结果已保存，请查看实际状态与缺口。');}catch(e){if(active.current===current)setError(businessText((e as Error).message));}finally{executing.current=false;setBusy(false);}}
 const batchRecords=batch.map(item=>({id:'batch:'+item.key,kind:item.kind,kind_name:'待接收资料',name:item.metadata.name||'待接收资料',version:1,profile_id:profileId,parent_id:null,source_kind:profile?.source_kind||'actual_declared',source_name:'仅在当前接入清单，尚未保存',state:'draft',state_name:'待批次保存',created_at:'',actor,has_original:!!item.filename}));
 const visible=(kind==='profile'?profiles.data?.records||[]:records.filter(r=>r.kind===kind));const canOperate=!busy&&!!actor.trim()&&!!reason.trim();
 return <div className="operating-workspace">
 <Panel title="浙江光伏业务链" subtitle="经营底账、预测、实际申报、市场结果、结算计量和官方账单分别保存，通过明确版本关联。">
 <Status loading={profiles.loading||models.loading} error={profiles.error||models.error}/>
 <div className="research-filters"><label>经营画像<BoundedSelect disabled={batch.length>0||busy} aria-label="经营画像" value={profileId} onChange={e=>setProfileId(e.target.value)}><option value="">请选择或先建档</option>{profiles.data?.records.map(p=><option key={p.id} value={p.id}>{businessText(p.name)} · 第{p.version}版 · {p.state_name}</option>)}</BoundedSelect></label><label>业务起日<input disabled={batch.length>0} aria-label="经营业务起日" type="date" value={start} onChange={e=>setStart(e.target.value)}/></label><label>业务止日<input disabled={batch.length>0} aria-label="经营业务止日" type="date" value={end} onChange={e=>setEnd(e.target.value)}/></label><button disabled={batch.length>0} onClick={()=>{setFormKind('profile');setShowForm(true);setSection('profile');setKind('profile');}}>创建经营画像</button></div>
 {profile&&<p className="research-help">当前用途：{profile.source_name}。画像核对状态：{profile.state_name}。{caps?.identity_verified?'当前为服务器核验身份。':'当前身份为内网声明，真实业务规则启用和正式资料对账归档仍需企业授权。'}外部正式申报未连接。</p>}
 <div className="business-form-grid"><label>本次操作人<input value={actor} onChange={e=>{setActor(e.target.value);setConfirmed(false);}} placeholder="填写操作人"/></label><label>本次业务依据<textarea rows={2} value={reason} onChange={e=>{setReason(e.target.value);setConfirmed(false);}} placeholder="说明收录、核对或计算的实际依据"/></label></div>
 <label className="unified-confirm"><input type="checkbox" checked={confirmed} onChange={e=>setConfirmed(e.target.checked)}/>已核对当前所选保存版本、来源原件、业务范围与本次操作依据</label>
 {!profile&&!profiles.loading&&<p className="research-empty">尚未选择经营画像。已有模型、山东研究数据及演示合同不会自动变成本站真实资料。</p>}
 {start>end&&<p className="knowledge-warning">业务起日不能晚于止日。</p>}
 </Panel>
 <nav className="operating-steps" aria-label="浙江经营业务步骤">{groups.map(g=><button key={g.id} aria-current={section===g.id?'step':undefined} onClick={()=>selectGroup(g.id)}>{g.name}</button>)}</nav>
 {error&&<p className="state error" role="alert">{error}</p>}{message&&<p className="inline-success" role="status">{message}</p>}
 <Status loading={all.loading} error={all.error}/>
 {section==='readiness'&&<Panel title="本期资料与业务待办" subtitle="资料存在、具备计算输入和已完成正式业务分别核验。缺失、未知和不适用不合并为零。"><Status loading={ready.loading} error={ready.error}/>{ready.data&&<><h3>{ready.data.overall}</h3><p className="research-help">{businessText(ready.data.notice)}</p><div className="operating-readiness">{ready.data.stages.map((s,i)=><article key={s.name}><h3>{i+1}. {s.name} · {s.ready?'资料目录可继续核验':'待补或待核'}</h3>{s.missing.map((m,j)=><p key={j}>{businessText(m)}</p>)}<button onClick={()=>selectGroup(['profile','rules','forecast','submission','actuals','rights','settlement'][i]||'review')}>前往处理</button></article>)}</div></>}
 <p className="research-help">现有模型直接使用；本业务链没有训练或自动自迭代入口。研究数据可以独立研究验证，不替代浙江实际合同、回执、出清和账单。</p></Panel>}
 {['readiness','rules'].includes(section)&&<PolicyReadiness profile={profileId} start={start} end={end} revision={revision} navigate={navigate} section={selectGroup} open={open}/>}
 {section!=='readiness'&&<Panel title="所选业务资料与保存版本" subtitle="单击查看独立详情；真实事实、临时版本和修订关系按来源保留。">
 <div className="research-filters"><label>业务资料类型<BoundedSelect aria-label="经营资料类型" value={kind} onChange={e=>{setKind(e.target.value);setPage(0);setChosen('');setConfirmed(false);setShowForm(false);}}>{groups.find(g=>g.id===section)?.kinds.map(k=><option key={k} value={k}>{kinds[k]}</option>)}</BoundedSelect></label>{importable.includes(kind)&&<button disabled={!caps?.can_write||(kind!=='profile'&&!profile)||(kind==='profile'&&batch.length>0)} onClick={()=>{setFormKind(kind);setShowForm(true);setChosen('');}}>收录{kind==='profile'?'经营画像':kinds[kind]}</button>}</div>
 {visible.length?<><div className="table-wrap"><BusinessTable><thead><tr><th>业务名称</th><th>版本</th><th>状态</th><th>用途</th><th>保存时间</th><th>操作</th></tr></thead><tbody>{visible.slice(page*12,page*12+12).map(r=><tr key={r.id}><td>{businessText(r.name)}</td><td>第{r.version}版</td><td>{r.state_name}</td><td>{r.source_name}</td><td>{stamp(r.created_at)}</td><td><button onClick={()=>open(r.id)}>查看详情与依据</button></td></tr>)}</tbody></BusinessTable></div><div className="research-filters"><button disabled={!page} onClick={()=>setPage(v=>v-1)}>上一页资料</button><span>第{page+1}页 / 共{Math.ceil(visible.length/12)}页</span><button disabled={(page+1)*12>=visible.length} onClick={()=>setPage(v=>v+1)}>下一页资料</button></div></>:<p className="research-empty">当前画像尚无这种业务资料。请导入有来源的文件或登记实际资料；不会填入示例交易、计量或金额。</p>}
 </Panel>}
 {(batch.length>0||section==='intake')&&<OperatingBatch items={batch} actor={actor} reason={reason} remove={key=>setBatch(items=>items.filter(i=>i.key!==key))} clear={()=>setBatch([])} saved={id=>{setRevision(v=>v+1);setChosen(id);setSection('intake');setKind('receipt_batch');setConfirmed(false);setShowForm(false);setMessage('整个批次已接收为待核验资料；请继续逐项核对原件、规则和业务条件。');}}/>}
 <div hidden={!showForm}><OperatingImportForm kind={formKind} profile={profile} records={formKind==='profile'?profiles.data?.records||[]:[...records,...batchRecords]} models={models.data?.models||[]} start={start} end={end} actor={actor} reason={reason} saved={saved} chooseKnowledge={()=>navigate('knowledge')} queue={formKind==='profile'||batch.length>=12?undefined:draft=>{if(batch.length>=12){setError('单批最多12份资料，请先接收当前批次');return;}setBatch(items=>[...items,draft as ImportDraft]);setShowForm(false);setMessage('资料已加入本次接入清单，尚未写入；可继续加入下游资料，再整批校验。');}}/></div>
 {section==='tasks'&&profile&&<Panel title="受控业务任务" subtitle="按当前画像和业务期间盘点实际来源、规则与缺口，不生成交易或金额。"><button disabled={!canOperate||!start||!end} onClick={()=>void run('start_workflow',{workflow:{profile_id:profile.id,period_start:start,period_end:end,task_type:'readiness_scan'}})}>运行本期资料盘点任务</button><p className="research-help">核算对账任务在账单与对账页明确选择来源后创建。缺资料时记录等待和缺口，不补示例数值。</p></Panel>}
 {section==='forecast'&&profile&&<Panel title="调用已有模型并保存真实推理结果" subtitle="先核对模型输入；技术规格使用现有模型合同，政策报送规格另行选择。字段、时间、单位不匹配或最终评估封存时拒绝执行。"><div className="research-filters"><label>已核对模型输入<BoundedSelect value={input} onChange={e=>setInput(e.target.value)}><option value="">请选择输入快照</option>{records.filter(r=>r.kind==='model_input'&&r.state==='checked').map(r=><option key={r.id} value={r.id}>{businessText(r.name)} · 第{r.version}版</option>)}</BoundedSelect></label><label>已核准报送规格（可选）<BoundedSelect value={rule} onChange={e=>setRule(e.target.value)}><option value="">仅按现有模型技术规格推理</option>{records.filter(r=>r.kind==='rule'&&r.state==='approved'&&r.tool==='forecast_contract_v1').map(r=><option key={r.id} value={r.id}>{businessText(r.name)} · 第{r.version}版</option>)}</BoundedSelect></label><button disabled={!canOperate||!input} onClick={()=>void run('infer',{input_id:input,rule_id:rule||undefined})}>运行现有模型并保存预测</button></div></Panel>}
 {section==='settlement'&&profile&&<OperatingSettlementForm key={profile.id} profile={profile} records={records} start={start} end={end} busy={!canOperate||!caps?.can_write} calculate={calculation=>void run('calculate',{calculation})} reconcile={(calculation,bill)=>void run('reconcile',{calculation_id:calculation,bill_id:bill})} startWorkflow={(calculation,bill)=>{setSection('tasks');setKind('workflow_task');void run('start_workflow',{workflow:{profile_id:profile.id,period_start:start,period_end:end,task_type:'calculate_and_reconcile',calculation,bill_id:bill||undefined}});}}/>}
 {chosen&&<Status loading={detail.loading} error={detail.error}/>}
 {detail.data&&<OperatingRecordDetail record={detail.data} records={[...records,...(profiles.data?.records||[])]} models={models.data?.models||[]} theme={theme} open={open} act={action=>void run(action)} busy={!canOperate||!caps?.can_review} canActivateRules={caps?.can_activate_business_rules} verified={caps?.identity_verified}/>}
 </div>;
}
