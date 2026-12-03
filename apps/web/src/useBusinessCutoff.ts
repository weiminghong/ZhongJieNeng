import {useEffect,useState} from 'react';
import {cutoffLocal,shiftBusinessCutoff} from './simulationTime';

export function restoredBusinessCutoff(value:string,previousDay:string,day:string){
 if(!day)return cutoffLocal(value);
 const prior=previousDay||day,local=cutoffLocal(value||'12:00');
 const previousDayStart=new Date(prior+'T00:00:00Z').getTime();
 if(local.includes('T')&&local.slice(0,10)<new Date(previousDayStart-86400000).toISOString().slice(0,10))return day+'T12:00';
 return shiftBusinessCutoff(local,prior,day);
}

export default function useBusinessCutoff(day:string,valueKey='simulation-cutoff',targetKey='simulation-cutoff-target'){
 const [saved,setSaved]=useState(()=>{
  const explicit=new URLSearchParams(location.search).get('cutoff_at');
  const previous=sessionStorage.getItem(targetKey)||day;
  return {day:day||previous,value:explicit?cutoffLocal(explicit):restoredBusinessCutoff(sessionStorage.getItem(valueKey)||'12:00',previous,day)};
 });
 // A date change derives its time before any child issues a request.
 const value=saved.day===day?saved.value:restoredBusinessCutoff(saved.value,saved.day,day);
 useEffect(()=>{if(!day)return;setSaved(prior=>prior.day===day&&prior.value===value?prior:{day,value});sessionStorage.setItem(valueKey,value);sessionStorage.setItem(targetKey,day);},[day,value,valueKey,targetKey]);
 return [value,(next:string)=>setSaved({day,value:next})] as const;
}
