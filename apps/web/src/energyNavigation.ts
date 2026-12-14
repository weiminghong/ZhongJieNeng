import type {Module,Mode} from './energyTypes';

export type EnergyPage='home'|'data'|'day'|'intraday'|'plan'|'review'|'evidence'|'sites'|'proposals'|'corrections';
export type ForecastView='curves'|'basis'|'data'|'risk'|'history'|'models';
export type ReviewSection='report'|'records'|'improvement'|'experience';
const pages:EnergyPage[]=['home','data','day','intraday','plan','review','evidence','sites','proposals','corrections'];
const modules:Module[]=['pv_day','pv_update','price_day','price_update'];
export function validDay(value:string){
 if(!/^\d{4}-\d{2}-\d{2}$/.test(value))return false;
 const parsed=Date.parse(value+'T00:00:00Z');
 return Number.isFinite(parsed)&&new Date(parsed).toISOString().slice(0,10)===value;
}
export function datasetDayEnd(day:string){
 if(!validDay(day))return '';
 return new Date(Date.parse(day+'T00:00:00Z')+86400000).toISOString().slice(0,19);
}
export function cutoffControl(value:string){
 if(!value)return '';
 if(!validDay(value.slice(0,10)))return '';
 const parsed=Date.parse(/(?:Z|[+-]\d\d:\d\d)$/.test(value)?value:value+'Z');
 return Number.isFinite(parsed)?new Date(parsed).toISOString().slice(0,19):'';
}
export const cutoffInstant=(value:string)=>value?(value.length===16?value+':00':value)+'+00:00':'';
// Only unpinned bookmarks from the retired workbench can open a current page.
// Never reuse the old market, task or date as a current record selection.
function legacyEntry(query:URLSearchParams):EnergyPage|undefined{
 if(query.get('source')!=='market:shandong')return;
 const allowed=['source','tab','task','date','cutoff_at'];
 for(const key of query.keys())if(!allowed.includes(key)||query.getAll(key).length!==1)return;
 const tabs=new Map<string,EnergyPage>([['overview','home'],['raw','data'],['forecast','day'],['intraday','intraday'],['plan','plan'],['review','review'],['runtime','data']]);
 return tabs.get(query.get('tab')||'');
}
export function readEnergyNavigation(search:string,fallback:EnergyPage='home'){
 const input=new URLSearchParams(search),legacyPage=legacyEntry(input);
 const p=legacyPage?new URLSearchParams({page:legacyPage}):input;let problem='';
 const rawPage=p.get('page')==='settings'?'home':p.get('page'),legacyImprovement=rawPage==='proposals'||rawPage==='corrections',page:EnergyPage=legacyImprovement?'review':pages.includes(rawPage as EnergyPage)?rawPage as EnergyPage:fallback;
 const section=p.get('review_section'),reviewSection:ReviewSection=legacyImprovement?'improvement':section==='records'||section==='improvement'||section==='experience'?section:'report';
 if(rawPage&&!pages.includes(rawPage as EnergyPage))problem='链接页面不存在，请重新选择业务页面。';
 const day=p.get('day')||'';
 if(day&&!validDay(day))problem='链接业务日期无效，请重新选择资料范围内的日期。';
 // Browse the dataset's native day. Saved records restore their own timestamps.
 const mode:Mode='reconstruction',cutoff=datasetDayEnd(day);
 const rawTask=p.get('task'),module=modules.includes(rawTask as Module)?rawTask as Module:page==='intraday'?'pv_update':'pv_day';
 const measure:'level'|'spread'=p.get('measure')==='level'?'level':module==='price_update'?'spread':'level';
 if(rawTask&&!modules.includes(rawTask as Module))problem='链接预测任务不存在，请重新选择。';
 const hour=p.get('hour')||'';
 if(hour&&!/^(?:[01]?\d|2[0-3])$/.test(hour))problem='链接小时无效，请重新选择原生时段。';
 const source=p.get('source')||'',plan=p.get('plan')||'',bundle=p.get('bundle')||'',review=p.get('review')||'';
 if([source,plan,bundle,review].some(x=>x.length>200||x&&!/^[\w-]+$/.test(x)))problem='链接对象无效，未自动切换到其他记录。';
 if(review&&!plan)problem='复盘链接缺少对应方案，未自动选择其他记录。';
 const view=p.get('analysis'),analysis:ForecastView=view==='basis'||view==='data'||view==='risk'||view==='history'?view:'curves';
 return {page,reviewSection,day,mode,cutoff,module,measure,hour:hour?hour.padStart(2,'0'):'',source,plan,bundle,review,analysis,problem,legacyPage};
}
export function energyURL(value:{page:EnergyPage;source:string;day:string;cutoff:string;mode:Mode;module:Module;selected:string;plan:string;bundle:string;review?:string;reviewSection?:ReviewSection;analysis:ForecastView;measure?:'level'|'spread'}){
 const q=new URLSearchParams({page:value.page,day:value.day,task:value.module});
 if(value.source)q.set('source',value.source);
 if(value.module==='price_update')q.set('measure',value.measure||'spread');
 if(value.selected)q.set('hour',value.selected.slice(11,13));
 if(value.plan)q.set('plan',value.plan);
 if(value.bundle)q.set('bundle',value.bundle);
 if(value.review&&value.plan&&value.page==='review')q.set('review',value.review);
 if(value.page==='review'&&value.reviewSection&&value.reviewSection!=='report')q.set('review_section',value.reviewSection);
 if((value.page==='day'||value.page==='intraday')&&value.analysis!=='curves'&&value.analysis!=='models')q.set('analysis',value.analysis);
 return '/?'+q.toString();
}
