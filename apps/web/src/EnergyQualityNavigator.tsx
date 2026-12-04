import {useEffect, useRef, useState} from 'react';
import {fmt, operationKey, request} from './api';
import {businessError} from './presentation';
import EnergyDialog from './EnergyDialog';
import type {EContext, Module} from './energyTypes';
import './styles/energy-quality-navigation.css';

type Props = {
  ctx:EContext; selected:string; choose:(start:string)=>void; openRaw:(field:string,start:string)=>void;
  openPrediction?:(module:Module,start:string,runId?:string)=>void; changed?:()=>void;
};
type Page<T> = {items:T[]; page:number; pages:number; total:number};
type Count = {key:string; name:string; count:number};
type Cell = {start:string; end:string; source_row:number; field:string; field_name:string; group:string;
  state:string; state_name:string; visible:boolean; value:number|string|null; original:string|number|null;
  unit:string; value_name:string; role_name:string; visibility_reason:string; pv_comparison:number|null;
  note:string; valid_start:string; valid_end:string; dependency_note?:string; dependency_state?:string};
type Task = {module:Module; name:string; run_id:string|null; prediction_count:number; missing_prediction_count:number;
  affected_prediction_count:number; unresolved_feature_count:number; state_name:string};
type Edge = {module:Module; name:string; run_id:string; target_start:string; source_start:string; field_name:string;
  feature_name:string; window_start:string; window_end:string; kind:string; reason:string};
type Issue = {id:string; name:string; start:string; field:string; source_row:number; message:string;
  state_name:string; last_opinion:string|null; opinion_target:{issue_id:string; source_id:string}};
type Reference = {name:string; version?:number; affected_hour_count?:number; reason:string; created_at?:string; state_name?:string};
type Quality = {scope:{source_id:string; day:string; cutoff:string; mode:string; context_key:string; selected_start?:string; field?:string};
  source_mode:string; summary:{row_count:number; field_count:number; cell_count:number; finding_cell_count:number;
  registered_issue_count:number; distribution:Count[]}; issues:Page<Cell>; cells:Page<Cell>;
  registered_issues:Page<Issue>; tasks:Task[]; evidence:Page<Edge>; plans:Page<Reference>; saved_impacts:Page<Reference>};
type Paging = Record<string,string|number>;
type Focus = {start:string; field:string};
const endpoint = '/api/v1/energy/data/quality-navigation';
const labels:Record<string,string> = {missing:'缺值', invalid:'无效数值', zero:'真实零值', negative:'原始负值',
  positive:'正值', text:'时间与标识', not_visible:'截止时不可见'};
const order = ['missing','invalid','negative','zero','positive','not_visible','text'];
const hour = (value:string)=>value.slice(11,16);
const stamp = (value:string)=>value.slice(0,16).replace('T',' ');
function scopeOf(ctx:EContext) {
  return {source_id:ctx.source_id, day:ctx.day, cutoff:ctx.cutoff, mode:ctx.mode, context_key:ctx.context_key,
    ...(ctx.bundle_id?{bundle_id:ctx.bundle_id}:{})};
}

/** Each request keeps its own object and pagination; late responses cannot replace a new scope. */
function useQuality(payload:Record<string,unknown>|null, paging:Paging, revision:number) {
  const key = JSON.stringify({payload,paging});
  const [state,setState] = useState<{key:string; data:Quality|null; error:string; loading:boolean}>(
    {key:'',data:null,error:'',loading:false});
  useEffect(()=>{
    if (!payload) return;
    const fixed = payload;
    let controller:AbortController|undefined, stopped=false;
    async function load() {
      controller?.abort(); controller=new AbortController(); const current=controller;
      setState(s=>({key,data:s.key===key?s.data:null,error:'',loading:true}));
      try {
        const params=new URLSearchParams(Object.entries(paging).map(([k,v])=>[k,String(v)]));
        const data=await request<Quality>(endpoint+'?'+params,{payload:fixed},current.signal);
        const s=data.scope;
        if (s.source_id!==fixed.source_id||s.day!==fixed.day||s.context_key!==fixed.context_key||s.mode!==fixed.mode||
            new Date(s.cutoff).getTime()!==new Date(String(fixed.cutoff)).getTime()||
            (fixed.selected_start&&s.selected_start!==fixed.selected_start)||(fixed.field&&s.field!==fixed.field))
          throw new Error('返回资料与当前范围不一致，请返回原来源和日期重新选择。');
        if (!stopped&&!current.signal.aborted) setState({key,data,error:'',loading:false});
      } catch(e) {
        if (!stopped&&!current.signal.aborted) setState({key,data:null,error:businessError(e),loading:false});
      }
    }
    void load();
    const visible=()=>{if(document.visibilityState==='visible')void load();};
    const timer=window.setInterval(visible,10000);
    document.addEventListener('visibilitychange',visible);
    return ()=>{stopped=true;controller?.abort();window.clearInterval(timer);document.removeEventListener('visibilitychange',visible);};
    // The serialized key contains the entire immutable request.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  },[key,revision]);
  return payload&&state.key===key?state:{key,data:null,error:'',loading:!!payload};
}

function Pager({data,set,label}:{data:Page<unknown>;set:(page:number)=>void;label:string}) {
  return <nav className="eqn-pages" aria-label={label+'翻页'}>
    <span>共 {data.total.toLocaleString()} 项 · 第 {data.page+1} / {data.pages} 页</span>
    <div><button type="button" disabled={data.page===0} onClick={()=>set(data.page-1)}>上一页</button>
      <button type="button" disabled={data.page+1>=data.pages} onClick={()=>set(data.page+1)}>下一页</button></div>
  </nav>;
}
function Reading({error,loading}:{error:string;loading:boolean}) {
  return <>{error&&<p className="eqn-error" role="alert">{error} 请核对当前资料范围；系统会自动再次读取。</p>}
    {loading&&<div className="eqn-loading" role="status">正在核对当前质量记录…</div>}</>;
}
function cellState(cell:Cell) {
  if(cell.state==='negative'&&(cell.group==='price'||cell.group==='spread'))return '负价或价差 · 保留原值';
  if(cell.state==='negative'&&cell.field==='solar_actual_mw')return '负光伏功率 · 需核对';
  return cell.state_name;
}
function cellValue(cell:Cell) {
  if(!cell.visible)return '截止时不可见';
  if(cell.state==='missing')return '缺值';
  if(cell.state==='invalid')return '数值待核验';
  return typeof cell.value==='number'?fmt(cell.value,3):cell.value??'缺值';
}

export default function EnergyQualityNavigator(props:Props) {
  // A changed saved context starts a separate view. Selecting an hour does not reset list pages.
  return <QualityNavigator key={props.ctx.context_key+'|'+(props.ctx.bundle_id||'')} {...props}/>;
}

function QualityNavigator({ctx,selected,choose,openRaw,openPrediction,changed}:Props) {
  const [state,setState]=useState(''),[issuePage,setIssuePage]=useState(0),[cellPage,setCellPage]=useState(0);
  const [view,setView]=useState<'day'|'point'>('point');
  const [issueQuery,setIssueQuery]=useState(''),[cellQuery,setCellQuery]=useState(''),[focus,setFocus]=useState<Focus|null>(null);
  const [revision,setRevision]=useState(0),[moveFocus,setMoveFocus]=useState(0);
  const daily=useQuality(scopeOf(ctx),{page:issuePage,query:issueQuery,cell_page:cellPage,cell_query:cellQuery,
    ...(state?{cell_state:state}:{})},revision);
  const data=daily.data,list=data?(state?data.cells:data.issues):null;
  function select(cell:Cell) {setFocus({start:cell.start,field:cell.field});choose(cell.start);setView('point');setMoveFocus(n=>n+1);}
  function category(value:string) {setState(value);setCellPage(0);setView('day');}
  return <section className="energy-quality-navigator" aria-label="质量问题与预测影响">
    <header className="eqn-heading"><div><h3>质量问题与预测影响</h3><p>{ctx.day} · UTC日 · {ctx.source_name}</p></div>
      <span>{ctx.mode==='strict'?'按严格信息截止':'历史研究核对'}</span></header>
    <Reading error={daily.error} loading={daily.loading&&!data}/>
    {data&&<>
      {data.source_mode==='synthetic'&&<p className="eqn-notice">当前为合成测试资料，不作为真实业务证据。</p>}
      <div className="eqn-distribution-heading"><span>全日 {data.summary.row_count} 个原区间 × {data.summary.field_count} 个字段</span>
        <strong>{data.summary.cell_count.toLocaleString()} 个字段格</strong></div>
      <div className="eqn-distribution" aria-label="当前日质量分布">
        {order.map(key=>{const count=data.summary.distribution.find(x=>x.key===key)?.count||0;
          return <button type="button" key={key} data-state={key} aria-pressed={state===key} onClick={()=>category(key)}>
            <span>{labels[key]}</span><strong>{count.toLocaleString()}</strong>
            <meter min={0} max={Math.max(1,data.summary.cell_count)} value={count} aria-label={labels[key]+'字段格数量'}/>
          </button>;})}
      </div>
      <p className="eqn-hint">点击分布查看对应原值。缺值与零值分别计数；负电价保留，负光伏功率需核对原始口径。</p>
      <nav className="eqn-tabs" aria-label="质量查看范围"><button type="button" aria-current={view==='point'?'page':undefined} onClick={()=>setView('point')}>{hour(selected)||'所选小时'} 原值与影响</button>
        <button type="button" aria-current={view==='day'?'page':undefined} onClick={()=>setView('day')}>全日原值 · {data.summary.finding_cell_count} 个核对项</button></nav>
      <section className="eqn-list" aria-label="当前日原值明细" hidden={view!=='day'}>
        <header className="eqn-list-heading"><div><h4>{state?labels[state]+'原值':'待核对原值'}</h4>
          <p>{state?'按原始状态查看，不代表全部是质量错误。':'缺值、无效数值、负光伏功率及已有登记问题，按原值格去重。'}</p></div>
          {state&&<button type="button" onClick={()=>setState('')}>返回待核对原值</button>}
        </header>
        <label className="eqn-search"><span>{state?'搜索原值':'搜索待核对原值'}</span><input type="search" maxLength={120}
          placeholder="数据名称或UTC小时" value={state?cellQuery:issueQuery}
          onChange={e=>{if(state){setCellQuery(e.target.value);setCellPage(0);}else{setIssueQuery(e.target.value);setIssuePage(0);}}}/></label>
        {list&&<>{list.items.length?<table className="eqn-table"><thead><tr><th>UTC小时</th><th>数据字段</th><th>本版本值</th><th>原值状态</th></tr></thead>
          <tbody>{list.items.map(cell=><tr key={cell.start+cell.field} aria-selected={cell.start===selected&&focus?.field===cell.field}>
            <td data-label="UTC小时">{hour(cell.start)}—{hour(cell.end)}</td>
            <td data-label="数据字段"><button type="button" className="eqn-link" aria-label={'核对'+cell.field_name+' '+hour(cell.start)} onClick={()=>select(cell)}>{cell.field_name}</button><small>原件第 {cell.source_row} 行</small></td>
            <td data-label="本版本值" className="eqn-number">{cellValue(cell)}<small>{cell.visible?cell.unit:''}</small></td>
            <td data-label="原值状态"><span className="eqn-status" data-state={cell.state}>{cellState(cell)}</span></td>
          </tr>)}</tbody></table>:<p className="eqn-empty" role="status">{(state?cellQuery:issueQuery)?'没有匹配项，请调整搜索内容。':state?'当前日没有此类原值。':'当前日没有需核对原值。数据字段数量不计作待办。'}</p>}
          <Pager data={list} set={state?setCellPage:setIssuePage} label={state?'原值明细':'待核对原值'}/></>}
      </section>
    </>}
    <div hidden={view!=='point'}><QualityPoint ctx={ctx} selected={selected} focus={focus} moveFocus={moveFocus} revision={revision}
      openRaw={openRaw} openPrediction={openPrediction} choose={choose}
      changed={()=>{setRevision(n=>n+1);changed?.();}}/></div>
  </section>;
}

function QualityPoint({ctx,selected,focus,moveFocus,revision,openRaw,openPrediction,choose,changed}:
  Props&{focus:Focus|null;moveFocus:number;revision:number}) {
  const pointKey=ctx.context_key+'|'+selected;
  const [autoField,setAutoField]=useState({key:'',field:''}),[tab,setTab]=useState('windows');
  const [edgePage,setEdgePage]=useState(0),[edgeQuery,setEdgeQuery]=useState(''),[registeredPage,setRegisteredPage]=useState(0);
  const [registeredQuery,setRegisteredQuery]=useState(''),[planPage,setPlanPage]=useState(0),[impactPage,setImpactPage]=useState(0);
  const [planQuery,setPlanQuery]=useState(''),[impactQuery,setImpactQuery]=useState('');
  const [opinion,setOpinion]=useState<{issue:Issue;key:string}|null>(null),[message,setMessage]=useState({key:'',text:''});
  const field=focus?.start===selected?focus.field:autoField.key===pointKey?autoField.field:'';
  const valid=ctx.points.some(x=>x.start===selected);
  const report=useQuality(valid?{...scopeOf(ctx),selected_start:selected,...(field?{field}:{})}:null,
    {evidence_page:edgePage,evidence_query:edgeQuery,registered_page:registeredPage,registered_query:registeredQuery,
      plan_page:planPage,impact_page:impactPage,plan_query:planQuery,impact_query:impactQuery},revision);
  const data=report.data,cell=field?data?.cells.items.find(x=>x.field===field&&x.start===selected):undefined;
  const title=useRef<HTMLHeadingElement>(null),lastMove=useRef(0);
  const selectionKey=pointKey+'|'+field,currentKey=useRef(selectionKey);currentKey.current=selectionKey;
  useEffect(()=>{setOpinion(null);},[selectionKey]);
  useEffect(()=>{if(report.error)setOpinion(null);},[report.error]);
  useEffect(()=>{if(!field&&data?.issues.items[0])setAutoField({key:pointKey,field:data.issues.items[0].field});},[data,field,pointKey]);
  useEffect(()=>{if(cell&&moveFocus!==lastMove.current){lastMove.current=moveFocus;title.current?.focus({preventScroll:true});title.current?.scrollIntoView({block:'nearest'});}},[cell,moveFocus]);
  const activeOpinion=data&&!report.error&&opinion?.key===selectionKey?opinion.issue:null;
  return <section className="eqn-point" aria-label="当前原值与影响核对">
    <header className="eqn-list-heading"><div><h4 ref={title} tabIndex={-1}>{valid?hour(selected)+' UTC · '+(cell?.field_name||'当前小时'):'当前小时核对'}</h4>
      <p>原值 → 实际输入窗口 → 固定预测</p></div>
      {cell&&<button type="button" disabled={!cell.visible} title={cell.visible?undefined:'所选截止时不可见，请在已到可见时点的资料范围核对'} onClick={()=>{choose(cell.start);openRaw(cell.field,cell.start);}}>核对同点原值</button>}
    </header>
    {!valid?<p className="eqn-empty">先在当前业务日选择一个小时，再核对对应原值与预测。</p>:<>
      <Reading error={report.error} loading={report.loading&&!data}/>
      {data&&<>
        {message.key===selectionKey&&<p className="eqn-saved" role="status">{message.text}</p>}
        {cell?<><dl className="eqn-values">
          <div><dt>{cell.value_name||'本版本值'}</dt><dd>{cellValue(cell)} <small>{cell.visible?cell.unit:''}</small></dd></div>
          <div><dt>留存原件值</dt><dd>{!cell.visible?'截止时不可见':cell.original===''||cell.original===null?'原件为空':String(cell.original)} <small>{cell.visible?cell.unit:''}</small></dd></div>
          <div><dt>原件定位</dt><dd>第 {cell.source_row} 行<small>{hour(cell.start)}—{hour(cell.end)} UTC · {cell.role_name}</small></dd></div>
          {cell.pv_comparison!==null&&<div><dt>光伏模型比较值</dt><dd>{fmt(cell.pv_comparison,3)} <small>{cell.unit} · 按模型口径截零</small></dd></div>}
        </dl><p className="eqn-hint">{cell.note||cell.visibility_reason}{cell.valid_start!==cell.start?' · 该字段有效窗口为 '+stamp(cell.valid_start)+'—'+stamp(cell.valid_end)+' UTC。':''}</p></>:
          !data.issues.total&&<p className="eqn-empty">所选小时没有需核对原值。可从上方质量分布选择其他原值查看。</p>}
        <section className="eqn-tasks" aria-label="四任务实际依赖核对"><h4>四任务实际依赖</h4>
          <p className="eqn-hint">以下是所选原值触及的同日预测窗口数量；全日缺预测另列，不代表预测数值已改变。</p>
          <ul>{data.tasks.map(task=><li key={task.module}><strong>{task.name}</strong>
            <span>{task.affected_prediction_count?`${task.affected_prediction_count} 个预测小时需核对`:task.run_id?'未证实当前原值影响':'当前版本无保存运行'}</span>
            <small>全日保存 {task.prediction_count} 小时 · 缺 {task.missing_prediction_count} 小时</small>
            {task.unresolved_feature_count>0&&<em>{task.unresolved_feature_count} 项输入依赖尚未核全</em>}</li>)}</ul>
        </section>
        {cell&&<>
          <nav className="eqn-tabs" aria-label="原值核对详情"><button type="button" aria-current={tab==='windows'?'page':undefined} onClick={()=>setTab('windows')}>依赖窗口</button>
            <button type="button" aria-current={tab==='opinions'?'page':undefined} onClick={()=>setTab('opinions')}>已有核对意见</button>
            <button type="button" aria-current={tab==='references'?'page':undefined} onClick={()=>setTab('references')}>已有引用与修正</button></nav>
          {tab==='windows'&&<DependencyWindows data={data} cell={cell} query={edgeQuery} search={q=>{setEdgeQuery(q);setEdgePage(0);}} page={setEdgePage} openPrediction={openPrediction}/>}
          {tab==='opinions'&&<section className="eqn-records" aria-label="已有登记问题与意见"><label className="eqn-search"><span>搜索已有问题</span><input type="search" maxLength={120} placeholder="问题或意见状态" value={registeredQuery} onChange={e=>{setRegisteredQuery(e.target.value);setRegisteredPage(0);}}/></label>
            {!data.registered_issues.total?<p className="eqn-empty">{registeredQuery?'没有匹配的已登记问题。':'该原值尚无已登记的人工问题，目前只读。查看原值不会自动建立问题或审核记录。'}</p>:
              <ul>{data.registered_issues.items.map(issue=><li key={issue.id}><div><strong>{issue.name}</strong><span>{issue.state_name}</span></div><p>{issue.message}</p>
                {issue.last_opinion&&<p>最近意见：{issue.last_opinion}</p>}<button type="button" onClick={()=>setOpinion({issue,key:selectionKey})}>记录核对意见</button></li>)}</ul>}
            <Pager data={data.registered_issues} set={setRegisteredPage} label="已有问题"/></section>}
          {tab==='references'&&<QualityReferences data={data} planPage={setPlanPage} impactPage={setImpactPage}
            planQuery={planQuery} impactQuery={impactQuery} searchPlan={q=>{setPlanQuery(q);setPlanPage(0);}} searchImpact={q=>{setImpactQuery(q);setImpactPage(0);}}/>}
        </>}
      </>}
    </>}
    {activeOpinion&&<EnergyDialog title="记录核对意见" close={()=>setOpinion(null)}><OpinionForm key={activeOpinion.id} issue={activeOpinion}
      day={ctx.day} close={()=>setOpinion(null)} saved={()=>{if(currentKey.current===selectionKey){setOpinion(null);setMessage({key:selectionKey,text:'核对意见已追加保存。原值与历史意见保留。'});changed?.();}}}/></EnergyDialog>}
  </section>;
}

function DependencyWindows({data,cell,query,search,page,openPrediction}:{data:Quality;cell:Cell;query:string;
  search:(q:string)=>void;page:(p:number)=>void;openPrediction?:Props['openPrediction']}) {
  return <section className="eqn-windows" aria-label="实际输入依赖窗口"><label className="eqn-search"><span>搜索依赖窗口</span><input type="search" maxLength={120} placeholder="任务、输入名称或UTC小时" value={query} onChange={e=>search(e.target.value)}/></label>
    {data.evidence.items.length?<table className="eqn-table"><thead><tr><th>实际任务与预测小时</th><th>模型输入</th><th>原值所在窗口 · UTC</th></tr></thead><tbody>
      {data.evidence.items.map((edge,i)=><tr key={edge.run_id+edge.feature_name+edge.target_start+edge.kind+i}>
        <td data-label="任务与预测小时"><strong>{edge.name}</strong><small>{stamp(edge.target_start)} UTC</small>
          {openPrediction&&<button type="button" className="eqn-link" onClick={()=>openPrediction(edge.module,edge.target_start,edge.run_id)}>查看该小时预测</button>}</td>
        <td data-label="模型输入">{edge.feature_name}<small>{edge.kind==='bound_baseline'?'通过同小时绑定的日前基线引用':'已登记模型输入'}</small></td>
        <td data-label="原值窗口">{stamp(edge.window_start)}<br/>至 {stamp(edge.window_end)}<small>包含本原值 {hour(edge.source_start)} UTC</small></td>
      </tr>)}</tbody></table>:<p className="eqn-empty">{query?'没有匹配的依赖窗口，请调整搜索。':cell.dependency_note||'未找到已证实的输入窗口。部分依赖可能尚未核全，不能推定为纯背景。'}</p>}
    <Pager data={data.evidence} set={page} label="依赖窗口"/>
    <p className="eqn-hint">窗口覆盖说明输入依赖；这里没有计算因果贡献或影响比例。</p>
  </section>;
}

function QualityReferences({data,planPage,impactPage,planQuery,impactQuery,searchPlan,searchImpact}:{data:Quality;
  planPage:(p:number)=>void;impactPage:(p:number)=>void;planQuery:string;impactQuery:string;searchPlan:(q:string)=>void;searchImpact:(q:string)=>void}) {
  return <section className="eqn-records" aria-label="已有方案与修正引用">
    <h4>固定方案引用</h4><label className="eqn-search"><span>搜索方案引用</span><input type="search" maxLength={120} placeholder="方案名称" value={planQuery} onChange={e=>searchPlan(e.target.value)}/></label>
    {data.plans.total?<ul>{data.plans.items.map((item,i)=><li key={i}><strong>{item.name}</strong><p>{item.affected_hour_count} 个小时引用上述预测。{item.reason}</p></li>)}</ul>:<p className="eqn-empty">{planQuery?'没有匹配的方案引用。':'当前原值没有已证实的固定方案引用。'}</p>}
    <Pager data={data.plans} set={planPage} label="固定方案引用"/>
    <h4>已有版本变更记录</h4><label className="eqn-search"><span>搜索变更记录</span><input type="search" maxLength={120} placeholder="名称或核对原因" value={impactQuery} onChange={e=>searchImpact(e.target.value)}/></label>
    {data.saved_impacts.total?<ul>{data.saved_impacts.items.map((item,i)=><li key={i}><div><strong>{item.name}</strong><span>{item.created_at?stamp(item.created_at)+' UTC':''}</span></div><p>{item.reason}</p><small>{item.state_name}</small></li>)}</ul>:<p className="eqn-empty">{impactQuery?'没有匹配的变更记录。':'当前范围没有已登记的版本变更影响。未自动生成修正或重算记录。'}</p>}
    <Pager data={data.saved_impacts} set={impactPage} label="版本变更记录"/>
  </section>;
}

function OpinionForm({issue,day,close,saved}:{issue:Issue;day:string;close:()=>void;saved:()=>void}) {
  const [decision,setDecision]=useState(''),[reason,setReason]=useState(''),[busy,setBusy]=useState(false),[error,setError]=useState('');
  const active=useRef(true),form=useRef<HTMLFormElement>(null);
  useEffect(()=>{
    active.current=true;
    const dialog=form.current?.closest('dialog');
    function keepFocus(event:KeyboardEvent) {
      if(event.key!=='Tab'||!dialog)return;
      const controls=Array.from(dialog.querySelectorAll<HTMLElement>('button:not(:disabled),select:not(:disabled),textarea:not(:disabled),input:not(:disabled)')).filter(x=>x.getClientRects().length);
      const first=controls[0],last=controls[controls.length-1];
      if(event.shiftKey&&document.activeElement===first){event.preventDefault();last?.focus();}
      else if(!event.shiftKey&&document.activeElement===last){event.preventDefault();first?.focus();}
    }
    dialog?.addEventListener('keydown',keepFocus);
    return()=>{active.current=false;dialog?.removeEventListener('keydown',keepFocus);};
  },[]);
  async function submit() {
    if(busy||!decision||reason.trim().length<3)return;
    setBusy(true);setError('');
    try {
      await request('/api/v1/energy/data/issues/'+encodeURIComponent(issue.opinion_target.issue_id)+'/opinion',
        {key:operationKey(),payload:{source_id:issue.opinion_target.source_id,decision,reason:reason.trim()}});
      if(active.current)saved();
    } catch(e) {if(active.current)setError(businessError(e));}
    finally {if(active.current)setBusy(false);}
  }
  return <form ref={form} className="eqn-opinion" onSubmit={e=>{e.preventDefault();void submit();}}>
    <p><strong>{day} {hour(issue.start)} UTC · {issue.name}</strong><br/>原件第 {issue.source_row} 行</p>
    <p>{issue.message}</p><p className="eqn-hint">意见追加到这条已登记问题。原值及历史意见保留；本操作不形成修正版本。</p>
    <label>核对结论<select aria-label="核对结论" required value={decision} disabled={busy} onChange={e=>setDecision(e.target.value)}><option value="">请选择结论</option>
      <option value="noted">记录观察意见</option><option value="needs_review">需要进一步复查</option><option value="rejected">不作修正</option></select></label>
    <label>核对依据<textarea aria-label="核对依据" required minLength={3} maxLength={1200} rows={4} value={reason} disabled={busy} onChange={e=>setReason(e.target.value)}/></label>
    {error&&<p className="eqn-error" role="alert">{error}</p>}
    <div className="eqn-opinion-actions"><button type="button" disabled={busy} onClick={close}>取消</button><button className="primary-button" type="submit" disabled={busy||!decision||reason.trim().length<3}>{busy?'正在保存…':'保存核对意见'}</button></div>
  </form>;
}
