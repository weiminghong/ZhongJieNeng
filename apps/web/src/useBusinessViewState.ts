import {useState} from 'react';
import {replayStorageKey} from './replayContext';

export default function useBusinessViewState(key:string,allowed:string[],fallback:string){
 const storageKey=replayStorageKey(key);
 const read=()=>{const value=typeof sessionStorage==='undefined'?fallback:sessionStorage.getItem(storageKey)||fallback;return allowed.includes(value)?value:fallback;};
 const [saved,setSaved]=useState(()=>({key:storageKey,value:read()}));
 const value=saved.key===storageKey&&allowed.includes(saved.value)?saved.value:read();
 const change=(next:string)=>{if(!allowed.includes(next))return;if(typeof sessionStorage!=='undefined')sessionStorage.setItem(storageKey,next);setSaved({key:storageKey,value:next});};
 return [value,change] as const;
}
