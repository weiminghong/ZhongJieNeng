import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {mkdirSync} from 'node:fs';
import {fileURLToPath} from 'node:url';
import path from 'node:path';
const root=fileURLToPath(new URL('../',import.meta.url)),require=createRequire(import.meta.url),modules=process.env.CECEP_WEB_NODE_MODULES||path.join(root,'apps/web/node_modules');
const esbuild=require(path.join(modules,'esbuild'));mkdirSync(path.join(root,'runtime'),{recursive:true});
const output=path.join(root,'runtime/home-overview-regression.cjs');
esbuild.buildSync({stdin:{contents:`export * from './energyHomeOverview';import React from 'react';import {renderToStaticMarkup} from 'react-dom/server';import Home from './EnergyLinkedHome';export const render=(ctx:any,module:any,selected:string,warnings:any[]=[])=>renderToStaticMarkup(<Home ctx={ctx} activeModule={module} selected={selected} choose={()=>{}} selectTask={()=>{}} navigate={()=>{}} openPlan={()=>{}} dayWarnings={warnings} intradayWarnings={warnings}/>);`,resolveDir:path.join(root,'apps/web/src'),loader:'tsx'},outfile:output,bundle:true,platform:'node',format:'cjs',jsx:'automatic',loader:{'.css':'empty'},nodePaths:[modules],logLevel:'silent'});
const m=require(output),point={start:'2025-12-31T00:00:00+00:00',end:'2025-12-31T01:00:00+00:00',hour:'00:00',source_row:1,actual_visible:true,pv_comparison:0,values:{solar_da_forecast_mw:88,solar_actual_mw:999},field_availability:{solar_actual_mw:{available:true}},observation_values:{solar_actual_mw:0,dam_lmp:-5,rt_lmp:-3,rt_minus_da_lmp:2},predictions:{pv_day:{value:0,raw:0,baseline:null,correction:null},pv_update:{value:0,raw:0,baseline:0,correction:0},price_day:{value:-4,raw:-4,baseline:null,correction:null},price_update:{value:-2,raw:2,baseline:-4,correction:2}}};
const ctx={source_id:'private-source-never-display',source_name:'显式软件夹具',day:'2025-12-31',cutoff:'2025-12-31T01:00:00Z',mode:'reconstruction',points:[point],coverage:m.homeTasks.map(t=>({key:t.key,count:1,expected:24,reason:'明确的输入缺项'})),plans:[]};
const before=structuredClone(ctx);
assert.equal(m.homeReading(point,'pv_day').value,0);assert.equal(m.homeReading(point,'pv_day').actual,0);
assert.equal(m.homeReading(point,'price_day').value,-4);assert.equal(m.homeReading(point,'price_day').actual,-5);
assert.equal(m.homeReading(point,'price_update').value,2);assert.equal(m.homeReading(point,'price_update').actual,2);
assert.equal(m.homeSelectedReading(point,'price_update','level').value,-2);assert.equal(m.homeSelectedReading(point,'price_update','level').actual,-3);assert.equal(m.homeSeries(ctx,'price',true,true)[2].values[0],-3);assert.equal(m.homeSourcePower(point),88);assert.equal(m.homeSeries(ctx,'power')[0].values[0],0);assert.equal(m.homeSeries(ctx,'power')[2].values[0],88);
const missing={...point,predictions:{pv_day:null,pv_update:null,price_day:null,price_update:null}};
assert.equal(m.homeReading(missing,'pv_day').value,null);assert.equal(m.homeSeries({...ctx,points:[missing]},'power')[0].values[0],null,'源预报不补模型值');
const hidden={...point,actual_visible:false,pv_comparison:null,observation_values:{},field_availability:{solar_actual_mw:{available:false}}};
assert.equal(m.homeReading(hidden,'pv_day').actual,null);assert.equal(m.homeReading(hidden,'pv_day').state,'not_revealed');assert.equal(m.homeReading(hidden,'price_update').actual,null);
assert.equal(m.homeSourcePower({...point,field_availability:{solar_da_forecast_mw:{available:false}}}),null);
assert.equal(m.homePoint(ctx,'2025-12-31T08:00:00+08:00'),point);assert.equal(m.homePoint(ctx,'2026-01-01T00:00:00Z'),undefined);
assert.equal(m.homeFacts(ctx).complete,0);assert.equal(m.homeFacts(ctx).elapsed,1);assert.equal(m.homeCoverage(ctx,'pv_day').count,1);
for(const module of m.homeTasks.map(t=>t.key)){
 const html=m.render(ctx,module,point.start);assert.match(html,/data-home-design="task-overview"/);assert.match(html,/量价时序/);assert.match(html,/同一小时核对/);assert.match(html,/四项核心功能/);if(module.startsWith('pv'))assert.match(html,/0\.00/);assert.doesNotMatch(html,/private-source-never-display|solar_actual_mw|<table|energy-linked-table|逐时明细|预计收益/);
 assert.equal((html.match(/class="energy-chart"/g)||[]).length,2);
}
const warning={key:'private-risk',name:'显式当前风险',text:'仅用于软件验证',start:point.start,end:point.end,state:'attention',requires_human:true,transition:'new'};
assert.doesNotMatch(m.render(ctx,'pv_day',point.start,[warning]),/显式当前风险|查看风险/);
assert.match(m.render({...ctx,simulation:{id:'software-cycle',round:1,historical_outputs_used:false}},'pv_day',point.start,[warning]),/显式当前风险|查看风险/);
const blank=m.render({...ctx,points:[],plans:[],coverage:[]},'pv_day','');assert.match(blank,/暂无可绘制数值/);assert.doesNotMatch(blank,/最近方案|当前关注/);assert.deepEqual(ctx,before);
console.log('通过：新首页分层结构、同小时四任务、源预报独立、真实零与负价、未揭示不借原值、UTC等价时点、历史风险隔离和全缺项状态。');

const fixed={...ctx,day_ahead_baseline:{name:'原保存固定基线'}};assert.equal(m.homeCoverage(fixed,'pv_update').unloaded,true);assert.equal(m.homeFacts(fixed).loaded,2);assert.match(m.render(fixed,'pv_day',point.start),/原保存固定基线/);assert.doesNotMatch(m.render(fixed,'pv_day',point.start),/切换查看/);
