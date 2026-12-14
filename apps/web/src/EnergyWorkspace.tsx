import {lazy,Suspense,useEffect,useLayoutEffect,useRef,useState} from 'react';
import {Sun,LayoutDashboard,Database,Tag,SlidersHorizontal,ArrowLeftRight,ClipboardList,BookOpenText,BookOpen,Map as MapIcon,Menu} from 'lucide-react';
import type {Account} from './AuthGate';
import {operationKey,request,useResource,fmt} from './api';
import EnergyBasicData from './EnergyBasicData';
const EnergySites=lazy(()=>import('./EnergySites'));

import EnergyDataExplorer from './EnergyDataExplorer';
import EnergyDetail from './EnergyPointDetail';
import EnergyHistoricalReview from './EnergyHistoricalReview';
import EnergyDailyReview from './EnergyDailyReview';
import {isHistoricalRecord} from './energyRecordScope';
import EnergyTimeContext from './EnergyTimeContext';
import EnergyAutoPlanToggle from './EnergyAutoPlanToggle';
import EnergyForecastBasis from './EnergyForecastBasis';
import type {SimulationRiskReport} from './EnergySimulationRisk';
import EnergyPlan from './EnergyPlan';
import EnergySavedPlanState,{defaultSavedPlan} from './EnergySavedPlanState';
import EnergyReviewWorkbench from './EnergyReviewWorkbench';
import EnergyLinkedForecast from './EnergyLinkedForecast';
import EnergyLinkedHome,{overviewPlan} from './EnergyLinkedHome';
import {ArrowUpRight,Clock3} from 'lucide-react';
import EnergyModelOperations from './EnergyModelOperations';
import EnergySimulationModels from './EnergySimulationModels';
import EnergyAnalysisEntry from './EnergyAnalysisEntry';
import type {AdoptedWarning} from './EnergyAdoptedRisk';
import type {EContext,ESource,Module,Mode} from './energyTypes';
import {readEnergyNavigation,energyURL,cutoffControl,cutoffInstant,validDay,datasetDayEnd,type EnergyPage as Page,type ForecastView} from './energyNavigation';
import './styles/energy.css';
import './styles/energy-layout.css';
import './styles/energy-core-functions.css';
import './styles/energy-data-presentation.css';
import './styles/energy-visual-theme.css';
import './styles/energy-history-view.css';
import './styles/energy-situational.css';
import './styles/energy-reading-surfaces.css';
import './styles/energy-business-pages.css';
import './styles/energy-saved-workspace.css';
import EnergyRail,{ledgerFromURL,useMobileRail,type Ledger} from './EnergyRail';
import EnergyLedger from './EnergyLedger';

type NavigationItem=[Page,string,typeof Sun,Module?,('level'|'spread')?];
const navigation:NavigationItem[]=[['home','业务总览',LayoutDashboard],['sites','电厂地图',MapIcon],['data','基础数据',Database],['day','日前出力预测',Sun,'pv_day'],['intraday','日内出力修正',SlidersHorizontal,'pv_update'],['day','日前电价预测',Tag,'price_day'],['intraday','日前—实时价差',ArrowLeftRight,'price_update','spread'],['plan','量价方案',ClipboardList],['review','复盘与经验',BookOpenText],['evidence','对应证据',BookOpen]];

const legacyNotice='旧版入口已停用，已打开当前工作台。';

export default function EnergyWorkspace({account,logout}:{account:Account;logout:()=>Promise<void>}){
 useLayoutEffect(()=>{
  const root=document.documentElement,previous=root.dataset.theme,scheme=root.style.colorScheme;
  root.dataset.theme='situational-light';root.style.colorScheme='light';
  return()=>{if(previous)root.dataset.theme=previous;else delete root.dataset.theme;root.style.colorScheme=scheme;};
 },[]);
 const [ledger,setLedger]=useState<Ledger|null>(ledgerFromURL);
 const {menu,small}=useMobileRail();
 const [navigationCollapsed,setNavigationCollapsed]=useState(()=>{try{return localStorage.getItem('energy-navigation-collapsed')==='true';}catch{return false;}});
 useEffect(()=>{try{localStorage.setItem('energy-navigation-collapsed',String(navigationCollapsed));}catch{/* The current view remains usable without saved preferences. */}},[navigationCollapsed]);
 const catalog=useResource<{sources:ESource[];default_source:string|null;default_day:string|null}>('/api/v1/energy/catalog',0,30000);
 const pilot=useResource<{site:{id:string};source_id:string;day:string;session_id:string|null;can_start:boolean}>('/api/v1/energy/sites/pilot',0,5000);
 const initial=useRef(readEnergyNavigation(location.search,'home'));
 const [sourceId,setSourceId]=useState(initial.current.source),[day,setDay]=useState(initial.current.day),[cutoff,setCutoff]=useState(initial.current.cutoff),[mode,setMode]=useState<Mode>('reconstruction'),[page,setPage]=useState<Page>(initial.current.page),[selected,setSelected]=useState(''),[module,setModule]=useState<Module>(initial.current.module),[forecastView,setForecastView]=useState<ForecastView>(initial.current.analysis),[measure,setMeasure]=useState<'level'|'spread'>(initial.current.measure),[revision,setRevision]=useState(0),[reviewId,setReviewId]=useState(initial.current.review),[planId,setPlanId]=useState(initial.current.plan),[bundleId,setBundleId]=useState(initial.current.bundle),[restoring,setRestoring]=useState(!!(initial.current.plan||initial.current.bundle)),[scopeProblem,setScopeProblem]=useState(initial.current.problem),[busy,setBusy]=useState(false),[error,setError]=useState(''),[message,setMessage]=useState(''),[detailTab,setDetailTab]=useState<'point'|'inputs'>('point'),[rawOpen,setRawOpen]=useState(false),[rawGroup,setRawGroup]=useState(''),[returnPage,setReturnPage]=useState<Page>('day'),[job,setJob]=useState(()=>sessionStorage.getItem('cecep-energy-report-task')||'');
 useEffect(()=>{
  if(!initial.current.legacyPage)return;
  setMessage(legacyNotice);
  const timer=window.setTimeout(()=>setMessage(old=>old===legacyNotice?'':old),6000);
  return()=>window.clearTimeout(timer);
 },[]);
 const [reviewSection,setReviewSection]=useState(initial.current.reviewSection);
 const standalone=['data','sites'].includes(page)||page==='review'&&reviewSection==='improvement';
 const selectionRequest=useRef<AbortController|null>(null);
 const [completedPlan,setCompletedPlan]=useState<{id:string;day:string}|null>(null);
 const [reviewMode,setReviewMode]=useState<'daily'|'single'>(initial.current.review||initial.current.plan?'single':'daily');
 const s=sourceId?catalog.data?.sources.find(x=>x.id===sourceId):catalog.data?.sources.find(x=>x.id===pilot.data?.source_id);
 useEffect(()=>{if(restoring||scopeProblem||!catalog.data?.default_source||!sourceId&&!pilot.data?.source_id)return;if(!sourceId)setSourceId(pilot.data!.source_id);const chosen=sourceId?catalog.data.sources.find(x=>x.id===sourceId):catalog.data.sources.find(x=>x.id===pilot.data?.source_id);if(!chosen)return;const d=day||chosen.end;if(!validDay(d))return;if(!day)setDay(d);setCutoff(old=>old||datasetDayEnd(d));},[catalog.data,pilot.data?.source_id,sourceId,day,restoring,scopeProblem]);
 useEffect(()=>{if(!restoring&&!scopeProblem&&catalog.data&&sourceId&&!catalog.data.sources.some(x=>x.id===sourceId))setScopeProblem('链接来源版本不存在，未改用其他数据。');},[restoring,scopeProblem,catalog.data,sourceId]);
 
 const savedCoreView=['home','day','intraday'].includes(page)&&!!s&&!!day&&day<s.end&&!bundleId;
 const fixedDayView=(page==='day'||page==='home'&&module.endsWith('day'))&&!savedCoreView&&!bundleId;
 const boundCurrent=!!s&&day===s.end&&pilot.data?.source_id===s.id;
 const bindingProblem=!standalone&&!savedCoreView&&!bundleId&&s&&day===s.end?(pilot.error||(pilot.data&&!boundCurrent?'当前来源未绑定到试点':'')):'';
 const simulationSelection=useResource<{session_id:string|null;can_start:boolean}>(boundCurrent&&!standalone&&!fixedDayView&&!savedCoreView?'/api/v1/energy/sites/pilot':null,revision,2000);
 const [simulationId,setSimulationId]=useState('');
 const simulationStart=useRef<{source:string;key:string}|null>(null);
 useEffect(()=>{if(standalone||fixedDayView||savedCoreView||!s||day!==s.end||bundleId||restoring)return;const found=simulationSelection.data;if(!found)return;
  if(found.session_id){setSimulationId(found.session_id);return;}
  if(page==='review'||!found.can_start||simulationStart.current?.source===s.id)return;
  const expected=s.id,controller=new AbortController(),key=operationKey();simulationStart.current={source:expected,key};
  void request<{session_id:string}>('/api/v1/energy/simulations/start',{key,payload:{source_id:expected}},controller.signal).then(r=>{if(!controller.signal.aborted)setSimulationId(r.session_id);}).catch(e=>{if(!controller.signal.aborted)setError((e as Error).message);});
  return()=>controller.abort();
 },[s?.id,day,simulationSelection.data?.session_id,simulationSelection.data?.can_start,bundleId,restoring,revision,page,fixedDayView,savedCoreView]);
 const cutoffIso=cutoffInstant(cutoff);
 const contextPath=standalone||restoring||scopeProblem?null:savedCoreView&&s&&day&&cutoff?`/api/v1/energy/history-context?${new URLSearchParams({source_id:s.id,day,cutoff:cutoffIso})}`:fixedDayView&&s&&day&&cutoff?(boundCurrent?'/api/v1/energy/sites/'+encodeURIComponent(pilot.data!.site.id)+'/context?'+new URLSearchParams({view:'day_ahead',source_id:s.id,day}):null):bundleId?'/api/v1/energy/bundles/'+encodeURIComponent(bundleId):s&&day===s.end&&(page!=='review'||!!simulationId)?(simulationId&&boundCurrent?'/api/v1/energy/sites/'+encodeURIComponent(pilot.data!.site.id)+'/context?'+new URLSearchParams({source_id:s!.id,day}):null):s&&day&&cutoff?`/api/v1/energy/context?${new URLSearchParams({source_id:s.id,day,cutoff:cutoffIso,mode})}`:null;
 const resource=useResource<EContext>(contextPath,revision,bundleId?0:5000);
 const task=useResource<{state:string;message:string;plan_id?:string;scope?:{day:string}}>(job?'/api/v1/energy/tasks/'+encodeURIComponent(job):null,0,1800);
 useEffect(()=>{if(!task.data)return;if(task.data.state==='succeeded'&&task.data.plan_id){setCompletedPlan({id:task.data.plan_id,day:task.data.scope?.day||''});setMessage((task.data.scope?.day?task.data.scope.day+' 的':'')+task.data.message);setRevision(x=>x+1);setBusy(false);setJob('');sessionStorage.removeItem('cecep-energy-report-task');}else if(task.data.state==='failed'){setError(task.data.message);setBusy(false);setJob('');sessionStorage.removeItem('cecep-energy-report-task');}},[task.data]);
 const ctx=resource.data;const point=ctx?.points.find(x=>x.start===selected)||ctx?.points[12]||ctx?.points[0];const current=point?.start||'';
 const planActivity=useResource<EContext>(page==='plan'&&planId&&ctx?.simulation?'/api/v1/energy/simulations/'+encodeURIComponent(ctx.simulation.id)+'/context':null,revision,5000);
 const activityState=planActivity.data?.source_id===ctx?.source_id&&planActivity.data?.simulation?.id===ctx?.simulation?.id?planActivity.data?.simulation?.plan_state:ctx?.simulation?.plan_state;
 const liveContext=useRef(ctx);liveContext.current=ctx;
 const priorLiveCycle=useRef('');
 useEffect(()=>{if(ctx?.simulation?.wall_clock&&!bundleId&&ctx.simulation.id!==priorLiveCycle.current){priorLiveCycle.current=ctx.simulation.id;setSelected(ctx.simulation.wall_clock.source_batch);}},[ctx?.simulation?.id,bundleId]);
 useEffect(()=>{if(page!=='plan'||planId||restoring||!ctx||ctx.source_id!==sourceId||ctx.day!==day)return;const saved=defaultSavedPlan(ctx);if(saved)void pickPlan(saved.id);},[page,planId,restoring,ctx,sourceId,day]);
 const historicalRecord=!!ctx&&isHistoricalRecord(ctx);
 const warningPurpose=page==='day'||page==='home'&&module.endsWith('day')?'day_ahead':'intraday';
 const warningResource=useResource<{context_key:string;purpose:string;warnings:AdoptedWarning[]} & SimulationRiskReport>(ctx?.simulation&&(page==='home'||page==='day'||page==='intraday')?'/api/v1/energy/forecast-warnings?'+new URLSearchParams({source_id:ctx.source_id,day:ctx.day,cutoff:ctx.cutoff,mode:ctx.mode,purpose:warningPurpose,...(ctx.bundle_id?{bundle_id:ctx.bundle_id}:{})}):null,revision,30000);
 const forecastWarnings=ctx?.simulation&&warningResource.data?.context_key===ctx.context_key&&warningResource.data?.purpose===warningPurpose&&warningResource.data.scope?.simulation_id===ctx.simulation.id?warningResource.data.warnings:[];
 const dayWarnings=forecastWarnings;
 useEffect(()=>{if(ctx&&!ctx.points.some(x=>x.start===selected)){const hour=selected?selected.slice(11,13):initial.current.hour;setSelected((ctx.points.find(x=>x.start.slice(11,13)===hour)||ctx.points[Math.min(12,ctx.points.length-1)]).start);}},[ctx,selected]);
 useEffect(()=>{if(day&&!restoring&&!scopeProblem)history.replaceState(null,'',energyURL({page,source:sourceId,day,cutoff,mode,module,selected,plan:planId,bundle:bundleId,review:reviewId,reviewSection,analysis:forecastView,measure})+(page==='plan'&&ledger?'&panel='+ledger:''));},[page,ledger,sourceId,day,cutoff,mode,module,selected,planId,bundleId,reviewId,reviewSection,forecastView,measure,restoring,scopeProblem]);
 useEffect(()=>{if(initial.current.problem){setRestoring(false);return;}if(initial.current.plan)void pickPlan(initial.current.plan);else if(initial.current.bundle)void restoreBundle(initial.current.bundle);return()=>selectionRequest.current?.abort();},[]);
 function clearSelection(){selectionRequest.current?.abort();setRestoring(false);setPlanId('');setReviewId('');setBundleId('');setCompletedPlan(null);setMessage('');}
 function changeDate(d:string){if(!s||!validDay(d)||d<s.start||d>s.end)return;setSimulationId('');clearSelection();setDay(d);setMode('reconstruction');setCutoff(datasetDayEnd(d));}
 function navigate(p:Page){menu.current?.close();setLedger(null);if(scopeProblem)resetScope();else if(['home','data','day','intraday'].includes(p)){const nextDay=p==='home'&&s?s.end:day;if(nextDay!==day){setSimulationId('');setDay(nextDay);}clearSelection();setMode('reconstruction');setCutoff(datasetDayEnd(nextDay));}window.scrollTo({top:0});setPage(p==='proposals'||p==='corrections'?'review':p);if(p==='proposals'||p==='corrections')setReviewSection('improvement');else if(p==='review'&&page!=='review')setReviewSection('report');setForecastView('curves');setMeasure(p==='home'&&module==='price_update'?'spread':'level');setError('');setMessage('');setRawOpen(false);setDetailTab('point');if(p==='day')setModule('pv_day');if(p==='intraday')setModule('pv_update');if(p==='plan'&&page!=='plan'){setPlanId('');setReviewId('');}else if(p==='review'){setReviewId('');}else if(p==='evidence'){const id=planId||ctx?.plans[0]?.id;if(id)void pickPlan(id);else setPlanId('');}}
 function raw(group=''){setReturnPage(page);setRawGroup(group);setRawOpen(true);setPage('data');}
 async function restoreBundle(id:string){selectionRequest.current?.abort();const controller=new AbortController();selectionRequest.current=controller;setRestoring(true);try{const fixed=await request<EContext>('/api/v1/energy/bundles/'+encodeURIComponent(id),undefined,controller.signal);if(controller.signal.aborted)return;setSourceId(fixed.source_id);setDay(fixed.day);setCutoff(cutoffControl(fixed.cutoff));setMode(fixed.mode);setBundleId(id);setScopeProblem('');}catch(e){if(!controller.signal.aborted)setScopeProblem((e as Error).message);}finally{if(!controller.signal.aborted)setRestoring(false);}}
 async function pickPlan(id:string,start?:string){selectionRequest.current?.abort();const controller=new AbortController();selectionRequest.current=controller;setRestoring(true);try{const p=await request<{source_id:string;day:string;cutoff_at:string;mode:Mode;bundle_id:string;purpose:string}>('/api/v1/energy/plans/'+encodeURIComponent(id),undefined,controller.signal);if(controller.signal.aborted)return;if(id!==planId)setReviewId('');setPlanId(id);setModule(old=>old.startsWith('price')?(p.purpose==='day_ahead'?'price_day':'price_update'):(p.purpose==='day_ahead'?'pv_day':'pv_update'));setBundleId(p.bundle_id);setSourceId(p.source_id);setDay(p.day);setCutoff(cutoffControl(p.cutoff_at));setMode(p.mode);setScopeProblem('');if(start){setSelected(start);setPage('plan');}}catch(e){if(!controller.signal.aborted)setScopeProblem((e as Error).message);}finally{if(!controller.signal.aborted)setRestoring(false);}}
 async function freezeCurrent(){
  if(!ctx||busy)return false;const expected=ctx.context_key;setBusy(true);setError('');
  try{const fixed=await request<{bundle_id:string;message:string}>('/api/v1/energy/bundles',{key:operationKey(),payload:{source_id:ctx.source_id,day:ctx.day,cutoff:ctx.cutoff,mode:ctx.mode,context_key:ctx.context_key,purpose:module.endsWith('update')?'intraday':'day_ahead',reason:'进入当前核心模型执行，固定所选来源、结果和原基线'}});
   if(liveContext.current?.context_key!==expected)return false;setBundleId(fixed.bundle_id);setMessage(fixed.message);return true;
  }catch(e){if(liveContext.current?.context_key===expected)setError((e as Error).message);return false;}finally{setBusy(false);}
 }
 async function showModelExecution(){if(!ctx||busy)return;if(ctx.simulation||historicalRecord||ctx.bundle_id||await freezeCurrent())setForecastView('models');}

 function resetScope(){
  clearSelection();setSimulationId('');setSelected('');setReviewMode('daily');
  setScopeProblem('');setError('');setMode('reconstruction');
  setSourceId('');setDay('');setCutoff('');
 }
 const selectedPlan=planId||(page==='review'?ctx?.plans.find(x=>x.archived_at)?.id:undefined)||'';
 const reviewClock=ctx?.simulation?.wall_clock;
 const dailyObservedUntil=reviewClock?(reviewClock.is_current_cycle?reviewClock.source_now:cutoffInstant(datasetDayEnd(ctx!.day))):ctx?.simulation?.current_business_time||ctx?.simulation?.business_time||'';
 function navItem([k,name,Icon,target,view]:NavigationItem){return <button key={target||k} aria-label={name} title={name} aria-current={page===k&&!(k==='plan'&&ledger)&&(!target||module===target)?'page':undefined} onClick={()=>{if(target){setBundleId('');setPlanId('');setReviewId('');}navigate(k);if(target)setModule(target);if(view)setMeasure(view);}}><Icon size={20}/><span>{name}</span></button>;}
 const title=page==='plan'&&ledger?(ledger==='contracts'?'合同管理':'执行对账'):navigation.find(x=>x[0]===page&&(!x[3]||x[3]===module))?.[1]||'业务总览';
 const rail=<EnergyRail account={account} logout={logout} page={page} ledger={page==='plan'?ledger:null}
   collapsed={!small&&navigationCollapsed} toggle={()=>setNavigationCollapsed(v=>!v)}
   onLedger={panel=>{navigate('plan');setLedger(panel);}} closeMenu={()=>menu.current?.close()}
   main={navigation.filter(x=>x[0]==='sites'||x[0]==='home'||x[0]==='data').map(navItem)}
   forecasts={navigation.filter(x=>!!x[3]).map(navItem)}
   plan={navigation.filter(x=>x[0]==='plan').map(navItem)} review={navigation.filter(x=>x[0]==='review').map(navItem)}/>;
 return <div className="energy-app mq-app" data-page={page} data-nav-collapsed={!small&&navigationCollapsed}>
 {small?<dialog ref={menu} className="mq-menu" aria-label="工作台菜单" onClick={e=>{if(e.target===e.currentTarget)menu.current?.close();}}>{rail}</dialog>:rail}
 <div className="energy-main"><div className="mq-page-head"><header className="energy-topbar">
 {small&&<button type="button" aria-label="展开导航" aria-haspopup="dialog" aria-controls="energy-primary-navigation" onClick={()=>menu.current?.showModal()}><Menu size={22}/></button>}
 <div className="energy-page-identity"><h1>{title}</h1>{savedCoreView&&<span className="page-record-mode">历史回看</span>}</div></header>
 {page==='home'&&<Clock3 aria-hidden="true" size={19} className="overview-clock"/>}
 {!standalone&&(page!=='review'||!ctx||!s||restoring||!!scopeProblem)&&<EnergyTimeContext wallClock={ctx?.day_ahead_baseline?.wall_clock||ctx?.simulation?.wall_clock} day={day} minDay={s?.start} maxDay={s?.end} changeDay={changeDate} disabled={!s||restoring} cutoff={ctx?.simulation?(ctx.simulation.current_business_time||ctx.simulation.business_time):(['plan','review','evidence'].includes(page)||day===s?.end&&!ctx)?undefined:ctx?.cutoff||cutoffIso} cutoffName={ctx?.simulation?'模拟时点':mode==='strict'?'信息截止':historicalRecord?'实绩截至':'观察截至'}>{(page==='day'||page==='intraday')&&<div className="energy-analysis-toolbar"><nav className="energy-tabs" aria-label="预测分析内容">{[['curves','量价联动'],['data','关联数据'],['history','历史结果']].map(([key,name])=><button key={key} aria-current={forecastView===key||(key==='curves'&&forecastView==='risk')?'page':undefined} onClick={()=>key==='models'?void showModelExecution():setForecastView(key as ForecastView)}>{name}</button>)}</nav><div className="energy-page-actions">{bundleId?<button onClick={()=>{setBundleId('');setPlanId('');setMessage('已切换当前预测');}}>返回当前预测</button>:null}</div></div>}{s&&day===s.end&&!ledger&&['day','intraday','plan'].includes(page)&&<EnergyAutoPlanToggle key={s.id} sourceId={s.id}/>}</EnergyTimeContext>}
 {page==='home'&&<button type="button" className="primary-button overview-open-plan" disabled={!ctx||restoring||!!scopeProblem} onClick={()=>{
   const saved=ctx&&overviewPlan(ctx,module);
   if(saved){void pickPlan(saved.id);setPage('plan');}else navigate('plan');
 }}>查看量价方案 <ArrowUpRight size={17}/></button>}
 </div>
 <main className="energy-content">{(catalog.error||(!standalone&&(resource.error||error||scopeProblem||bindingProblem)))&&<p role="alert" className="energy-error">{catalog.error||resource.error||error||scopeProblem||bindingProblem}{(scopeProblem||bindingProblem)&&<button onClick={resetScope}>重新选择当前资料</button>}</p>}{message&&(message===legacyNotice||!['plan','review','evidence','data'].includes(page))&&<div className="energy-success energy-inline" role="status"><span>{message}</span>{completedPlan&&!job&&<button onClick={()=>{void pickPlan(completedPlan.id);setPage('plan');}}>查看保存方案</button>}</div>}{job&&!standalone&&<p role="status">{task.data?.message||"分析任务执行中…"}</p>}{page==='sites'?<Suspense fallback={<p role="status">正在准备电厂地图…</p>}><EnergySites sourceId={s?.id||''} openBusiness={()=>navigate('home')}/></Suspense>:page==='review'&&reviewSection==='improvement'?<EnergyReviewWorkbench section={reviewSection} chooseSection={setReviewSection} sourceId={s?.id||''}/>:page==='data'?<EnergyBasicData key={(s?.id||'pending')+(rawOpen?selected+rawGroup:'independent')} sourceId={s?.id||''} startDay={s?.start} endDay={s?.end} focus={rawOpen&&selected?{start:selected,group:rawGroup}:undefined} back={rawOpen?()=>{setPage(returnPage);setRawOpen(false);}:undefined}/>:scopeProblem?null:(restoring||!ctx||!s)?<div className={'energy-empty-page'+(['plan','review'].includes(page)?' energy-saved-page-empty':'')}><h2>{restoring?'正在恢复保存对象的原范围…':resource.loading||catalog.loading?'正在读取已核验资料…':day===s?.end?(simulationSelection.error?'本轮仿真服务暂不可用':simulationSelection.data?.session_id||simulationId?'最后一天仿真正在准备':'当天模拟尚未开始'):'当前没有可展示的公开市场资料'}</h2>{day===s?.end&&simulationSelection.data?.can_start&&!simulationId&&<button onClick={()=>{simulationStart.current=null;setRevision(x=>x+1);}}>开始模拟预测</button>}</div>:<>
 {page==='home'&&<EnergyLinkedHome ctx={ctx} planToggle={day===s.end?<EnergyAutoPlanToggle key={s.id} sourceId={s.id}/>:null} activeModule={module} priceMeasure={measure} dayWarnings={dayWarnings} intradayWarnings={forecastWarnings} choose={setSelected} selected={current} navigate={navigate} selectTask={(m,measure='level')=>{setModule(m);setMeasure(measure);}} openPlan={(id,view='plan')=>{void pickPlan(id);setPage(view);}}/>}

 {(page==='day'||page==='intraday')&&<>

   
   {forecastView==='basis'?<EnergyForecastBasis ctx={ctx} module={module} selected={current} choose={setSelected}/>:forecastView==='models'?ctx.simulation?<EnergySimulationModels ctx={ctx} module={module} canControl={simulationSelection.data?.can_start||ctx.simulation.can_control||false} changed={()=>{setSimulationId('');setBundleId('');setRevision(x=>x+1);}}/>:historicalRecord?<section className="energy-section"><h3>历史预测运行记录</h3></section>:<EnergyModelOperations ctx={ctx} module={module} selected={current} planId={planId||undefined} changed={()=>setRevision(x=>x+1)}/>:forecastView==='data'?<section className="energy-section"><EnergyDataExplorer key={module} ctx={ctx} start={current} choose={setSelected} module={module} openRaw={raw}/></section>:forecastView==='risk'&&historicalRecord?<EnergyHistoricalReview ctx={ctx} module={module} selected={current} choose={setSelected}/>:forecastView==='history'?<PredictionHistory ctx={ctx} module={module} changeDate={d=>{changeDate(d);setForecastView('curves');}}/>:<><div className="energy-forecast-grid"><Forecast measure={measure} onPriceViewChange={setMeasure} ctx={ctx} module={module} selected={current} choose={setSelected} intraday={page==='intraday'} warnings={forecastWarnings}/><EnergyDetail linked key={module+day+ctx.source_id} initialTab={detailTab} initialRiskOpen={forecastView==='risk'} closeRisk={()=>setForecastView('curves')} choose={setSelected} openPlan={ctx.simulation?.plan_id?()=>{void pickPlan(ctx.simulation!.plan_id!);setPage('plan');}:undefined} ctx={ctx} start={current} module={module} measure={measure} openRaw={raw} openRelated={()=>setForecastView('data')} openRisk={historicalRecord?undefined:()=>setForecastView('risk')} warnings={forecastWarnings} riskLoading={warningResource.loading} riskError={warningResource.error}/></div></>}
 </>}
 
 {page==='plan'&&(!ledger||!!planActivity.error||activityState==='failed')&&!!selectedPlan&&ctx.simulation&&(planActivity.error||['pending','running','failed'].includes(activityState||''))&&<div className="saved-plan-activity" role={planActivity.error?'alert':'status'}><strong>{planActivity.error?'新方案状态读取失败':activityState==='failed'?'新方案生成未完成':'新方案正在生成'}</strong><span>{planActivity.error||'当前展示已保存版本'}</span></div>}
 {page==='plan'&&ledger?<EnergyLedger key={[ledger,ctx.source_id,ctx.day,selectedPlan].join('|')} panel={ledger} ctx={ctx} id={selectedPlan} pick={id=>void pickPlan(id)} back={()=>setLedger(null)} revision={revision} changed={()=>setRevision(n=>n+1)}/>:page==='plan'&&!selectedPlan&&(ctx.simulation||historicalRecord)?<EnergySavedPlanState ctx={ctx} pick={id=>void pickPlan(id)} history={historicalRecord}/>:page==='plan'&&!selectedPlan&&<EnergyAnalysisEntry ctx={ctx} module={module} selected={current} choose={setSelected} ready={id=>void pickPlan(id)} back={()=>{const original=module;navigate(original.endsWith('day')?'day':'intraday');setModule(original);setMeasure(original==='price_update'?'spread':'level');}}/>}
 {page==='review'&&<EnergyReviewWorkbench section={reviewSection} chooseSection={setReviewSection} ctx={ctx} dateControl={<EnergyTimeContext day={day} minDay={s.start} maxDay={s.end} changeDay={changeDate} disabled={restoring}/>} relatedEvidence={ctx.simulation&&reviewMode==='daily'?<section className="energy-section"><EnergyDailyReview sessionId={ctx.simulation.id} sourceId={ctx.source_id} observedUntil={dailyObservedUntil} selected={current} choose={setSelected} revision={revision} changed={()=>setRevision(x=>x+1)} openPlan={(id,start)=>void pickPlan(id,start)}/></section>:selectedPlan?<EnergyPlan ctx={ctx} planId={selectedPlan} setPlanId={id=>void pickPlan(id)} selected={current} choose={setSelected} revision={revision} changed={()=>setRevision(x=>x+1)} view="review" initialChart={module.startsWith('price')?'price':'pv'} onChartSelected={value=>setModule(value==='price'?(ctx.binding?.purpose==='day_ahead'?'price_day':'price_update'):(ctx.binding?.purpose==='day_ahead'?'pv_day':'pv_update'))} initialReviewId={reviewId} onReviewSelected={setReviewId} openPrediction={(target,hour)=>{setModule(target);setMeasure('level');setSelected(hour);setDetailTab('point');setForecastView('basis');setPage(target.endsWith('day')?'day':'intraday');}}/>:undefined}/>}

 {((page==='plan'&&!ledger&&!!selectedPlan)||page==='evidence')&&<><EnergyPlan ctx={ctx} planId={selectedPlan} setPlanId={id=>void pickPlan(id)} selected={current} choose={setSelected} revision={revision} changed={()=>setRevision(x=>x+1)} view={page} initialChart={module.startsWith('price')?'price':'pv'} onChartSelected={value=>setModule(value==='price'?(ctx.binding?.purpose==='day_ahead'?'price_day':'price_update'):(ctx.binding?.purpose==='day_ahead'?'pv_day':'pv_update'))} initialReviewId={reviewId} onReviewSelected={setReviewId} openPrediction={(target,hour)=>{setModule(target);setMeasure('level');setSelected(hour);setDetailTab('point');setForecastView('basis');setPage(target.endsWith('day')?'day':'intraday');}}/></>}
 </>}</main>
 </div>


 </div>;
}

function Forecast({ctx,module,selected,choose,warnings=[],measure,onPriceViewChange}:{ctx:EContext;module:Module;selected:string;choose:(s:string)=>void;intraday:boolean;measure:'level'|'spread';warnings?:AdoptedWarning[];onPriceViewChange?:(view:'level'|'spread')=>void}){
 return <EnergyLinkedForecast individual ctx={ctx} module={module} selected={selected} choose={choose} warnings={warnings} priceMeasure={measure} onPriceViewChange={onPriceViewChange}/>;
}

function PredictionHistory({ctx,module,changeDate}:{ctx:EContext;module:Module;changeDate:(d:string)=>void}){
 const [month,setMonth]=useState(ctx.day.slice(0,7));useEffect(()=>setMonth(ctx.day.slice(0,7)),[ctx.day]);const h=useResource<{days:{day:string;count:number;prediction_count:number;mae:number|null}[];unit:string}>(`/api/v1/energy/history?${new URLSearchParams({source_id:ctx.source_id,module,month,cutoff:ctx.cutoff})}`);const [year,m]=month.split('-').map(Number),count=new Date(Date.UTC(year,m,0)).getUTCDate(),offset=(new Date(month+'-01T00:00Z').getUTCDay()+6)%7;const scale=module.startsWith('pv')?200:20;
 return <section className="energy-section energy-history"><header className="energy-section-header"><h3>历史保存结果</h3><label>历史月份<input aria-label="历史月份" type="month" value={month} min="2023-04" max="2025-12" onChange={e=>setMonth(e.target.value)}/></label></header><div className="energy-calendar-row"><div className="energy-calendar"><div className="energy-week-labels">{['一','二','三','四','五','六','日'].map(x=><span key={x}>{x}</span>)}</div><div className="energy-day-cells">{Array.from({length:offset},(_,i)=><span key={'space'+i}/>)}{Array.from({length:count},(_,i)=>{const d=month+'-'+String(i+1).padStart(2,'0'),v=h.data?.days.find(x=>x.day===d);return <button key={d} aria-pressed={ctx.day===d} className={v?.mae!==null&&v?.mae!==undefined?'has-result':v?.prediction_count?'saved-unpaired':'no-result'} title={`${d} ${v?.mae!==null&&v?.mae!==undefined?'误差 '+fmt(v.mae)+' '+h.data?.unit+' · '+v.count+'个配对小时':v?.prediction_count?'已保存 '+v.prediction_count+' 点，当前观察范围无配对实际':'没有保存预测'}`} style={{'--cell-intensity':v?.mae!==null&&v?.mae!==undefined?0.12+0.75*Math.min(1,v.mae/scale):0} as React.CSSProperties} onClick={()=>changeDate(d)}><b>{i+1}</b>{v&&<small>{v.count?`${v.count}/24`:`已存${v.prediction_count}`}</small>}</button>;})}</div></div><div className="energy-calendar-explain"><h4>同一任务，按天比较</h4><p>{module.startsWith('pv')?'0—200+ MW':'0—20+ 美元/MWh'}</p>{h.error&&<p role="alert">{h.error}</p>}</div></div></section>;
}
