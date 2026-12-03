import {useEffect,useState} from 'react';
import {cutoffMatches} from './simulationTime';
import {replayStorageKey} from './replayContext';

export type PredictionBinding={version:string;candidate:string;batch:string;cutoff:string};
export function bindingMatches(binding:PredictionBinding|null,cutoff:string,batch?:string){
 return !!binding&&cutoffMatches(binding.cutoff,cutoff)&&(!batch||binding.batch===batch);
}
export default function usePredictionBinding(day:string,cutoff:string,batch?:string){
 const key=replayStorageKey('simulation-binding:'+day);
 const [saved,setSaved]=useState<PredictionBinding|null>(()=>{
  try{const value=JSON.parse(sessionStorage.getItem(key)||'null');return value&&['version','candidate','batch','cutoff'].every(k=>typeof value[k]==='string')?value:null;}catch{return null;}
 });
 const binding=bindingMatches(saved,cutoff,batch)?saved:null;
 const clear=()=>{sessionStorage.removeItem(key);setSaved(null);};
 const pin=(value:PredictionBinding)=>{sessionStorage.setItem(key,JSON.stringify(value));setSaved(value);};
 useEffect(()=>{if(saved&&!binding)clear();},[saved,!!binding,key]);
 return {binding,pin,clear,scopeChanged:!!saved&&!binding};
}
