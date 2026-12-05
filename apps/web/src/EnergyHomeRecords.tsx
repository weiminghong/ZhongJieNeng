import {useEffect,useState} from 'react';
import {ArrowUpRight,TriangleAlert,FileText,ChevronLeft,ChevronRight} from 'lucide-react';
import EnergyDialog from './EnergyDialog';
import {businessText} from './presentation';
import type {EContext} from './energyTypes';
import type {AdoptedWarning} from './EnergyAdoptedRisk';
import {homeClock,homeTasks,homeCoverage} from './energyHomeOverview';

const stamp=(v:string)=>Number.isFinite(Date.parse(v))?new Date(v).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hour12:false}):'时间待核对';
export default function EnergyHomeRecords({ctx,warnings,choose,openPlan}:{ctx:EContext;warnings:AdoptedWarning[];choose:(start:string)=>void;openPlan:(id:string,view?:'plan'|'review')=>void}){
 const [dialog,setDialog]=useState<'risk'|'conditions'|null>(null),[riskPage,setRiskPage]=useState(0),[planPage,setPlanPage]=useState(0),[search,setSearch]=useState('');
 useEffect(()=>{setDialog(null);setRiskPage(0);setPlanPage(0);setSearch('');},[ctx.source_id,ctx.day,ctx.simulation?.id]);
 const plans=ctx.plans.filter(p=>('第'+p.version+'版 '+(p.purpose==='day_ahead'?'日前':'日内')+' '+(p.archived_at?'已归档':'草稿')+' '+stamp(p.created_at)).includes(search.trim())),pages=Math.max(1,Math.ceil(plans.length/5)),page=Math.min(planPage,pages-1);
 const gaps=homeTasks.filter(t=>!homeCoverage(ctx,t.key).complete),riskPages=Math.max(1,Math.ceil(warnings.length/5)),riskIndex=Math.min(riskPage,riskPages-1);
 return <div className="home-bottom-grid"><section className="home-attention" aria-label="当前关注"><header className="home-section-heading"><h2>当前关注</h2>{warnings.length>0&&<button type="button" className="home-link" onClick={()=>setDialog('risk')}>查看风险 <ArrowUpRight size={15}/></button>}</header>
  {warnings.length>0?<ul className="home-attention-list">{warnings.slice(0,3).map(w=><li key={w.key}><TriangleAlert size={17}/><div><strong>{businessText(w.name)}</strong><span>{w.start?homeClock(w.start)+(w.end?'–'+homeClock(w.end):'')+' UTC':'当前范围'} · {w.state==='missing'?'资料缺项':'需人工核对'}</span></div>{w.start&&<button type="button" onClick={()=>choose(w.start!)}>定位</button>}</li>)}</ul>:<p className="home-empty-copy">当前范围没有已返回的风险记录。预测与资料缺项按各分项保留。</p>}
  {gaps.length>0&&<div className="home-condition-note"><span>{gaps.map(t=>t.short).join('、')}保存覆盖尚未完整</span><button type="button" onClick={()=>setDialog('conditions')}>查看运行条件</button></div>}
 </section><section className="home-saved-plans" aria-label="最近方案"><header className="home-section-heading"><h2>最近方案</h2><span>{ctx.plans.length}份保存记录</span></header>{ctx.plans.length>8&&<input className="home-plan-search" type="search" aria-label="搜索最近方案" placeholder="搜索版本、阶段或日期" value={search} onChange={e=>{setSearch(e.target.value);setPlanPage(0);}}/>}
  {plans.length?<ul className="home-plan-list">{plans.slice(page*5,page*5+5).map(p=><li key={p.id}><FileText size={18}/><button type="button" onClick={()=>openPlan(p.id)}><strong>{p.purpose==='day_ahead'?'日前':'日内'}方案 <span>第{p.version}版</span></strong><small>{stamp(p.created_at)} 北京时间</small></button><span className={p.archived_at?'is-archived':''}>{p.archived_at?'已归档':'草稿'}</span><ArrowUpRight size={15}/></li>)}</ul>:<p className="home-empty-copy">{search?'没有匹配的方案记录。':'该范围尚无保存方案。预测输出与人工采用分别留存。'}</p>}
  {plans.length>5&&<nav className="home-record-pages" aria-label="最近方案翻页"><button type="button" aria-label="上一页方案" disabled={page===0} onClick={()=>setPlanPage(page-1)}><ChevronLeft size={17}/></button><span>{page+1} / {pages}</span><button type="button" aria-label="下一页方案" disabled={page+1===pages} onClick={()=>setPlanPage(page+1)}><ChevronRight size={17}/></button></nav>}
 </section>
 {dialog&&<EnergyDialog title={dialog==='risk'?'当前风险与依据':'预测运行条件'} close={()=>setDialog(null)}>{dialog==='risk'?<><div className="home-risk-records">{warnings.slice(riskIndex*5,riskIndex*5+5).map(w=><article key={w.key}><h3>{businessText(w.name)}</h3><p>{businessText(w.text)}</p>{w.start&&<button type="button" onClick={()=>{choose(w.start!);setDialog(null);}}>定位 {homeClock(w.start)} UTC</button>}</article>)}</div>{warnings.length>5&&<nav className="home-record-pages" aria-label="风险记录翻页"><button type="button" disabled={riskIndex===0} onClick={()=>setRiskPage(riskIndex-1)}>上一页</button><span>{riskIndex+1} / {riskPages}</span><button type="button" disabled={riskIndex+1>=riskPages} onClick={()=>setRiskPage(riskIndex+1)}>下一页</button></nav>}</>:<div className="home-condition-records">{homeTasks.map(t=>{const coverage=homeCoverage(ctx,t.key);return <article key={t.key}><h3>{t.name}</h3><p>保存覆盖 {coverage.count}/{coverage.expected} 小时</p><p>{businessText(coverage.reason)||'请进入当前任务核对模型与输入条件。'}</p></article>;})}</div>}</EnergyDialog>}
 </div>;
}
