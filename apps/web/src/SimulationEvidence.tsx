import PriceConsistency from './PriceConsistency';
import type {PriceComparison} from './simulationTypes';
import {useEffect,useState} from 'react';
import {fmt,stamp,useResource} from './api';
import {Status} from './components';
import BusinessTable from './BusinessTable';
import BusinessSelect from './BusinessSelect';
import SimulationDialog from './SimulationDialog';
import EvidenceOriginalDialog from './EvidenceOriginalDialog';
import type {BusinessEvidence} from './simulationTypes';
import type {EvidenceItem} from './evidenceTypes';

type CompositionRow={time?:string;start_at?:string;[key:string]:string|number|null|undefined};
type Components={comparison?:PriceComparison|null;title:string;source:string;cutoff_at:string;rows:CompositionRow[];calendar_rows:{trading_date:string;start_at:string;pv_actual:number|null;rt_price:number|null}[]};
export default function SimulationEvidence({items,planId,compact=false,showExperience=true,initialKind='numbers',hideFilters=false}:{items:BusinessEvidence[];planId:string;compact?:boolean;showExperience?:boolean;initialKind?:string;hideFilters?:boolean}){
 const [comparisonHour,setComparisonHour]=useState(12);
 const [kind,setKind]=useState(initialKind),[page,setPage]=useState(0),[selected,setSelected]=useState<BusinessEvidence|null>(null),[original,setOriginal]=useState<EvidenceItem|null>(null);
 const kinds:Record<string,string[]>={numbers:['prediction','statistic'],clause:['clause'],rule:['rule_check'],experience:['experience']};
 const matches=items.filter(e=>kinds[kind].includes(e.kind));const current=Math.min(page,Math.max(0,Math.ceil(matches.length/5)-1));
 useEffect(()=>{setPage(0);setSelected(null);},[kind,planId]);
 const state=useResource<Components>(selected?'/api/v1/simulation/plans/'+encodeURIComponent(planId)+'/evidence/'+encodeURIComponent(selected.id)+'/components':null,0);
 return <section className={compact?'simulation-object-evidence compact':'simulation-object-evidence'} aria-label="保存对象证据">{!hideFilters&&<nav className="simulation-detail-tabs" aria-label="证据类型">{[['numbers','数值'],['clause','原文'],['rule','检查'],...(showExperience?[['experience','经验']]:[])].map(([id,name])=><button key={id} aria-pressed={kind===id} onClick={()=>setKind(id)}>{name}</button>)}</nav>}
  {matches.slice(current*5,(current+1)*5).map(e=><article key={e.id}><h4>{e.title}</h4>{e.category&&<small>{e.category}</small>}{e.result&&<strong>{e.result}</strong>}{e.reason&&<p>{e.reason}</p>}{e.metrics.length>0&&<dl>{e.metrics.map((m,i)=><div key={i}><dt>{m.name}</dt><dd>{fmt(m.value,['个','小时','点','日'].includes(m.unit)?0:2)} {m.unit}</dd></div>)}</dl>}{e.text&&<p>{e.text}</p>}{e.known_at&&<small>记录于 {stamp(e.known_at)}</small>}{e.kind==='statistic'&&<button className="simulation-text-button" onClick={()=>setSelected(e)}>统计及组成</button>}{e.citation&&<button className="simulation-text-button" onClick={()=>setOriginal({id:e.id,kind:'clause',title:e.title,summary:e.text||'',citation:e.citation})}>定位原文</button>}</article>)}
  {!matches.length&&<p className="simulation-note">当前类别没有保存依据。</p>}{matches.length>5&&<nav className="business-table-pages" aria-label="证据独立分页"><button disabled={!current} onClick={()=>setPage(p=>p-1)}>上一页</button><span>{current+1}/{Math.ceil(matches.length/5)}</span><button disabled={(current+1)*5>=matches.length} onClick={()=>setPage(p=>p+1)}>下一页</button></nav>}
  {selected&&<SimulationDialog title={selected.title+' · 统计组成'} close={()=>setSelected(null)}><Status loading={state.loading} error={state.error}/><p>{selected.formula}</p>{selected.metrics.length>0&&<BusinessTable><thead><tr><th>保存指标</th><th>原保存值</th></tr></thead><tbody>{selected.metrics.map((m,i)=><tr key={i}><td>{m.name}</td><td>{fmt(m.value,4)} {m.unit}</td></tr>)}</tbody></BusinessTable>}{selected.groups?.length? <><h3>分组保存统计</h3><BusinessTable><thead><tr><th>数据组</th><th>样本</th><th>指标</th><th>保存数值</th></tr></thead><tbody>{selected.groups.flatMap(g=>g.metrics.map((m,i)=><tr key={g.name+i}><td>{g.name}</td><td>{g.sample_count??'—'}</td><td>{m.name}</td><td>{fmt(m.value,3)} {m.unit}</td></tr>))}</tbody></BusinessTable></>:null}{state.data&&<><h3>参与组成的时段</h3><p>{state.data.source} · 截止 {state.data.cutoff_at.replace('T',' ')}</p>{state.data.comparison?<PriceConsistency report={state.data.comparison} hour={comparisonHour} choose={setComparisonHour}/>:<CompositionTable rows={state.data.rows}/>}{state.data.calendar_rows.length>0&&<><h3>同日历历史组成</h3><div className="table-wrap"><BusinessTable><thead><tr><th>源日期</th><th>时段</th><th>实际出力 / MW</th><th>实时价格 / 元/MWh</th></tr></thead><tbody>{state.data.calendar_rows.map((r,i)=><tr key={i}><td>{r.trading_date}</td><td>{r.start_at.slice(11,16)}</td><td>{fmt(r.pv_actual,3)}</td><td>{fmt(r.rt_price,3)}</td></tr>)}</tbody></BusinessTable></div></>}</>}</SimulationDialog>}
  {original&&<EvidenceOriginalDialog evidence={original} close={()=>setOriginal(null)}/>}
 </section>;
}

function CompositionTable({rows}:{rows:CompositionRow[]}){
 const [group,setGroup]=useState('load');
 const groups=[['load','直调负荷','MW'],['wind','风电','MW'],['import','联络线','源值（口径待核）'],['nuclear','核电','源值（口径待核）'],['self','自备机组','源值（口径待核）'],['local','地方电厂','源值（口径待核）'],['pump','抽蓄','源值（口径待核）'],['pv','光伏','MW'],['price','价格','元/MWh']];
 const supply=rows.some(r=>'load_actual' in r),unit=groups.find(g=>g[0]===group)?.[2];
 const number=(value:CompositionRow[string])=>typeof value==='number'?fmt(value,3):'—';
 return <>{supply&&<label>核对数据组<BusinessSelect aria-label="统计组成数据组" value={group} onChange={e=>setGroup(e.target.value)}>{groups.map(([id,name])=><option key={id} value={id}>{name}</option>)}</BusinessSelect></label>}<div className="table-wrap"><BusinessTable><thead><tr><th>区间开始</th>{supply?<><th>{group==='price'?'日前原值':'实际值'} / {unit}</th><th>{group==='price'?'实时原值':'源文件预测'} / {unit}</th><th>原件位置</th></>:<th>保存预测</th>}</tr></thead><tbody>{rows.map((r,i)=><tr key={i}><td>{(r.time||r.start_at||'').replace('T',' ').slice(0,16)}</td>{supply?<><td>{number(r[group==='price'?'da_price':group+'_actual'])}</td><td>{number(r[group==='price'?'rt_price':group+'_source_forecast'])}</td><td>{r.source_line_no?'源文件第'+r.source_line_no+'行':'—'}</td></>:<td>{number(r.prediction)}</td>}</tr>)}</tbody></BusinessTable></div></>;
}
