/** Software fixtures only: target alignment and display projections, no model execution. */
import assert from 'node:assert/strict';
import {mkdtempSync,readFileSync,writeFileSync,rmSync} from 'node:fs';
import {tmpdir} from 'node:os';
import path from 'node:path';
import {fileURLToPath,pathToFileURL} from 'node:url';
import {createRequire} from 'node:module';

const root=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'..'),require=createRequire(import.meta.url);
const ts=require(path.join(root,'apps/web/node_modules/typescript'));
const temporary=mkdtempSync(path.join(tmpdir(),'energy-review-business-'));
const cases=[];
try{
 const source=readFileSync(path.join(root,'apps/web/src/energyReviewBusiness.ts'),'utf8');
 const output=ts.transpileModule(source,{compilerOptions:{target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.ESNext,verbatimModuleSyntax:true}}).outputText;
 const modulePath=path.join(temporary,'review.mjs');writeFileSync(modulePath,output);
 const {buildEnergyReviewBusiness,reviewBusinessStats}=await import(pathToFileURL(modulePath).href);
 const run=(name,check)=>{check();cases.push(name);};
 const clone=value=>JSON.parse(JSON.stringify(value));
 const at=hour=>'2025-01-01T'+String(hour).padStart(2,'0')+':00:00Z';
 function fixture(){
  const points=[0,1,2].map(i=>({start:at(i),end:at(i+1),baseline_pv:[10,20,30][i],updated_pv:[12,18,29][i],model_pv:[12,18,29][i],pv:[11,19,29][i],baseline_price:[90,210,20][i],updated_price:[195,105,23][i],model_price:[195,105,23][i],price:[196,104,23][i],spread:[105,-105,3][i],manual:{pv:{original:[12,18,29][i],value:[11,19,29][i],delta:[-1,1,0][i],reason:'明确软件夹具人工采用'},price:{original:[195,105,23][i],value:[196,104,23][i],delta:[1,-1,0][i],reason:'明确软件夹具价格采用'}}}));
  const samples=points.map((p,i)=>({...clone(p),pv_actual:[11,20,99][i],raw_pv_actual:[11,20,99][i],price_actual:[200,100,24][i],day_price_actual:[100,200,21][i],rt_price_actual:[200,100,24][i],spread_actual:[100,-100,3][i],power_residual_prediction:[2,-2,-1][i],power_residual_actual:[1,0,69][i],baseline_pv_error:null,updated_pv_error:null,reference_pv_error:null,price_error_parts:null}));
  const review={id:'software-review',plan_id:'software-plan',observed_until:at(2),samples,metrics:{pv:{count:2,model_mae:1.5,reference_mae:.5,change:-1},price:{count:2,model_mae:5,reference_mae:4,change:-1}},experience:null};
  const plan={id:'software-plan',source_id:'software-source',family_id:'software-family',bundle_id:'software-bundle',version:2,day:'2025-01-01',purpose:'intraday',mode:'reconstruction',cutoff_at:at(0),coverage_start:at(0),coverage_end:at(3),archive:{created_at:at(0),reason:'明确软件夹具归档'},points,reviews:[review],versions:[],evidence:[],comparison:[],experience_uses:[],analysis:{mode:'deterministic_tools_only',status:'explicit_tools_only',summary:'软件夹具',recommendations:[],risks:[],counterview:[]},money:{available:false,missing:['尚无真实权益、适用规则、计量与账单']}};
  return {plan,review};
 }
 const pair=(report,target,key)=>report.targets[target].pairs.find(p=>p.key===key);
 run('功率修订与人工采用在各自共同样本对同一实际',()=>{
  const {plan,review}=fixture(),r=buildEnergyReviewBusiness(plan,review),revision=pair(r,'power','revision'),manual=pair(r,'power','manual');
  assert.equal(revision.left.count,2);assert.equal(revision.left.mae,.5);assert.equal(revision.right.mae,1.5);assert.equal(revision.maeChange,1);assert.equal(revision.degraded,1);assert.equal(revision.unchanged,1);
  assert.equal(manual.left.mae,1.5);assert.equal(manual.right.mae,.5);assert.equal(manual.maeChange,-1);assert.equal(manual.improved,2);
 });
 run('日前自评与实时修订目标分离',()=>{
  const {plan,review}=fixture(),r=buildEnergyReviewBusiness(plan,review),day=pair(r,'day_price','self'),rt=pair(r,'rt_price','revision');
  assert.equal(day.left.mae,10);assert.equal(rt.left.mae,110);assert.equal(rt.right.mae,5);assert.equal(rt.maeChange,-105);assert.notEqual(rt.maeChange,rt.right.mae-day.left.mae);
  assert.equal(pair(r,'spread','self').left.mae,5);
 });
 run('日前与价差误差分解及原预测人工差量',()=>{
  const {plan,review}=fixture(),r=buildEnergyReviewBusiness(plan,review),point=r.targets.rt_price.rows[0];
  assert.equal(point.dayError,-10);assert.equal(point.spreadError,5);assert.equal(point.updatedError,-5);assert.equal(point.decomposition,'available');assert.equal(point.manualDelta,1);
  assert.equal(r.targets.power.rows[0].residual,2);assert.equal(r.targets.power.rows[0].manualDelta,-1);assert.equal(r.targets.power.rows[0].dayError,null);
 });
 run('未来数值虽存在也不提前揭示',()=>{
  const {plan,review}=fixture(),r=buildEnergyReviewBusiness(plan,review),point=r.targets.power.rows[2];
  assert.equal(point.actual,null);assert.match(point.reason,/尚未到完整观察/);assert.equal(pair(r,'power','revision').left.count,2);
 });
 run('无共同样本不显示零误差',()=>{
  const {plan,review}=fixture();review.observed_until='2025-01-01T00:59:00Z';const r=buildEnergyReviewBusiness(plan,review),m=pair(r,'power','revision');
  assert.equal(m.left.count,0);assert.equal(m.left.mae,null);assert.equal(m.left.rmse,null);assert.equal(m.left.bias,null);assert.equal(m.maeChange,null);
 });
 run('旧日内快照不能拿实时实际补日前或价差',()=>{
  const {plan,review}=fixture();for(const s of review.samples){delete s.day_price_actual;delete s.rt_price_actual;delete s.spread_actual;}
  const r=buildEnergyReviewBusiness(plan,review);assert.equal(pair(r,'day_price','self').left.count,0);assert.equal(pair(r,'rt_price','revision').left.count,2);assert.equal(pair(r,'spread','self').left.count,0);
 });
 run('缺值及重复时段不任选一条或补零',()=>{
  const {plan,review}=fixture();review.samples=[clone(review.samples[0]),clone(review.samples[0])];const r=buildEnergyReviewBusiness(plan,review);
  assert.equal(pair(r,'power','revision').left.count,0);assert.match(r.targets.power.rows[0].reason,/重复/);assert.equal(r.targets.power.rows[1].actual,null);
 });
 run('跨归档及参考值错配拒绝使用',()=>{
  const {plan,review}=fixture();const wrong=clone(review);wrong.plan_id='another-plan';assert.equal(buildEnergyReviewBusiness(plan,wrong).state,'mismatch');
  review.samples[0].model_pv=999;assert.match(buildEnergyReviewBusiness(plan,review).targets.power.rows[0].reason,/归档不一致/);
 });
 run('未选快照不自动改为最新',()=>{
  const {plan}=fixture(),r=buildEnergyReviewBusiness(plan,null);assert.equal(r.state,'no_review');assert.equal(r.targets.power.actualCount,0);assert.equal(pair(r,'power','revision').left.mae,null);
 });
 run('未归档不作已采用复盘',()=>{
  const {plan,review}=fixture();plan.archive=null;const r=buildEnergyReviewBusiness(plan,review);assert.equal(r.state,'unarchived');assert.equal(r.research.ready,false);
 });
 run('仅出现真实有样本的阶段，不按12/18/24造记录',()=>{
  const {plan,review}=fixture(),twelve={...clone(review),id:'twelve',observed_until:at(12)},eighteen={...clone(review),id:'empty-eighteen',observed_until:at(18),samples:[]},end={...clone(review),id:'end-day',observed_until:'2025-01-02T00:00:00Z'};
  plan.reviews=[twelve,eighteen,end];const r=buildEnergyReviewBusiness(plan,twelve);assert.equal(r.stages.length,2);assert.deepEqual(r.stages.map(s=>s.name),['12:00观察快照','24:00观察快照']);assert.equal(r.stages[0].id,'twelve');assert.equal(r.stages[0].selected,true);
  const other={...clone(twelve),id:'same-time-policy'};plan.reviews.push(other);const none=buildEnergyReviewBusiness(plan,null);assert.equal(none.stages[0].id,null);assert.equal(none.stages[0].snapshotCount,2);
 });
 run('零价差单列中性，非零小价差不默认筛除',()=>{
  const {plan,review}=fixture();review.observed_until=at(3);plan.points[0].spread=review.samples[0].spread=.0001;review.samples[0].spread_actual=.0002;
  plan.points[1].spread=review.samples[1].spread=0;review.samples[1].spread_actual=0;plan.points[2].spread=review.samples[2].spread=-1;review.samples[2].spread_actual=-2;
  const d=buildEnergyReviewBusiness(plan,review).targets.spread.direction;assert.equal(d.neutral,1);assert.equal(d.count,2);assert.equal(d.correct,2);assert.equal(d.accuracy,100);
 });
 run('负价格保留，误差有符号且非有限值不配对',()=>{
  const s=reviewBusinessStats([{prediction:-5,actual:-3},{prediction:0,actual:-2}]);assert.equal(s.count,2);assert.equal(s.mae,2);assert.equal(s.rmse,2);assert.equal(s.bias,0);
  const missing=reviewBusinessStats([{prediction:Infinity,actual:1}]);assert.equal(missing.count,0);assert.equal(missing.mae,null);
 });
 run('真实零误差与无样本分开',()=>{
  assert.deepEqual(reviewBusinessStats([{prediction:0,actual:0}]),{count:1,mae:0,rmse:0,bias:0});
  const {plan,review}=fixture();for(let i=0;i<plan.points.length;i++){plan.points[i].spread=0;review.samples[i].spread=0;review.samples[i].spread_actual=0;}review.observed_until=at(3);
  const d=buildEnergyReviewBusiness(plan,review).targets.spread.direction;assert.equal(d.count,0);assert.equal(d.neutral,3);assert.equal(d.accuracy,null);
 });
 run('观察截止缺少时区不按浏览器时区猜测',()=>{
  const {plan,review}=fixture();review.observed_until='2025-01-01T02:00:00';assert.equal(buildEnergyReviewBusiness(plan,review).state,'mismatch');
 });
 run('正式金额一律不补0也不累计研究回执',()=>{
  const {plan,review}=fixture();plan.money={available:true,missing:[]};const r=buildEnergyReviewBusiness(plan,review);assert.ok(r.formalAmounts.every(a=>a.value===null));assert.ok(r.settlement.some(i=>i.name.includes('计量')&&i.state==='missing'));assert.equal(r.research.powerIntervals,3);assert.equal(r.research.priceIntervals,3);
 });
 run('投影不改归档或旧快照',()=>{
  const {plan,review}=fixture(),before=JSON.stringify({plan,review});buildEnergyReviewBusiness(plan,review);assert.equal(JSON.stringify({plan,review}),before);
 });
 console.log(JSON.stringify({passed:true,software_fixture:true,model_execution:false,cases:cases.length,checks:cases},null,2));
}finally{
 const expectedRoot=path.resolve(tmpdir())+path.sep,resolved=path.resolve(temporary);
 if(!resolved.startsWith(expectedRoot)||!path.basename(resolved).startsWith('energy-review-business-'))throw new Error('Temporary test path check failed');
 rmSync(resolved,{recursive:true,force:true});
}
