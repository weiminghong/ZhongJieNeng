import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {mkdirSync} from 'node:fs';
import {fileURLToPath} from 'node:url';
import path from 'node:path';
const require=createRequire(import.meta.url),root=fileURLToPath(new URL('../',import.meta.url));
const esbuild=require('../apps/web/node_modules/esbuild'),output=path.join(root,'runtime','simulation-version-comparison-fixture.cjs');mkdirSync(path.dirname(output),{recursive:true});
esbuild.buildSync({stdin:{contents:`import React from 'react';import {renderToStaticMarkup as render} from 'react-dom/server';import VersionComparison,{comparePlanVersions,VersionComparisonResult} from './SimulationVersionComparison';export {comparePlanVersions};export const rows=(result,showAll=false)=>render(<VersionComparisonResult result={result} showAll={showAll}/>);export const page=(detail)=>render(<VersionComparison detail={detail} chooseVersion={()=>{}}/>);`,resolveDir:path.join(root,'apps/web/src'),loader:'tsx'},outfile:output,bundle:true,platform:'node',format:'cjs',jsx:'automatic',logLevel:'silent'});
const {comparePlanVersions,rows,page}=require(output);
const advice=(id='p_private',extra={})=>({id:'a_private',point_id:id,run_id:'run_private',task_id:'pv_day_ahead_reference',name:'光伏日前',unit:'MW',slot:48,target_start:'2025-11-29T12:00:00+08:00',prediction:-5,reference_value:null,reference_reason:null,reason:'模型原始理由',...extra});
const previous={version:{id:'v_private_1',plan_id:'plan_private',version:1,day:'2025-11-29',logical_cutoff:'2025-11-29T12:00:00+08:00'},scope:{batch_id:'source_private'},candidates:[{id:'candidate_old',advice:[advice(),advice('unchanged',{slot:49,target_start:'2025-11-29T12:15:00+08:00'})]}],versions:[]};
const current={...previous,version:{...previous.version,id:'v_private_2',version:2,parent_id:'v_private_1'},candidates:[{id:'candidate_new',advice:[advice('p_private',{reference_value:0,reference_reason:'人工参考归零核对'}),advice('unchanged',{slot:49,target_start:'2025-11-29T12:15:00+08:00'})]}]};
const result=comparePlanVersions(current,previous);assert.equal(result.blocked,null);assert.equal(result.rows.length,2);assert.equal(result.rows[0].before,-5);assert.equal(result.rows[0].after,0);assert.equal(result.rows[0].delta,5);assert.equal(result.rows[0].reason,'人工参考归零核对');assert.equal(result.rows[1].changed,false);
const html=rows(result);assert.match(html,/采用值改变 1 处/);assert.match(html,/-5\.000/);assert.match(html,/0\.000/);assert.match(html,/人工参考归零核对/);assert.doesNotMatch(html,/run_private|p_private|candidate_new|source_private|模型原始理由/);assert.match(rows(result,true),/采用值未改变/);
for(const modified of [
 {...current,version:{...current.version,parent_id:'other'}},
 {...current,version:{...current.version,plan_id:'other'}},
 {...current,version:{...current.version,logical_cutoff:'2025-11-29T13:00:00+08:00'}},
 {...current,version:{...current.version,day:'2025-11-30'}},
 {...current,scope:{batch_id:'other'}},
 {...current,scope:undefined},
 {...current,candidates:[...current.candidates,...current.candidates]},
 ...['run_id','task_id','unit','slot','target_start','prediction'].map(key=>({...current,candidates:[{advice:[advice('p_private',{[key]:key==='slot'?52:key==='prediction'?-4:'different'})]}]})),
 {...current,candidates:[{advice:[advice('p_private',{reference_value:Infinity})]}]},
 {...current,candidates:[{advice:[advice(),advice()]}]},
]){const rejected=comparePlanVersions(modified,previous);assert.ok(rejected.blocked);assert.equal(rejected.rows.length,0);}
const partial=comparePlanVersions({...current,candidates:[{advice:[current.candidates[0].advice[0],advice('new_only')]}]},previous);assert.equal(partial.rows.length,1);assert.equal(partial.newOnly,1);assert.equal(partial.oldOnly,1);assert.match(rows(partial),/未混入比较/);
const noShared=comparePlanVersions({...current,candidates:[{advice:[advice('new_only')]}]},previous);assert.ok(noShared.blocked);assert.match(rows(noShared),/没有绑定同一预测执行/);
const first=page(previous);assert.match(first,/首版记录/);assert.doesNotMatch(first,/v_private_1|plan_private/);
const many={...current,candidates:[{advice:Array.from({length:96},(_,slot)=>advice('point_'+slot,{slot,target_start:'2025-11-29T'+String(Math.floor(slot/4)).padStart(2,'0')+':'+String(slot%4*15).padStart(2,'0')+':00+08:00',reference_value:slot}))}]};
const oldMany={...previous,candidates:[{advice:many.candidates[0].advice.map(a=>({...a,reference_value:null}))}]};const full=rows(comparePlanVersions(many,oldMany),true);assert.equal((full.match(/<tr>/g)||[]).length,13);assert.match(full,/共8页/);assert.doesNotMatch(full,/overflow-y|<details|<select/);
console.log('通过：父子版本按固定来源、时间、预测与单位比较；零负值、修改理由、独有建议隔离、失配阻断及独立分页。');
