export const cutoffClock=(value:string)=>cutoffLocal(value).includes('T')?cutoffLocal(value).slice(11,16):value;
export function cutoffLocal(value:string){
 if(!value.includes('T'))return value;
 if(/(?:Z|[+-]\d{2}:\d{2})$/i.test(value)){const instant=new Date(value).getTime();return Number.isFinite(instant)?new Date(instant+8*3600000).toISOString().slice(0,16):'';}
 return value.slice(0,16);
}
export function cutoffQuery(value:string):Record<string,string>{
 return value.includes('T')?{cutoff_at:cutoffLocal(value)+':00+08:00'}:{until:value};
}
export function shiftBusinessCutoff(value:string,previousDay:string,nextDay:string){
 if(!value.includes('T'))return nextDay+'T'+value;
 if(!previousDay)return nextDay+'T12:00';
 const shift=new Date(nextDay+'T00:00:00Z').getTime()-new Date(previousDay+'T00:00:00Z').getTime();
 return new Date(new Date(cutoffLocal(value)+'Z').getTime()+shift).toISOString().slice(0,16);
}
export const cutoffMatches=(saved:string,current:string)=>cutoffLocal(saved)===cutoffLocal(current);
export function validBusinessCutoff(value:string){
 if(!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/.test(value))return false;
 const instant=new Date(value+'Z');
 return Number.isFinite(instant.getTime())&&instant.toISOString().slice(0,16)===value&&Number(value.slice(14,16))%15===0;
}
