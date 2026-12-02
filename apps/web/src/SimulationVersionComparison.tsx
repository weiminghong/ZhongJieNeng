import {useEffect,useState} from 'react';
import {fmt,stamp,useResource} from './api';
import {Status} from './components';
import BusinessTable from './BusinessTable';
import {simTaskName,type SimDetail,type SimAdvice} from './simulationTypes';
import './styles/simulation-version-comparison.css';

type SavedDetail=SimDetail&{version:SimDetail['version']&{parent_id?:string|null;batch_id?:string;created_at?:string}};
type VersionListItem=SimDetail['versions'][number]&{created_at?:string};
type ComparisonRow={point:string;task:string;time:string;unit:string;before:number;after:number;delta:number;reason:string;changed:boolean};
export type VersionComparison={blocked:string|null;rows:ComparisonRow[];previous:number;current:number;oldCount:number;newCount:number;oldOnly:number;newOnly:number};
const batch=(detail:SavedDetail)=>detail.scope?.batch_id||detail.version.batch_id;
const adopted=(advice:SimAdvice)=>advice.reference_value??advice.prediction;
export function comparePlanVersions(current:SavedDetail,previous:SavedDetail):VersionComparison{
 const result:VersionComparison={blocked:null,rows:[],previous:previous.version.version,current:current.version.version,oldCount:0,newCount:0,oldOnly:0,newOnly:0};
 const fail=(message:string)=>({...result,rows:[],blocked:message});
 if(current.version.parent_id!==previous.version.id)return fail('父版关联不一致，未进行比较。');
 if(current.version.plan_id!==previous.version.plan_id)return fail('这两份记录不属于同一方案，不能比较。');
 if(current.version.day!==previous.version.day||current.version.logical_cutoff!==previous.version.logical_cutoff)return fail('目标日或信息截止不同，不能作同点版本比较。');
 if([current,previous].some(d=>d.scope?.batch_id&&d.version.batch_id&&d.scope.batch_id!==d.version.batch_id))return fail('保存对象与业务范围的来源不一致，不能比较。');
 if(!batch(current)||!batch(previous)||batch(current)!==batch(previous))return fail('来源版本未核定或不一致，不能比较。');
 if(current.candidates.length!==1||previous.candidates.length!==1)return fail('存在多个候选或候选缺失，需先核定具体候选，未自动合并比较。');
 const before=previous.candidates[0].advice,after=current.candidates[0].advice;
 result.oldCount=before.length;result.newCount=after.length;
 if(new Set(before.map(a=>a.point_id)).size!==before.length||new Set(after.map(a=>a.point_id)).size!==after.length)return fail('保存建议存在重复时段关联，暂不能比较。');
 const lookup=new Map(before.map(a=>[a.point_id,a]));
 const modification=current.history?.find(h=>h.version===current.version.version&&h.action==='人工另存')?.reason;
 for(const item of after){
  const original=lookup.get(item.point_id);if(!original)continue;
  if(item.run_id!==original.run_id||item.task_id!==original.task_id||item.unit!==original.unit||item.slot!==original.slot||item.target_start!==original.target_start)return fail('共同建议绑定的预测、任务、单位或区间不同，未进行比较。');
  if(!Number.isFinite(item.prediction)||item.prediction!==original.prediction)return fail('共同建议的模型原值不一致，不能当作人工修改比较。');
  const oldValue=adopted(original),newValue=adopted(item);
  if(!Number.isFinite(oldValue)||!Number.isFinite(newValue))return fail('采用值存在无法核验的数值，未进行比较。');
  const changed=oldValue!==newValue;
  result.rows.push({point:item.point_id,task:item.task_id,time:item.target_start,unit:item.unit.replace('CNY','元'),before:oldValue,after:newValue,delta:newValue-oldValue,changed,reason:changed?item.reference_reason||modification||'未保存单点修改理由':'采用值未改变'});
 }
 result.oldOnly=before.length-result.rows.length;result.newOnly=after.length-result.rows.length;
 if(!result.rows.length)return fail('没有绑定同一预测执行与原生区间的共同建议，暂不能比较。');
 return result;
}
export function VersionComparisonResult({result,showAll=false}:{result:VersionComparison;showAll?:boolean}){
 if(result.blocked)return <p className="version-comparison-blocked" role="status">{result.blocked}</p>;
 const changed=result.rows.filter(row=>row.changed),visible=showAll?result.rows:changed;
 return <section className="version-comparison-result" aria-label="同口径版本差量"><div className="version-comparison-summary"><span>第{result.previous}版 → 第{result.current}版</span><span>共同 {result.rows.length} 个建议</span><strong>采用值改变 {changed.length} 处</strong>{(result.oldOnly>0||result.newOnly>0)&&<span>前版独有 {result.oldOnly} · 本版独有 {result.newOnly}，未混入比较</span>}</div>{!visible.length?<p>共同范围内的采用值未改变，原模型值保持一致。</p>:<div className="table-wrap"><BusinessTable><thead><tr><th>任务与时段</th><th>前版采用值</th><th>本版采用值</th><th>差量</th><th>修改理由</th></tr></thead><tbody>{visible.map(row=><tr key={row.point}><td><strong>{simTaskName(row.task)}</strong><small>{row.time.slice(11,16)} · {row.unit}</small></td><td>{fmt(row.before,3)}</td><td>{fmt(row.after,3)}</td><td>{fmt(row.delta,row.delta!==0&&Math.abs(row.delta)<.001?6:3)}</td><td>{row.reason}</td></tr>)}</tbody></BusinessTable></div>}</section>;
}
export default function SimulationVersionComparison({detail,chooseVersion}:{detail:SimDetail;chooseVersion:(id:string)=>void}){
 const d=detail as SavedDetail,parent=d.version.parent_id;
 const [part,setPart]=useState('comparison'),[showAll,setShowAll]=useState(false),[page,setPage]=useState(0);
 const state=useResource<SimDetail>(parent?'/api/v1/simulation/plans/'+encodeURIComponent(parent):null,0);
 useEffect(()=>{setShowAll(false);},[d.version.id]);
 const previous=state.data as SavedDetail|null,result=previous?comparePlanVersions(d,previous):null;
 const versions=d.versions as VersionListItem[],pages=Math.max(1,Math.ceil(versions.length/5)),currentPage=Math.min(page,pages-1);
 return <section className="simulation-version-comparison" aria-label="方案版本比较"><nav className="version-comparison-tabs" aria-label="版本查看内容"><button aria-pressed={part==='comparison'} onClick={()=>setPart('comparison')}>与父版比较</button><button aria-pressed={part==='versions'} onClick={()=>setPart('versions')}>查看保存版本（{versions.length}）</button></nav>
  {part==='comparison'?<>{!parent?<p>{d.version.version===1?'这是首版记录，未登记父版。':'当前版本未保存父版关联，暂不能比较。'}可从“查看保存版本”核对其他版本。</p>:<><header><span>本版第{d.version.version}版 · 截止 {d.version.logical_cutoff.slice(0,16).replace('T',' ')}</span><button onClick={()=>chooseVersion(parent)}>查看父版</button></header><Status loading={state.loading} error={state.error}/>{result&&!result.blocked&&<label className="version-comparison-filter"><input type="checkbox" checked={showAll} onChange={event=>setShowAll(event.target.checked)}/>显示全部共同建议</label>}{result&&<VersionComparisonResult key={d.version.id+':'+showAll} result={result} showAll={showAll}/>}</>}</>:<><div className="version-comparison-directory">{versions.slice(currentPage*5,currentPage*5+5).map(v=><button key={v.id} aria-pressed={v.id===d.version.id} onClick={()=>chooseVersion(v.id)}><strong>第{v.version}版{v.id===d.version.id?' · 当前查看':''}</strong><span>{v.created_at?'保存于 '+stamp(v.created_at):'信息截止 '+v.logical_cutoff.slice(0,16).replace('T',' ')}</span></button>)}</div>{pages>1&&<nav className="business-table-pages" aria-label="方案版本独立分页"><button disabled={!currentPage} onClick={()=>setPage(n=>n-1)}>上一页</button><span>{currentPage+1}/{pages}页</span><button disabled={currentPage+1>=pages} onClick={()=>setPage(n=>n+1)}>下一页</button></nav>}</>}
 </section>;
}
