export type AgentScope={source_id:string;day:string;cutoff:string;mode:string;context_key:string;purpose:string;bundle_id?:string;selected_start?:string;plan_id?:string;review_id?:string};
export type AgentStep={name:string;state:string;selection?:string;elapsed_ms?:number;facts:{name:string;value:number|null;unit:string;start:string|null}[]};
export function agentCompletion(data:{status:string;problem?:string|null;steps:AgentStep[]}){
 const unfinished=data.steps.filter(s=>/未执行|未完成|预算|上限/.test(s.state)||s.name.includes('未继续执行')),missing=data.steps.filter(s=>s.state.includes('缺项'));
 if(data.status==='failed')return {label:'研判未完成',tone:'error',unfinished,missing,ended:true};
 if(data.status==='succeeded'||data.status==='tools_only'){
  if(unfinished.length||data.problem)return {label:'本轮已结束，核查未完成',tone:'warning',unfinished,missing,ended:true};
  if(data.status==='tools_only')return {label:'工具核对已结束 · 大模型未启用',tone:'neutral',unfinished,missing,ended:true};
  return {label:missing.length?'研判已形成，存在资料缺项':'本轮研判已形成',tone:missing.length?'warning':'success',unfinished,missing,ended:true};
 }
 return {label:'正在核查当前业务',tone:'neutral',unfinished,missing,ended:false};
}
export function agentScopeMatches(actual:AgentScope,expected:AgentScope){
 for(const k of ['source_id','day','mode','context_key','purpose','plan_id','review_id','bundle_id'] as const)if((actual[k]||'')!==(expected[k]||''))return false;
 return Date.parse(actual.cutoff)===Date.parse(expected.cutoff)&&Date.parse(actual.selected_start||'')===Date.parse(expected.selected_start||'');
}
export function agentScopeStorage(scope:AgentScope,skill:string,module:string){return 'cecep-energy-agent-context:'+JSON.stringify([scope.context_key,scope.bundle_id||'',scope.plan_id||'',scope.review_id||'',scope.selected_start||'',skill,module]);}
