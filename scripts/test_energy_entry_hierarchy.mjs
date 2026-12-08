import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {mkdirSync} from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
const root=fileURLToPath(new URL('../',import.meta.url)),require=createRequire(import.meta.url),modules=process.env.CECEP_WEB_NODE_MODULES||path.join(root,'apps/web/node_modules');
const sourceRoot=process.env.CECEP_UI_TEST_SOURCE||root;
const esbuild=require(path.join(modules,'esbuild')),output=path.join(root,'runtime/energy-entry-hierarchy-test.cjs');mkdirSync(path.dirname(output),{recursive:true});
esbuild.buildSync({stdin:{contents:`import React from 'react';import {renderToStaticMarkup} from 'react-dom/server';import Time from './EnergyTimeContext';import Home from './EnergyLinkedHome';import Detail from './EnergySelectedMetrics';import Models from './EnergySimulationModels';import Basis from './EnergyForecastBasis';export {simulationPhaseLabel} from './energySimulationPresentation';export {readEnergyNavigation,energyURL} from './energyNavigation';export const time=(wallClock?:any)=>renderToStaticMarkup(<Time wallClock={wallClock} day="2025-12-31" cutoff="2026-01-01T00:00:00Z" changeDay={()=>{}} scope="模拟已结束"/>);export const home=(ctx:any,warnings:any[]=[],module:any="pv_update")=>renderToStaticMarkup(<Home ctx={ctx} activeModule={module} selected={ctx.points[0].start} choose={()=>{}} selectTask={()=>{}} navigate={()=>{}} openPlan={()=>{}} dayWarnings={warnings} intradayWarnings={warnings}/>);export const detail=(ctx:any)=>renderToStaticMarkup(<Detail ctx={ctx} start={ctx.points[0].start} module="pv_update" kind="current" warnings={[]} loading={false} error="" openInputs={()=>{}}/>);export const models=(ctx:any,canControl:boolean)=>renderToStaticMarkup(<Models ctx={ctx} module="pv_update" canControl={canControl} changed={()=>{}}/>);export const basis=(ctx:any)=>renderToStaticMarkup(<Basis ctx={ctx} module="pv_update" selected={ctx.points[0].start} choose={()=>{}}/>);`,resolveDir:path.join(sourceRoot,'apps/web/src'),loader:'tsx'},outfile:output,bundle:true,platform:'node',format:'cjs',jsx:'automatic',loader:{'.css':'empty'},nodePaths:[modules],logLevel:'silent'});
const m=require(output),start='2025-12-31T20:00:00Z';
const point={start,end:'2025-12-31T21:00:00Z',hour:'20:00',source_row:1,actual_visible:true,pv_comparison:80,observation_values:{dam_lmp:30,rt_lmp:35,rt_minus_da_lmp:5},values:{},predictions:{pv_day:{value:100},pv_update:{value:90,correction:-10},price_day:{value:30},price_update:{value:40,correction:10}}};
const ctx={source_id:'private_fixture',source_name:'明确的软件夹具',day:'2025-12-31',cutoff:'2026-01-01T00:00:00Z',mode:'reconstruction',context_key:'fixture_only',points:[point],coverage:['pv_day','pv_update','price_day','price_update'].map(key=>({key,count:1,expected:24,run_id:'fixed_'+key})),plans:Array.from({length:4},(_,i)=>({id:'draft_'+i,family_id:'family_'+i,version:1,archived_at:null,reviews:0})),simulation:{id:'fixture_simulation',round:1,state:'ended',paused:true,successful_model_calls:4,model_results:{}}};
const time=m.time();assert.equal((time.match(/type="date"/g)||[]).length,1);assert.doesNotMatch(time,/<button|energy-time-market|CAISO|美元|预测计划/);assert.match(time,/2026-01-01 00:00/);
const home=m.home(ctx);assert.doesNotMatch(home,/待核对|待复盘|无方案待办|风险 0|缺项 0|预测运行操作|本轮输入|本轮风险与缺项统计/);assert.equal((home.match(/data-function=/g)||[]).length,4);
assert.doesNotMatch(m.detail(ctx),/<button|本轮输入|data-detail-entry/);
const warning={key:'warning',rule:'lower_power_higher_price',start,end:point.end,name:'出力下调且价格上行',text:'软件夹具条件',state:'attention',transition:'new',requires_human:true};
assert.doesNotMatch(m.home(ctx,[warning]),/类风险需关注|类预测资料缺项|详情在所选时段右栏查看|energy-home-risk-status/);assert.match(m.home(ctx,[warning]),/查看风险/);assert.doesNotMatch(m.home({...ctx,simulation:undefined},[warning]),/类风险需关注/);
const operations=m.models(ctx,true);assert.doesNotMatch(operations,/启用新预测计划|重新模拟这一天|确认归档/);assert.match(m.models({...ctx,simulation:{...ctx.simulation,state:'failed'}},true),/重试本次预测/);assert.doesNotMatch(m.models({...ctx,simulation:{...ctx.simulation,state:'failed'}},false),/重试本次预测/);
const basis=m.basis(ctx);assert.match(basis,/aria-label="当前时段预测依据"/);assert.match(basis,/20:00时段/);assert.doesNotMatch(basis,/role="dialog"|aria-modal|确认归档|本轮输入/);
assert.equal(m.simulationPhaseLabel(ctx.simulation),'模拟已结束');assert.equal(m.simulationPhaseLabel({...ctx.simulation,state:'blocked'}),'预测资料缺项');assert.equal(m.simulationPhaseLabel(undefined),'历史回看');
assert.equal(m.readEnergyNavigation('?page=intraday&day=2025-12-31&task=pv_update&analysis=basis&hour=20').analysis,'basis');
console.log('通过：总览不把草稿当待办，顶部不放重跑控制，预测依据跟随固定时段，重新模拟与人工方案分开，读者权限没有重跑入口。');

const modes=[{name:'historical',simulation:undefined},{name:'simulation',simulation:ctx.simulation},{name:'wall-clock-current',simulation:{...ctx.simulation,wall_clock:{is_current_cycle:true}}},{name:'wall-clock-history',simulation:{...ctx.simulation,wall_clock:{is_current_cycle:false}}}];
for(const mode of modes)for(const module of ['pv_day','pv_update','price_day','price_update']){
 const html=m.home({...ctx,simulation:mode.simulation},[warning],module);
 assert.doesNotMatch(html,/本轮逐时数值|历史逐时记录|逐时量价数值|energy-linked-table|数值对象|明细翻页/,'总览底部回退：'+mode.name+'/'+module);
 assert.doesNotMatch(html,/类风险需关注|类预测资料缺项|详情在所选时段右栏查看|energy-home-risk-status/);assert.match(html,/data-record-kind=/);assert.match(html,/选中小时详情/);assert.match(html,/功率联动图/);assert.match(html,/价格联动图/);
}
const beijingHeader=m.time({beijing_now:'2026-12-05T01:22:54+08:00',is_current_cycle:true});
assert.match(beijingHeader,/资料日（UTC）/);assert.match(beijingHeader,/value="2025-12-31"/);assert.match(beijingHeader,/运行时间.*北京时间/);assert.match(beijingHeader,/2026/);assert.match(beijingHeader,/01:22:54/);assert.doesNotMatch(beijingHeader,/energy-time-scope|结果查看方式|本轮运行|历史回看/);assert.doesNotMatch(beijingHeader,/启用.*计划|本轮逐时数值/);
assert.equal(m.readEnergyNavigation('?page=day&day=2025-12-31&analysis=models').analysis,'curves','已取消的预测运行链接回到量价结果');
assert.equal(m.readEnergyNavigation('?page=intraday&day=2025-12-31&analysis=risk').analysis,'risk','同点右栏风险仍可恢复');
