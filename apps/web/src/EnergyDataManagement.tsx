import {useState} from 'react';
import {useResource} from './api';
import {Pages} from './EnergyDetail';
import type {EContext} from './energyTypes';
import {businessText} from './presentation';
import './styles/energy-meeting-requirements.css';

type Kind='raw'|'prediction'|'plan'|'review';
type Inventory={source_name:string;day:string;range_start:string;range_end:string;source_rows:number;field_count:number;totals:Record<Kind,number>;items:{name:string;start?:string;end?:string;created_at?:string;observed_until?:string;status:string;detail:string}[];total:number;page:number;pages:number};
const names:Record<Kind,string>={raw:'原始记录',prediction:'预测运行',plan:'方案版本',review:'复盘记录'};
const when=(value:string)=>value.replace('T',' ').slice(0,16)+' UTC';
export default function EnergyDataManagement({ctx,openRaw}:{ctx:Pick<EContext,'source_id'|'day'>;openRaw:(start:string)=>void}){
 const [kind,setKind]=useState<Kind>('raw'),[pages,setPages]=useState<Record<Kind,number>>({raw:0,prediction:0,plan:0,review:0});
 const report=useResource<Inventory>('/api/v1/energy/data/inventory?'+new URLSearchParams({source_id:ctx.source_id,day:ctx.day,kind,page:String(pages[kind])}),0,30000);
 const r=report.data;
 return <section className="energy-data-management" aria-label="历史数据管理"><header className="energy-section-header"><div><h3>历史数据管理</h3><p className="energy-muted">{ctx.day}{r?' · '+businessText(r.source_name):''}</p></div></header>
  <nav className="energy-tabs" aria-label="历史数据类别">{(Object.keys(names) as Kind[]).map(k=><button key={k} aria-current={kind===k?'page':undefined} onClick={()=>setKind(k)}>{names[k]}{r?'（'+r.totals[k]+'）':''}</button>)}</nav>
  {report.error?<p className="energy-error" role="alert">{report.error}</p>:!r?<p role="status">正在读取保存记录…</p>:<>
   <div className="business-inventory-overview"><strong>{r.source_rows.toLocaleString()} 个原始区间 <span>· {r.field_count} 个字段</span></strong><p>资料覆盖 {when(r.range_start)} 至 {when(r.range_end)}</p><span>下列记录属于 {ctx.day}，各类独立翻页。</span></div>
   {r.items.length?<><table><thead><tr><th>记录类别</th><th>区间 / 保存时间</th><th>保存内容</th><th>状态</th></tr></thead><tbody>{r.items.map((row,i)=><tr key={i}><td data-label="记录类别">{row.name}</td><td data-label="区间 / 保存时间">{row.start&&row.end?when(row.start)+'—'+row.end.slice(11,16):row.created_at?when(row.created_at):'—'}</td><td data-label="保存内容">{row.detail}{row.observed_until&&<small className="energy-record-observed">实绩截至 {when(row.observed_until)}</small>}{row.start&&<button type="button" className="energy-text-button" onClick={()=>openRaw(row.start!)}>查看该时段数据</button>}</td><td data-label="状态">{row.status}</td></tr>)}</tbody></table><Pages page={r.page} pages={r.pages} total={r.total} set={page=>setPages(old=>({...old,[kind]:page}))}/></>:<p className="energy-empty" role="status">所选业务日尚无{names[kind]}。已有其他类别记录继续保留。</p>}
   <p className="energy-muted">此处管理已保存资料。历史保存结果与新模型调用分别标记，查看记录不会启动模型、修改方案或执行 RSI。</p>
  </>}
 </section>;
}

