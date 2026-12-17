import {useState,useRef} from 'react';
import type {FormEvent} from 'react';
import {operationKey,request} from './api';
import {Pages} from './EnergyDetail';
import BusinessSelect from './BusinessSelect';
import './styles/energy-trade-groups.css';

type Ref={id:string;name:string};
type Line=Ref&{slot:string;kind:string;qty:string|null;price:string|null;amount:number|null};
type Period={start:string;end:string;price:string};
type Doc=Ref&{kind:string;lines:Line[];pending:boolean;replaced:boolean;state:string|null;contract?:{start:string;end:string;cap:string;resource:string;terms?:{price?:string;periods?:Period[]}}};
type Sum=Ref&{bill:number;current:boolean;unpaid:number|null;paid:number|null;spot:string;submitted:string;traded:string;delivery:string;unfilled:string;deviation:string;deals:{order:string|null;receipt:string|null;price:string;qty:string}[];state:string|null;slot:string;amount:number;difference:number;orders:number};
export type Sheet={schedule:import("./EnergyTradeGroups").Schedule;plan:string;revision:number;scope:string;clock:string;ops:string[];documents:Doc[];lines:Line[];
 slots:{id:string;start:string;editable:boolean;ended:boolean}[];
 effects:{id:string;slot:string;qty:string;pool:string}[];
 allocations:(Ref&{slot:string;line:string;kind:string;effect:string;remaining:string})[];
 payments:(Ref&{bill:string;payment:string;original:number;remaining:number})[];
 pools:(Ref&{contract:{start:string;end:string;cap_mwh:string;terms?:{price?:string;periods?:Period[]}|null};issuer:string;number:string;statements:{month:string;count?:number;partial?:number;expected?:number;amount?:number;monthly?:boolean;issue?:string}[];kind:string;rev:number;held:string;committed:string;fulfilled:string;available:string})[];
 calculations:Sum[]};
type Result={amounts_wh:number[];charge_minor:number;scenarios_minor:number[];worst_minor:number};
type Answer={alternatives:Result[];viable:number;original_wh:number[];count:number;rejected:{fee:number;balance:number;hour:number};proposal:{amounts_wh:number[];worst_minor:number;charge_minor:number;scenarios_minor:number[]}|null;fingerprint:string;missing_fee_example:{gross_minor:number[]}|null};
type Job=(op:string,payload:object)=>Promise<Answer|null>;
const kinds:Record<string,string>={contract:'合同',submission:'申报',accepted:'受理',rejected:'拒单',trade:'成交',cancel:'撤余',meter:'计量',delivery:'实物交付',green:'绿电交付',bill:'账单',payment:'收付'};
const resources:Record<string,string>={physical:'实物合同',financial:'差价合同',green:'绿电权益'};
const money=(n:number)=>(n/100).toFixed(2);
// An equally weighted pair can have a half-cent mean. Retain it for ranking.
const average=(values:number[])=>{const sum=values[0]+values[1];return (sum/200).toFixed(sum%2===0?2:3);};
const fmt=(x:string)=>Number(x).toLocaleString('zh-CN',{maximumFractionDigits:6});
const hour=(s:Sheet,id:string)=>s.slots.find(t=>t.id===id)?.start.slice(11)||'未记录';
function Pick({title,name,list,value,set}:{title:string;name:string;list:Ref[];value?:string;set?:(s:string)=>void}){
 return <label>{title}<BusinessSelect required aria-label={title} name={name} value={value} onChange={e=>set?.(e.target.value)}>
  <option value="">{list.length?'请选择':'暂无可选记录'}</option>{list.map(x=><option key={x.id} value={x.id}>{x.name}</option>)}
 </BusinessSelect></label>;
}
function Field({title,name,time=false,optional=false}:{title:string;name:string;time?:boolean;optional?:boolean}){
 if(time)return <label>{title}<input aria-label={title} type="datetime-local" name={name} required/></label>;
 return <label>{title}<input aria-label={title} name={name} type="text" required={!optional} maxLength={180}/></label>;
}
function read(e:FormEvent<HTMLFormElement>){
 e.preventDefault();
 const form=new FormData(e.currentTarget);
 return (key:string)=>String(form.get(key)??'').trim();
}
const blank={pool:'',slot:'',qty:'',cap:'',offer:'',price:'',steps:''};
export function Distribution({s,job,search=false}:{s:Sheet;job:Job;search?:boolean}){
 const [rows,edit]=useState([blank]),[objective,mode]=useState('worst_then_mean'),[answer,setAnswer]=useState<Answer|null>(null);
 const [waiting,setWaiting]=useState(false),[invalid,explain]=useState('');
 const options=s.slots.filter(t=>t.editable).map(t=>({id:t.id,name:t.start.slice(11)+' UTC'}));
 function change(i:number,key:keyof typeof blank,v:string){explain('');edit(rows.map((x,n)=>i===n?{...x,[key]:v}:x));setAnswer(null);}
 const query={plan_id:s.plan,objective,rows:rows.map(x=>({slot:x.slot,pool:x.pool,levels:!x.qty.trim()?'auto':x.qty.split(/[,，]/).map(y=>y.trim()),cap_mwh:x.cap}))};
 async function save(e:FormEvent<HTMLFormElement>){
  const get=read(e);
  if(waiting)return;
  if(!search&&rows.some(x=>x.steps&&x.steps.split(/[,，]/).length!==x.price.split(/[,，]/).length)){
   explain('请逐段填写对应的电量和报价。');return;
  }
  setWaiting(true);
  try{
   if(search&&!answer){setAnswer(await job('optimize',query));return;}
   if(search&&!answer?.proposal)return;
   const group=rows.map((x,i)=>({slot:x.slot,pool:x.pool,quantity_mwh:search?(answer!.proposal!.amounts_wh[i]/1e6).toFixed(6):x.qty,
    ...(!search&&(x.offer||x.price)?{offer:{currency:'USD',quantity_mwh:x.offer,bands:x.steps?x.steps.split(/[,，]/).map((q,k)=>({quantity_mwh:q.trim(),price:x.price.split(/[,，]/)[k]?.trim()})):[{quantity_mwh:x.offer,price:x.price}]}}:{})}));
   await job('draft',{plan_id:s.plan,expected_revision:s.revision,groups:[group],reason:get('reason'),
    ...(search?{optimization:query,fingerprint:answer!.fingerprint}:{})});
  }finally{setWaiting(false);}
 }
 if(!options.length)return <p>当前没有可调整的未来时段。</p>;
 return <form onSubmit={save}><fieldset disabled={waiting}>
  {search&&<header className="desk-method"><strong>合同替代现货 · 联合试算</strong>
   <label>比较目标<select aria-label="比较目标" value={objective} onChange={e=>{mode(e.target.value);setAnswer(null);}}>
   <option value="worst_then_mean">最差情景优先</option><option value="mean_then_worst">平均差额优先</option></select></label></header>}
  {rows.map((x,i)=><div className="trade-fields" key={i}>
   <Pick title="合同" name="pool" list={s.pools.filter(p=>!search||p.kind==='physical')} value={x.pool} set={v=>{explain('');setAnswer(null);edit(rows.map((r,n)=>i===n?{...r,pool:v,offer:'',price:'',steps:''}:r));}}/>
   <Pick title="调整时段" name="slot" list={options} value={x.slot} set={v=>change(i,'slot',v)}/>
   <label>{search?'候选量 MWh（逗号分隔）':'分配量 MWh'}<input required={!search} placeholder={search?'留空自动生成候选量':undefined} value={x.qty} onChange={e=>change(i,'qty',e.target.value)}/></label>
   {search?<label>该时段实物上限 MWh<input required value={x.cap} onChange={e=>change(i,'cap',e.target.value)}/></label>:
    s.pools.find(p=>p.id===x.pool)?.kind==='physical'&&<>
     <label>另报电量 MWh<input required={!!x.price||!!x.steps} value={x.offer} onChange={e=>change(i,'offer',e.target.value)}/></label>
     <label>分段电量 MWh（单段可空）<input placeholder="多段用逗号分隔" value={x.steps} onChange={e=>change(i,'steps',e.target.value)}/></label>
     <label>各段报价 美元/MWh<input required={!!x.offer||!!x.steps} value={x.price} onChange={e=>change(i,'price',e.target.value)}/></label></>}
   {rows.length>1&&<button type="button" onClick={()=>{edit(rows.filter((_,n)=>n!==i));setAnswer(null);}}>移除此项</button>}
  </div>)}
  {rows.length<24&&<button type="button" onClick={()=>{edit([...rows,blank]);setAnswer(null);}}>添加同组时段</button>}
  {invalid&&<span role="alert">{invalid}</span>}
  {answer&&<section aria-label="策略比较" className="desk-trial">
    <header><strong role="status">共 {answer.count} 种组合，{answer.viable} 种可行</strong>
    <span>超余额 {answer.rejected.balance}　超时段上限 {answer.rejected.hour}　缺费率 {answer.rejected.fee}</span></header>
    <p>按所选时段顺序对比，原安排 {answer.original_wh.map(x=>fmt(String(x/1e6))).join('、')} MWh。金额单位为美元，差额已扣分配费。</p>
    {answer.alternatives.length>0&&<div className="desk-line desk-ranking desk-head"><span>顺位</span><span>分配量 MWh</span><span>分配费</span><span>模型价差额</span><span>方案价差额</span><span>最差情景</span><span>平均差额</span></div>}
    {answer.alternatives.map((v,i)=><div className="desk-line desk-ranking" key={i} data-selected={i===0&&!!answer.proposal}>
     <strong>{i===0&&answer.proposal?'建议采用':'第 '+(i+1)+' 位'}</strong>
     <span data-label="分配量">{v.amounts_wh.map(q=>fmt(String(q/1e6))).join('、')}</span>
     <span data-label="分配费">{money(v.charge_minor)}</span>
     {v.scenarios_minor.map((x,j)=><span key={j} data-label={j?'方案价差额':'模型价差额'}>{money(x)}</span>)}
     <span data-label="最差情景" data-priority={objective==='worst_then_mean'}>{money(v.worst_minor)}</span>
     <span data-label="平均差额" data-priority={objective==='mean_then_worst'}>{average(v.scenarios_minor)}</span></div>)}
    <p>{answer.proposal?(objective==='worst_then_mean'?'优先保障两个价格情景中较低的差额。':'按两个价格情景的等权平均差额排序。')+'仅比较替代差额，原报价随安排保留。':
     answer.missing_fee_example?'缺少分配费依据，暂停排序。':!answer.viable?'没有满足全部约束的组合。':'没有优于原安排的组合。'}</p>
   </section>}
  {(!search||answer?.proposal)&&<Field name="reason" title="调整理由"/>}
  <footer><button className="primary-button" disabled={search&&!!answer&&!answer.proposal}>{search&&!answer?'比较组合':'另存联合草案'}</button>
   <button type="reset" onClick={()=>{explain('');edit([blank]);setAnswer(null);}}>撤销未保存修改</button></footer>
 </fieldset></form>;
}

function Entry({s,contracts,job}:{s:Sheet;contracts:boolean;job:Job}){
 const [kind,choose]=useState(contracts?'contract':''),[slot,pick]=useState(''),[periods,count]=useState(1);
 const amounts=['bill','payment'].includes(kind),priced=['submission','meter','trade'].includes(kind);
 const parent:Record<string,string>={trade:'accepted',cancel:'accepted',accepted:'submission',rejected:'submission'};
 function send(e:FormEvent<HTMLFormElement>){
  const v=read(e);
  const base={kind,issuer:v('issuer'),number:v('number'),revision:Number(v('revision')),reason:v('reason')};
  if(contracts){
   const list=Array.from({length:periods},(_,i)=>({start:v('start'+i)+'Z',end:v('end'+i)+'Z',price:v('rate'+i)}));
   const resource=v('resource');
   void job('register',{...base,resource,cap_mwh:v('qty'),start:list[0].start,end:list[periods-1].end,
    terms:{currency:'USD',type:resource==='financial'?'difference':'fixed',rounding:v('round'),periods:list,
    ...(v('fee')?{allocation_fee_per_mwh:v('fee')}:{})}});
  }else void job('register',{...base,lines:[{slot,...(amounts?{amount:v('amount'),currency:'USD'}:{quantity_mwh:v('qty')}),
   ...(priced?{currency:'USD',price:v('price')}:{}),...(parent[kind]?{parent:v('parent')}:{})}]});
 }
 return <form onSubmit={send}><div className="trade-fields">
  {!contracts&&<Pick title="单据" name="kind" list={Object.keys(kinds).filter(k=>k!=='contract').map(id=>({id,name:kinds[id]}))} value={kind} set={choose}/>}
  <Field name="issuer" title="出具方"/><Field name="number" title="原件编号"/><Field name="revision" title="修订号"/>
  {contracts?<><Pick title="权益类别" name="resource" list={Object.entries(resources).map(([id,name])=>({id,name}))}/>
    <Pick title="舍入依据" name="round" list={[{id:'line_half_up',name:'逐行四舍五入'},{id:'month_half_up',name:'按月汇总后四舍五入'}]}/>
    <Field name="fee" title="分配费 美元/MWh" optional/></>:<>
    <Pick title="交付时段 UTC" name="slot" list={s.slots.map(t=>({id:t.id,name:t.start}))} value={slot} set={pick}/>
    {parent[kind]&&<Pick key={kind+slot} title="上游单据" name="parent" list={s.lines.filter(l=>l.kind===parent[kind]&&l.slot===slot)}/>}
    {priced&&<Field title="单价 美元/MWh" name="price"/>}</>}
   {amounts?<Field title="原件金额 美元" name="amount"/>:<Field title={contracts?'总额度 MWh':'电量 MWh'} name="qty"/>}
  </div>
  {contracts&&<>{Array.from({length:periods},(_,i)=><div className="trade-fields" key={i}>
    <Field title="生效 UTC" name={'start'+i} time/><Field title="截止 UTC" name={'end'+i} time/><Field title="单价 美元/MWh" name={'rate'+i}/>
  </div>)}<footer><button type="button" onClick={()=>count(periods+1)}>增加计价期间</button>
   {periods>1&&<button type="button" onClick={()=>count(periods-1)}>移除末段</button>}</footer></>}
  <footer><Field title="登记依据" name="reason"/><button className="primary-button">登记原件</button></footer>
 </form>;
}
function Execute({s,job,op}:{s:Sheet;job:Job;op:string}){
 const [slot,pick]=useState(''),[line,select]=useState('');
 const rows=s.lines.filter(x=>x.slot===slot),proof=rows.find(x=>x.id===line);
 const refs=(k:string)=>rows.filter(x=>x.kind===k);
 function save(e:FormEvent<HTMLFormElement>){
  const v=read(e),reason=v('reason');
  if(op==='unassign'){
   const prior=s.allocations.find(x=>x.id===v('link'));
   if(prior)void job('allocate',{reason,kind:prior.kind,line:prior.line,effect:prior.effect,quantity_mwh:v('q'),reversal_of:prior.id});
  }
  if(op==='allocate')void job(op,{reason,line,kind:proof?.kind,effect:v('effect'),quantity_mwh:v('q')});
  if(op==='opening')void job(op,{reason,line,pool:v('pool')});
  if(op==='reverse'){
   const prior=s.payments.find(x=>x.id===v('link'));
   if(prior)void job('payment',{reason,bill:prior.bill,payment:prior.payment,amount:v('q'),reversal_of:prior.id});
  }
  if(op==='payment')void job(op,{reason,bill:v('bill'),payment:v('payment'),amount:v('q')});
  if(op==='close')void job(op,{reason,calc:v('calc'),corrected:v('corrected')});
  if(op==='reconcile')void job(op,{reason,bill:v('bill'),basis:'spot_separate_usd_half_up',meter_includes_contract:true,
   ...Object.fromEntries(['submission','meter','trade'].map(k=>[k,refs(k).map(l=>l.id)]))});
 }
 return <form onSubmit={save}><Pick title="交付时段 UTC" name="slot" list={s.slots.map(t=>({id:t.id,name:t.start}))} value={slot} set={v=>{pick(v);select('');}}/>
 <div className="trade-fields" key={slot}>
  {['allocate','opening'].includes(op)&&<Pick title="分摊凭证" name="line" list={rows.filter(l=>op==='opening'?l.kind==='delivery':!['bill','payment'].includes(l.kind)).map(l=>({...l,name:kinds[l.kind]+' · '+l.name+' · '+l.qty+' MWh'}))} value={line} set={select}/>}
  {op==='opening'&&<Pick title="期初合同" name="pool" list={s.pools.filter(p=>p.kind==='physical')}/>}
  {op==='allocate'&&<><Pick title="生效安排" name="effect" list={s.effects.filter(x=>x.slot===slot).map(x=>({id:x.id,name:s.pools.find(p=>p.id===x.pool)?.name+' · '+x.qty+' MWh'}))}/><Field name="q" title="分摊量 MWh"/></>}
  {['payment','reconcile'].includes(op)&&<Pick title="账单" name="bill" list={refs('bill')}/>}
  {op==='unassign'&&<><Pick title="原分摊记录" name="link" list={s.allocations.filter(x=>x.slot===slot&&x.remaining!=='0').map(x=>({...x,name:kinds[x.kind]+' · '+x.name+' · '+x.remaining+' MWh'}))}/><Field title="冲正电量 MWh" name="q"/></>}
  {op==='reverse'&&<><Pick title="原核销记录" name="link" list={s.payments.filter(x=>x.remaining&&rows.some(l=>l.id===x.bill)).map(x=>({...x,name:x.name+' · '+money(x.remaining)+' 美元'}))}/><Field title="冲回金额 美元" name="q"/></>}
  {op==='payment'&&<><Pick title="收付凭证" name="payment" list={refs('payment')}/><Field title="本次核销 美元" name="q"/></>}
  {op==='close'&&<><Pick title="原差异" name="calc" list={s.calculations.filter(x=>x.slot===slot&&x.state==='open')}/><Pick title="更正依据" name="corrected" list={s.calculations.filter(x=>x.slot===slot&&x.difference===0)}/></>}
 </div>
 {op==='reconcile'&&<label><input type="checkbox" required/>计量含实物交付，按本时段全部 {refs('submission').length} 笔申报、{refs('trade').length} 笔成交和 {refs('meter').length} 笔计量核算现货美元分项</label>}
 <footer><Field name="reason" title="办理依据"/><button className="primary-button">确认{actions[op]}</button></footer>
 </form>;
}
const actions:Record<string,string>={register:'登记原件',optimize:'策略寻优',draft:'调整分配',opening:'期初结转',allocate:'分摊凭证',unassign:'冲正分摊',reconcile:'核算现货',payment:'收付核销',reverse:'冲回核销',close:'差异销项'};
function List<T>({items,show}:{items:T[];show:(x:T)=>React.ReactNode}){
 const [p,set]=useState(0);
 const pages=Math.ceil(items.length/5),page=Math.min(p,Math.max(0,pages-1));
 return <>{items.slice(page*5,page*5+5).map(show)}{pages>1&&<Pages page={page} pages={pages} set={set} total={items.length}/>}</>;
}
export function TradePanel({s,contracts,records,changed}:{s:Sheet;contracts:boolean;records:boolean;changed:()=>void}){
 const [busy,lock]=useState(false),[error,fail]=useState(''),[op,choose]=useState(''),[message,notice]=useState('');
 const last=useRef({signature:'',key:''});
 const cmds=(records?['register']:contracts?['optimize','draft','opening']:['allocate','unassign','reconcile','close','payment','reverse']).filter(x=>(x==='optimize'||x==='draft')?s.ops.includes('draft')&&s.slots.some(t=>t.editable):x==='unassign'?s.ops.includes('allocate')&&s.allocations.some(a=>a.remaining!=='0'):x==='reverse'?s.ops.includes('payment')&&s.payments.some(p=>p.remaining):s.ops.includes(x));
 const job:Job=async(action,payload)=>{
  if(busy)return null;
  const signature=JSON.stringify([action,payload]);
  if(signature!==last.current.signature)last.current={signature,key:operationKey()};
  lock(true);fail('');notice('');
  try{
   const result=await request<Answer>('/api/v1/energy/trade/'+encodeURIComponent(s.scope)+'/'+action,{key:last.current.key,payload});
   if(action!=='optimize'){choose('');notice('已保存本次'+(actions[action]||'复核')+'记录。');changed();}
   return result;
  }catch(e){fail((e as Error).message);return null;}finally{lock(false);}
 };
 const docs=s.documents.filter(d=>(d.kind==='contract')===contracts);
 return <section className="energy-trade-groups mq-paper" aria-label="分组台账">
  <header><strong>隔离演练 · {s.clock} UTC</strong><footer>{cmds.map(x=><button key={x} className={x==='optimize'&&!op?'primary-button':undefined} disabled={busy} onClick={()=>{choose(op===x?'':x);fail('');notice('');}}>{op===x?'取消':actions[x]}</button>)}</footer></header>
  {error&&<p role="alert" className="energy-error">{error}</p>}{message&&<p role="status">{message}</p>}
  {op&&<fieldset key={op} disabled={busy}>{op==='register'?<Entry s={s} contracts={contracts} job={job}/>:(op==='draft'||op==='optimize')?<Distribution search={op==='optimize'} s={s} job={job}/>:<Execute s={s} op={op} job={job}/>}</fieldset>}
  {records?docs.length?<List items={docs} show={d=><article key={d.id}>
   <header><strong>{kinds[d.kind]} · {d.name}</strong><span>{d.replaced?'已更正':d.state==='approved'?'已复核':d.state==='rejected'?'未通过':'待复核'}</span></header>
   {d.contract&&<div>{resources[d.contract.resource]}　{d.contract.cap} MWh　{d.contract.start.slice(0,16).replace('T',' ')} 至 {d.contract.end.slice(0,16).replace('T',' ')} UTC　{d.contract.terms?.price!=null?d.contract.terms.price+' 美元/MWh':''}</div>}
   {d.contract?.terms?.periods&&<List items={d.contract.terms.periods} show={p=><div key={p.start}>{p.start.slice(0,16).replace('T',' ')} 至 {p.end.slice(0,16).replace('T',' ')} UTC　{p.price} 美元/MWh</div>}/>}
   <List items={d.lines} show={l=><div key={l.id}>{hour(s,l.slot)} UTC　{l.amount!=null?money(l.amount)+' 美元':l.qty+' MWh'}　{l.price!=null&&l.price+' 美元/MWh'}</div>}/>
   {d.pending&&s.ops.includes('verify')&&<form onSubmit={e=>{const v=read(e);void job('verify',{revision:d.id,decision:v('decision'),reason:v('reason')});}}>
    <footer><Pick title="复核结论" name="decision" list={[{id:'approved',name:'通过'},{id:'rejected',name:'驳回'}]}/><Field name="reason" title="复核意见"/><button disabled={busy}>提交复核</button></footer></form>}
  </article>}/>:<p>本单元还没有登记原件。</p>:contracts?
    <Portfolio s={s}/>:<Reconciliation s={s}/>}
  {!contracts&&!records&&s.payments.length>0&&<List items={s.payments} show={x=><article key={x.id}><strong>{x.name}</strong><div>已核销 {money(x.remaining)} 美元{x.original!==x.remaining&&'　已冲回 '+money(x.original-x.remaining)+' 美元'}</div></article>}/>}
 </section>;
}

function Portfolio({s}:{s:Sheet}){
 if(!s.pools.length)return <p>暂无已复核合同。</p>;
 return <div className="desk-book"><List items={s.pools} show={p=>{
  const c=p.contract,limit=Number(c.cap_mwh),done=Number(p.fulfilled),financial=p.kind==='financial';
  const fields=financial
   ?[['名义电量',c.cap_mwh],['已分配',p.committed],['在审占用',p.held],['可用余额',p.available]]
   :[['签约电量',c.cap_mwh],['已履约',p.fulfilled],['待履约',p.committed],['在审占用',p.held],['可用余额',p.available]];
  const rate=c.terms?.periods?c.terms.periods.length+' 段计价':c.terms?.price!=null?fmt(c.terms.price)+' 美元/MWh':'待补计价条款';
  return <article key={p.id}>
   <header><strong>{resources[p.kind]}　{p.number}</strong><span>{p.issuer}　·　第 {p.rev} 版</span></header>
   <div className="desk-caption">{c.start.slice(0,16).replace('T',' ')} 至 {c.end.slice(0,16).replace('T',' ')} UTC　·　{rate}</div>
   <div className="desk-values" data-financial={financial}>{fields.map(([label,x])=><div key={label}><span>{label}</span><strong>{fmt(x)} <small>MWh</small></strong></div>)}</div>
   {!financial&&limit>0&&<div className="desk-progress"><progress max={limit} value={done} aria-label="合同履约率"/><span>已履约 {(100*done/limit).toFixed(1)}%</span></div>}
   <List items={p.statements} show={m=><div key={m.month} className="desk-note">{m.month}　{financial?'差价计价 · ':''}{m.issue?(m.partial!=null?'已核 '+m.count+' / '+m.expected+' 段，分项 '+money(m.partial)+' 美元。':'')+m.issue:(m.count+' 个时段 · '+(m.monthly?'汇总舍入':'逐行舍入')+' · '+money(m.amount!)+' 美元')}</div>}/>
  </article>
 }}/></div>;
}

function Reconciliation({s}:{s:Sheet}){
 if(!s.calculations.length)return <p>本单元还没有核算记录。</p>;
 return <List items={s.calculations} show={x=><article key={x.id}>
  <header><strong>{hour(s,x.slot)} UTC　{x.name}</strong><span>{x.state==='open'?'差异待核实':x.state==='closed'?'差异已销项':'账单已对平'}　{!x.current?'旧版':x.unpaid===0?'已核销':x.unpaid!>0?'待收款':'待付款'}</span></header>
  {x.current&&<div className="desk-values">{[['申报',x.submitted],['成交',x.traded],['实物交付',x.delivery],['现货实交',x.spot],['交付偏差',x.deviation]].map(([k,v])=><div key={k}><span>{k}</span><strong>{fmt(v)} <small>MWh</small></strong></div>)}</div>}
  {x.current&&<List items={x.deals} show={d=><div key={d.receipt??d.order} className="desk-line desk-deal"><span>{d.order??'旧申报'}</span><span>{d.receipt??'旧成交回执'}</span><strong>{fmt(d.qty)} MWh × {fmt(d.price)} 美元/MWh</strong></div>}/>}
  <div className="desk-values desk-money">{([['现货核算',x.amount],['账单',x.bill],['账单差异',x.difference],['已核销',x.paid],[(x.unpaid??0)<0?'未付':'未收',x.unpaid==null?null:Math.abs(x.unpaid)]] as const).map(([k,v])=>v!=null&&<div key={k}><span>{k} · 美元</span><strong>{money(v)}</strong></div>)}</div>
 </article>}/>;
}
