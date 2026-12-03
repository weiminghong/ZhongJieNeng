// Every business request resolves one explicit source context.
const inputQuery=typeof window==='undefined'?new URLSearchParams():new URLSearchParams(window.location.search);
export const replaySession=inputQuery.get('replay_session')||'';
export const liveMode=typeof window!=='undefined'&&!replaySession&&(inputQuery.get('data_mode')==='live'||(!inputQuery.has('data_mode')&&!['date','model','record','history','workspace','ml_model','ml_prediction'].some(k=>inputQuery.has(k))&&(!inputQuery.get('source')||inputQuery.get('source')==='market:shandong')&&(!inputQuery.get('tab')||['overview','raw','forecast','intraday','plan','review','runtime'].includes(inputQuery.get('tab')!))));
export function replayApiPath(path:string,session=replaySession){
 if(session&&path.startsWith('/api/v1/simulation/'))return '/api/v1/replay/sessions/'+encodeURIComponent(session)+'/workbench/'+path.slice('/api/v1/simulation/'.length);
 return liveMode&&path.startsWith('/api/v1/simulation/')?'/api/v1/replay/live/workbench/'+path.slice('/api/v1/simulation/'.length):path;
}
export function replayPageUrl(session=replaySession){return '/replay'+(session?'?session='+encodeURIComponent(session):'?mode=historical');}
export function replayBusinessUrl(session:string,day:string,cutoff:string){return '/?'+new URLSearchParams({source:'market:shandong',tab:'overview',date:day,cutoff_at:cutoff,replay_session:session});}
export const replayStorageKey=(key:string)=>replaySession?key+':replay:'+replaySession:liveMode?key+':continuous':key;
