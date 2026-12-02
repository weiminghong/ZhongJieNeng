export const cutoffClock=(value:string)=>value.includes('T')?value.slice(11,16):value;
export function cutoffLocal(value:string){
 if(!value.includes('T'))return value;
 if(value.endsWith('Z'))return new Date(new Date(value).getTime()+8*3600000).toISOString().slice(0,16);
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
