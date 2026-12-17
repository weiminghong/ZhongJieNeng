import {useRef,useState} from 'react';
import {operationKey,request} from './api';
import BusinessSelect from './BusinessSelect';
import {Pages} from './EnergyDetail';
import './styles/energy-trade-groups.css';

type Line={power:number;price:number;spread:number|null;kind:'physical'|'financial'|'green';start:string;end:string;contract:string;old:string;planned:string;change:string;active:string|null;available:string;offer:string|null};
type Group={optimization?:{count:number;viable:number;query:{objective:string}}|null;edition:string;comparison:{worst_minor:number|null;mean_minor:number|null;allocation_fees_minor:number|null;exclusions:string;assumptions:string}|null;id:string;state:string;ops:string[];reason:string|null;revision:number|null;submitted:string|null;submission:string|null;token:string|null;blocked:string|null;rows:Line[]};
export type Schedule={start:string;physical:string;green:string;financial:string;offer:string|null;versions:number[]}[];
type Book={schedule:Schedule;scope:string;edition:string;revision:number;groups:Group[];batches:string[];clock:string;restricted?:false};
export type TradeBook=Book|{restricted:true};
const labels:Record<string,string>={draft:'草案',submitted:'待复核',approved:'已通过',adopted:'已采用',expired:'已失效',rejected:'已驳回',returned:'待补充',withdrawn:'已撤回'};
const actions:Record<string,string>={submit:'送审并预留',adopt:'确认采用本组',withdraw:'撤回送审',approved:'通过',returned:'退回补充',rejected:'驳回'};
const show=(s:string|null)=>s===null?'—':Number(s).toLocaleString('zh-CN',{maximumFractionDigits:6});

function Review({book,g,n,changed,locked}:{book:Book;g:Group;n:number;changed:()=>void;locked:boolean}){
 const [reason,write]=useState(''),[busy,setBusy]=useState(false),[error,fail]=useState(''),[page,setPage]=useState(0);
 const previous=useRef({hash:'',key:''});
 async function submit(op:string){
  const review=['approved','returned','rejected'].includes(op);
  const path='/api/v1/energy/trade/'+encodeURIComponent(book.scope)+'/'+(review?'review':op);
  const payload=review||op==='withdraw'?{submitted:g.submitted,decision:op,expected_revision:g.revision,reason}:
   {edition:g.edition,groups:[g.id],submission:op==='adopt'?g.submission:undefined,token:g.token,reason,confirmed:true};
  const hash=path+JSON.stringify(payload);
  if(hash!==previous.current.hash)previous.current={hash,key:operationKey()};
  setBusy(true);fail('');
  try{await request(path,{key:previous.current.key,payload});changed();}
  catch{fail('本次办理未确认，请核对最新额度、审核状态与权限。');setBusy(false);}
 }
 return <article>
  <header><h3>第 {n} 组 · {labels[g.state]}</h3><span>{g.rows.length} 笔分配 · MWh</span></header>
  {g.rows.slice(page*5,page*5+5).map(x=><dl key={x.contract+x.start}>
   <div><dt>{{physical:'实物合同',financial:'差价合同',green:'绿电权益'}[x.kind]} · UTC</dt><dd>{x.contract} · {x.start.slice(11)}—{x.start.slice(0,10)!==x.end.slice(0,10)?'次日':''}{x.end.slice(11)}</dd></div>
   {([['原安排',x.old],['拟分配',x.planned],['变动',x.change],['当前生效',x.active],['可用余额',x.available],['拟申报',x.offer]] as const).map(([label,v])=><div key={label}><dt>{label}</dt><dd>{show(v)}</dd></div>)}
   <div className="trade-basis"><dt>预测依据</dt><dd>出力 {x.power.toFixed(2)} MW　参考价 {x.price.toFixed(2)} 美元/MWh　实时减日前 {x.spread==null?'—':x.spread.toFixed(2)} 美元/MWh</dd></div>
  </dl>)}
  {g.rows.length>5&&<Pages page={page} pages={Math.ceil(g.rows.length/5)} set={setPage} total={g.rows.length}/>}
  {g.comparison?.worst_minor!=null&&g.comparison.mean_minor!=null&&<div>
   合同调整差额 · 最差情景 {(g.comparison.worst_minor/100).toFixed(2)} 美元　情景平均 {(g.comparison.mean_minor/100).toFixed(2)} 美元
   <div>{g.comparison.assumptions}。{g.comparison.exclusions}</div>
  </div>}
  {g.optimization&&<p>按{g.optimization.query.objective==='mean_then_worst'?'平均差额':'最差情景'}优先选出，{g.optimization.count} 个组合中有 {g.optimization.viable} 个可行。</p>}
  {g.reason&&<div>上次意见　{g.reason}</div>}
  {g.blocked&&<div role="status">{g.blocked}</div>}
  {g.ops.length>0&&<footer>
   <label>办理意见<input maxLength={2000} value={reason} onChange={e=>write(e.target.value)} disabled={busy||locked}/></label>
   {g.ops.map(op=><button type="button" key={op} className={['submit','approved','adopt'].includes(op)?'primary-button':''} disabled={busy||locked||!reason.trim()} onClick={()=>void submit(op)}>{actions[op]}</button>)}
  </footer>}
  {error&&<div className="energy-error" role="alert">{error}</div>}
 </article>;
}

export default function EnergyTradeGroups({book,changed,locked}:{book:TradeBook;changed:()=>void;locked:boolean}){
 const [page,setPage]=useState(0),[batch,setBatch]=useState(''),[offset,move]=useState(0);
 if(book.restricted)return <div role="status">本版已分组，当前账号没有该交易单元的查看权限。</div>;
 const link=book.batches.includes(batch)?batch:book.batches[book.batches.length-1];
 const orders=book.schedule;
 return <section className="energy-trade-groups" aria-label="分组采用">
  <header><h2>合同分配 · 隔离演练</h2><span>第 {book.revision} 版　业务时钟 {book.clock} UTC</span></header>
  {orders.length>0&&<div>
   <div className="desk-line desk-positions desk-head"><span>交付时段 UTC</span><span>实物安排</span><span>差价合同</span><span>绿电权益</span><span>拟报现货</span><span>采用版本</span></div>
   {orders.slice(offset*5,offset*5+5).map(r=><div className="desk-line desk-positions" key={r.start}>
    <strong>{r.start.slice(11)} <small> · MWh</small></strong>
    {([['实物安排',r.physical],['差价合同',r.financial],['绿电权益',r.green],['拟报现货',r.offer]] as const).map(([k,v])=><span key={k} data-label={k}>{v===null?'未报量':show(v)}</span>)}
    <span data-label="采用版本">第 {r.versions.join('、')} 版</span></div>)}
   {orders.length>5&&<Pages page={offset} pages={Math.ceil(orders.length/5)} set={move} total={orders.length}/>}
  </div>}
  {book.groups.slice(page*5,page*5+5).map((g,i)=><Review key={[g.id,g.state,g.revision,g.token].join(':')} book={book} g={g} n={page*5+i+1} changed={changed} locked={locked}/>)}
  {book.groups.length>5&&<Pages page={page} pages={Math.ceil(book.groups.length/5)} set={setPage} total={book.groups.length}/>}
  {link&&<footer className="desk-export"><BusinessSelect aria-label="采用批次" value={link} onChange={e=>setBatch(e.target.value)}>{book.batches.map((id,i)=><option key={id} value={id}>第 {i+1} 批采用</option>)}</BusinessSelect>
   <a href={'/api/v1/energy/trade/'+encodeURIComponent(book.scope)+'/batches/'+encodeURIComponent(link)} download>导出采用明细</a></footer>}
 </section>;
}
