import {useState} from 'react';
import {Pages} from './EnergyDetail';

export type CapacityEdit={start:string;available_capacity:string;dispatch_limit:string;basis:string};
export default function EnergyCapacityPeriods({starts,items,set,busy}:{starts:string[];items:CapacityEdit[];set:(value:CapacityEdit[])=>void;busy:boolean}){
 const [page,go]=useState(0);
 function change(start:string,field:keyof CapacityEdit,value:string){set(items.map(x=>x.start===start?{...x,[field]:value}:x));}
 return <section aria-label="分时容量与调度限制">
  <h3>分时限制</h3>
  {starts.slice(page*5,page*5+5).map(start=>{
   const item=items.find(x=>x.start===start);
   return <div key={start} className="review-business-fields">
    <label><input type="checkbox" disabled={busy} checked={!!item} onChange={e=>set(e.target.checked?[...items,{start,available_capacity:'',dispatch_limit:'',basis:''}]:items.filter(x=>x.start!==start))}/>{start.slice(11,16)} UTC 独立限制</label>
    {item&&<><label>可用容量 · MW<input type="number" min="0" step="any" disabled={busy} value={item.available_capacity} onChange={e=>change(start,'available_capacity',e.target.value)}/></label>
     <label>调度上限 · MW<input type="number" min="0" step="any" disabled={busy} value={item.dispatch_limit} onChange={e=>change(start,'dispatch_limit',e.target.value)}/></label>
     <label>时段依据<input disabled={busy} maxLength={1200} value={item.basis} onChange={e=>change(start,'basis',e.target.value)}/></label></>}
   </div>;
  })}
  <Pages total={starts.length} pages={Math.max(1,Math.ceil(starts.length/5))} page={page} set={go}/>
 </section>;
}
