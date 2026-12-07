import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {mkdirSync} from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
const root=fileURLToPath(new URL('../',import.meta.url)),require=createRequire(import.meta.url);
const modules=process.env.CECEP_WEB_NODE_MODULES||path.join(root,'apps/web/node_modules');
const esbuild=require(path.join(modules,'esbuild'));
mkdirSync(path.join(root,'runtime'),{recursive:true});
const output=path.join(root,'runtime/energy-forecast-presentation-test.cjs');
esbuild.buildSync({stdin:{contents:`export * from './energyForecastPresentation';export {hasIsolatedPoint} from './EnergyCharts';import React from 'react';import {renderToStaticMarkup} from 'react-dom/server';import Detail from './EnergyPointDetail';import Forecast from './EnergyLinkedForecast';import Home from './EnergyLinkedHome';import TaskSummary from './EnergyForecastSummary';import Summary from './EnergyPlanSummary';export const renderTaskSummary=(ctx:any,module:any)=>renderToStaticMarkup(<TaskSummary ctx={ctx} module={module} selected={ctx.points[0].start}/>);export const renderDetail=(ctx:any,module:any)=>renderToStaticMarkup(<Detail linked ctx={ctx} start={ctx.points[0].start} module={module} openRelated={()=>{}}/>);export const renderForecast=(ctx:any,module:any,hourlyDetails=false)=>renderToStaticMarkup(<Forecast hourlyDetails={hourlyDetails} ctx={ctx} selected={ctx.points[0].start} module={module} choose={()=>{}}/>);export const renderHome=(ctx:any,module:any)=>renderToStaticMarkup(<Home ctx={ctx} activeModule={module} selected={ctx.points[0].start} choose={()=>{}} selectTask={()=>{}} navigate={()=>{}} openPlan={()=>{}} dayWarnings={[]} intradayWarnings={[]}/>);export const renderAdvice=(plan:any)=>renderToStaticMarkup(<Summary plan={plan} curve={null} selected={plan.points[0].start} choose={()=>{}} show={()=>{}} reanalyse={()=>{}} reanalysisDisabled={false}/>);`,resolveDir:path.join(root,'apps/web/src'),loader:'tsx'},outfile:output,bundle:true,platform:'node',format:'cjs',jsx:'automatic',loader:{'.css':'empty'},logLevel:'silent',nodePaths:[modules]});
const m=require(output);
const point={start:'2025-12-31T20:00:00Z',end:'2025-12-31T21:00:00Z',hour:'20:00',source_row:10,actual_visible:true,pv_comparison:0,values:{},observation_values:{dam_lmp:70,rt_lmp:90,rt_minus_da_lmp:20},predictions:{pv_day:{value:100,raw:100,baseline:null,correction:null},pv_update:{value:100,raw:0,baseline:100,correction:0},price_day:{value:50,raw:50,baseline:null,correction:null},price_update:{value:60,raw:10,baseline:50,correction:10}}};
const before=structuredClone(point);
assert.equal(m.forecastReading(point,'pv_update').correction,0);
assert.equal(m.forecastReading(point,'pv_update').current,100);
assert.equal(m.forecastReading(point,'pv_day').actual,0);
assert.equal(m.forecastReading(point,'price_day').current,50);
assert.equal(m.forecastReading(point,'price_day').actual,70);
assert.equal(m.forecastReading(point,'price_update').current,10);
assert.equal(m.forecastReading(point,'price_update').actual,20);
assert.equal(m.forecastReading({...point,actual_visible:false},'price_update').actual,null);
assert.equal(m.forecastReading({...point,actual_visible:false},'pv_update').actual,null);
const zero={...point,predictions:{...point.predictions,price_update:{value:50,raw:0,baseline:50,correction:0}}};
assert.equal(m.forecastReading(zero,'price_update').current,0);
assert.deepEqual(point,before);
const ctx={source_id:'private_source',source_name:'显式软件夹具',day:'2025-12-31',cutoff:'2026-01-01T00:00:00Z',mode:'reconstruction',points:[point],coverage:[],plans:[]};
const detail=m.renderDetail(ctx,'price_update');
assert.match(detail,/预测价差/);assert.match(detail,/10\.00/);assert.match(detail,/实时价格参考/);assert.match(detail,/60\.00/);
assert.doesNotMatch(detail,/原始数据分组|private_source|rt_minus_da_lmp/);
assert.equal((detail.match(/data-detail-entry="inputs"/g)||[]).length,0);
assert.doesNotMatch(detail,/本轮输入|待核对/);
assert.doesNotMatch(detail,/查看关联基础数据|关联基础数据/);
const advice=m.renderAdvice({purpose:'intraday',points:[{...point,baseline_pv:100,updated_pv:100,baseline_price:50,updated_price:60,spread:10}],evidence:[],analysis:{mode:'deterministic_tools_only',status:'provider_failed',manual_revision:true,material_excluded:true,recommendations:[]}});
assert.equal((advice.match(/按本版采用值重新研判/g)||[]).length,1);
assert.equal((advice.match(/完整研判与依据/g)||[]).length,1);
assert.doesNotMatch(advice,/按当前值更新建议|按业务数据重新分析|重试文字分析|文字分析状态与依据/);
for(const module of ['pv_day','pv_update','price_day','price_update']){
  const html=m.renderForecast(ctx,module);assert.equal((html.match(/class="energy-chart"/g)||[]).length,2);assert.doesNotMatch(html,/<table|本轮逐时数值|历史逐时记录|逐时明细/);assert.match(html,/功率联动图/);assert.match(html,/价格联动图/);assert.doesNotMatch(html,/当前预测结果内容/);assert.equal((html.match(/>价格<\/button>/g)||[]).length,module.endsWith('update')?1:0);assert.equal((html.match(/>价差<\/button>/g)||[]).length,module.endsWith('update')?1:0);assert.match(html,new RegExp(m.forecastUnit(module).replace('/','\\/')));
}
console.log('通过：首页和四任务共用量价双图与同点详情，零修正和零实际保留，价差／实时加回不混，未来实际不露出，主图与同点详情口径一致。');

assert.equal(m.hasIsolatedPoint([null,0,null]),true);
assert.equal(m.hasIsolatedPoint([2]),true);
assert.equal(m.hasIsolatedPoint([null,null]),false);
assert.equal(m.hasIsolatedPoint([1,2,3]),false);
const hiddenPower={...point,pv_comparison:null,field_availability:{solar_actual_mw:{available:false},dam_lmp:{available:true}},observation_values:{dam_lmp:0}};
assert.equal(m.actualAvailability(hiddenPower,'solar_actual_mw'),'not_revealed');
assert.equal(m.actualAvailability(hiddenPower,'dam_lmp'),'available');
assert.equal(m.actualAvailability({...hiddenPower,pv_comparison:0,field_availability:{solar_actual_mw:{available:true}}},'solar_actual_mw'),'available');
console.log('新增通过：孤立预测点与真实零可见；日前出清已知不会把未来功率误标为缺失。');

for(const scope of [ctx,{...ctx,simulation:{id:'explicit-software-cycle',day:ctx.day}}]){
  for(const module of ['pv_day','pv_update','price_day','price_update']){
    const home=m.renderHome(scope,module);
    assert.doesNotMatch(home,/本轮逐时数值|历史逐时记录|逐时明细|energy-linked-table|明细翻页/);
    assert.equal((home.match(/class="energy-chart"/g)||[]).length,2);
    assert.match(home,/四项核心功能/);
    assert.doesNotMatch(m.renderForecast(scope,module),/<table|本轮逐时数值|历史逐时记录|逐时明细/);
  }
}
console.log('首页四种任务和四核心入口在历史／当前轮次均不含逐时表或开关，曲线与同点详情保留。');
for(const module of ['pv_day','pv_update','price_day','price_update'])for(const legacy of [false,true]){
 const html=m.renderForecast(ctx,module,legacy);
 assert.doesNotMatch(html,/本轮逐时数值|历史逐时记录|逐时量价数值|energy-linked-table|数值对象|明细翻页/);
 assert.equal((html.match(/class="energy-chart"/g)||[]).length,2);
}

const spreadSummary=m.renderTaskSummary({...ctx,coverage:[{key:'price_update',count:1,expected:24}]},'price_update');
assert.match(spreadSummary,/预测价差<\/dt><dd>10\.00/);assert.match(spreadSummary,/保存结果覆盖/);assert.doesNotMatch(spreadSummary,/准确率|已执行完成/);
assert.match(m.renderTaskSummary({...ctx,points:[zero]},'price_update'),/预测价差<\/dt><dd>0\.00/);
assert.match(m.renderTaskSummary({...ctx,points:[{...point,predictions:{...point.predictions,price_update:null}}]},'price_update'),/预测价差<\/dt><dd>—/);
assert.match(m.renderTaskSummary({...ctx,cutoff:point.start,simulation:{id:'explicit-software-summary'}},'pv_day'),/可配对实绩<\/dt><dd>0<small>/);
assert.deepEqual(point,before);
console.log('通过：逐页任务摘要保留真实零、缺值、直接价差与观察截止，不把保存覆盖称为本轮执行完成。');