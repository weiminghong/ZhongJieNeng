// A simulation is an explicit input context, never an implicit saved preference.
export const replaySession = typeof window === 'undefined' ? '' : new URLSearchParams(window.location.search).get('replay_session') || '';
export function replayApiPath(path:string,session=replaySession){
 return session&&path.startsWith('/api/v1/simulation/')?'/api/v1/replay/sessions/'+encodeURIComponent(session)+'/workbench/'+path.slice('/api/v1/simulation/'.length):path;
}
export function replayPageUrl(session=replaySession){return '/replay'+(session?'?session='+encodeURIComponent(session):'');}
export function replayBusinessUrl(session:string,day:string,cutoff:string){
 return '/?'+new URLSearchParams({source:'market:shandong',tab:'overview',date:day,cutoff_at:cutoff,replay_session:session});
}
export const replayStorageKey=(key:string)=>replaySession?key+':replay:'+replaySession:key;
