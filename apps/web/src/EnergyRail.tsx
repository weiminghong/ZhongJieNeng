import {useEffect,useRef,useState,type ReactNode} from 'react';
import {ChevronDown,Handshake,Scale,LogOut,PanelLeftClose,PanelLeftOpen,TrendingUp,X} from 'lucide-react';
import {SolarMark} from './OverviewIcon';
import type {Account} from './AuthGate';
import type {EnergyPage} from './energyNavigation';

export type Ledger='contracts'|'execution';
export function ledgerFromURL():Ledger|null {
 const search=new URLSearchParams(location.search);
 const panel=search.get('panel');
 return search.get('page')==='plan'&&(panel==='contracts'||panel==='execution')?panel:null;
}
type Props={
 account:Account; logout:()=>Promise<void>; collapsed:boolean; toggle:()=>void;
 page:EnergyPage; ledger:Ledger|null; onLedger:(panel:Ledger)=>void;
 closeMenu:()=>void; main:ReactNode; forecasts:ReactNode; plan:ReactNode; review:ReactNode;
};

export default function EnergyRail({account,logout,collapsed,toggle,page,ledger,onLedger,closeMenu,main,forecasts,plan,review}:Props) {
 const forecastPage=page==='day'||page==='intraday';
 const [expanded,setExpanded]=useState(forecastPage);
 useEffect(()=>{if(forecastPage)setExpanded(true);},[forecastPage]);
 const compact=collapsed;
 function toggleTasks(){
  if(compact){toggle();setExpanded(true);}
  else setExpanded(v=>!v);
 }
 const shortName=Array.from(account.display_name.trim()).slice(0,1).join('').toUpperCase();
 return <aside id="energy-primary-navigation" className="energy-navigation" aria-label="工作台导航">
  <div className="energy-brand"><SolarMark/><div><strong>中节能</strong></div>
   <button className="mq-rail-toggle" type="button" aria-controls="energy-primary-navigation" aria-expanded={!collapsed} aria-label={collapsed?'展开导航':'收起导航'} title={collapsed?'展开导航':'收起导航'} onClick={toggle}>{collapsed?<PanelLeftOpen size={18}/>:<PanelLeftClose size={18}/>}</button>
   <button type="button" className="mq-close-menu" aria-label="关闭导航" onClick={closeMenu}><X size={20}/></button>
  </div>
  <nav aria-label="业务导航">
   {main}
   <span className="rail-heading">交易分析</span>
   <button type="button" className="mq-forecast-trigger" aria-controls="mq-tasks" aria-expanded={!compact&&expanded} aria-label="量价预测" title="量价预测" data-active={forecastPage} onClick={toggleTasks}><TrendingUp size={20}/><span>量价预测</span><ChevronDown size={16}/></button>
   <div id="mq-tasks" role="group" aria-label="核心预测" hidden={compact||!expanded}>{forecasts}</div>
   {plan}
   <button type="button" title="合同管理" aria-label="合同管理" aria-current={ledger==='contracts'?'page':undefined} onClick={()=>onLedger('contracts')}><Handshake size={20}/><span>合同管理</span></button>
   <button type="button" title="执行对账" aria-label="执行对账" aria-current={ledger==='execution'?'page':undefined} onClick={()=>onLedger('execution')}><Scale size={20}/><span>执行对账</span></button>
   {review}
  </nav>
  <div className="energy-navigation-foot">
   <div className="energy-account">
    <span className="mq-user" aria-hidden="true">{shortName}</span><span>{account.display_name}</span>
    <button title="退出登录" aria-label="退出登录" onClick={()=>void logout()}><LogOut size={18}/></button>
   </div>
  </div>
 </aside>;
}

export function useMobileRail(){
 const menu=useRef<HTMLDialogElement>(null);
 const [small,setSmall]=useState(()=>typeof matchMedia==='function'&&matchMedia('(max-width: 760px)').matches);
 useEffect(()=>{
  if(typeof matchMedia!=='function')return;
  const media=matchMedia('(max-width: 760px)');
  const resize=()=>{menu.current?.close();setSmall(media.matches);};
  media.addEventListener('change',resize);
  return()=>media.removeEventListener('change',resize);
 },[]);
 return {small,menu};
}
