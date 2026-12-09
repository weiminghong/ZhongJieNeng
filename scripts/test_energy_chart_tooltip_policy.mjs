import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {readFileSync,readdirSync,mkdirSync} from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
if(process.platform!=='linux')throw Error('请在服务器候选检查。');
const root=fileURLToPath(new URL('../',import.meta.url)),require=createRequire(import.meta.url),modules=process.env.CECEP_WEB_NODE_MODULES||path.join(root,'apps/web/node_modules'),output=path.join(root,'runtime/chart-tooltip-policy-test.cjs');
mkdirSync(path.dirname(output),{recursive:true});require(path.join(modules,'esbuild')).buildSync({entryPoints:[path.join(root,'apps/web/src/chartTooltipPolicy.ts')],outfile:output,bundle:true,platform:'node',format:'cjs',logLevel:'silent'});
const {independentTooltipOption,bindChartClickTooltip,claimChartHint,releaseChartHint}=require(output);
const formatter=()=>'<b>saved value</b>',source={tooltip:{trigger:'axis',triggerOn:'mousemove',formatter,renderMode:'richText'},xAxis:{type:'category',data:['00:00','01:00','02:00']},series:[{type:'line',name:'saved',data:[0,null,10]}]},raw=JSON.stringify(source),normalized=independentTooltipOption(source);
assert.equal(normalized.tooltip.triggerOn,'none');assert.equal(normalized.tooltip.formatter,formatter);assert.equal(normalized.tooltip.renderMode,'richText');assert.equal(normalized.series,source.series);assert.equal(JSON.stringify(source),raw);assert.equal(independentTooltipOption({tooltip:{show:false}}).tooltip.show,false);
const initializers=[];
for(const name of readdirSync(path.join(root,'apps/web/src')).filter(name=>name.endsWith('.tsx'))){const text=readFileSync(path.join(root,'apps/web/src',name),'utf8');assert.doesNotMatch(text,/echarts\.connect\s*\(/,name+'不能重新联动提示');assert.doesNotMatch(text,/type:\s*['"]showTip['"]/,name+'不能绕过统一提示管理');if(/echarts\.init\s*\(/.test(text)){initializers.push(name);assert.match(text,/bindChartClickTooltip\(/,name+'缺少统一提示管理');}}
assert.deepEqual(initializers.sort(),['Chart.tsx','SimulationReviewCharts.tsx']);
const saved={document:globalThis.document,Node:globalThis.Node,requestAnimationFrame:globalThis.requestAnimationFrame,cancelAnimationFrame:globalThis.cancelAnimationFrame};
class Element extends EventTarget{constructor(){super();this.dataset={};this.ownerDocument=null;}contains(node){return node===this;}}
const doc=new Element();doc.defaultView={location:{href:'http://localhost/?page=home&day=2025-12-31'}};globalThis.document=doc;globalThis.Node=Element;
let id=0;const frames=new Map();globalThis.requestAnimationFrame=fn=>{frames.set(++id,fn);return id};globalThis.cancelAnimationFrame=id=>frames.delete(id);
const flush=async()=>{await Promise.resolve();await Promise.resolve();const pending=[...frames.values()];frames.clear();pending.forEach(fn=>fn());};
const actions=[],make=name=>{const events={},zrEvents={},host=new Element();host.ownerDocument=doc;const zr={on:(event,fn)=>zrEvents[event]=fn,off:event=>delete zrEvents[event]};const chart={on:(event,fn)=>events[event]=fn,off:event=>delete events[event],getZr:()=>zr,setOption:(option)=>chart.option=option,dispatchAction:action=>actions.push({name,...action}),containPixel:()=>true,convertFromPixel:(_query,point)=>[point[0],point[1]]};return {host,chart,events,zrEvents,policy:bindChartClickTooltip(chart,host)}};
try{
 const a=make('line'),b=make('scatter');a.policy.setOption(source);b.policy.setOption({tooltip:{trigger:'item'},series:[{type:'scatter',data:[[0,0],[2,3]]}]});
 a.zrEvents.click({offsetX:0,offsetY:1,event:{}});await flush();assert.equal(a.host.dataset.chartTooltipOpen,'true');assert.ok(actions.some(x=>x.name==='line'&&x.type==='showTip'&&x.dataIndex===0),'真实0可点开');
 b.events.click({seriesIndex:0,dataIndex:1,event:{event:{}}});await flush();assert.equal(a.host.dataset.chartTooltipOpen,'false');assert.equal(b.host.dataset.chartTooltipOpen,'true');assert.ok(actions.findIndex(x=>x.name==='line'&&x.type==='hideTip')<actions.findIndex(x=>x.name==='scatter'&&x.type==='showTip'));
 const escape=new Event('keydown');Object.defineProperty(escape,'key',{value:'Escape'});doc.dispatchEvent(escape);assert.equal(b.host.dataset.chartTooltipOpen,'false');
 a.zrEvents.click({offsetX:1,offsetY:1,event:{}});await flush();assert.equal(a.host.dataset.chartTooltipOpen,'false','缺值不伪造提示');
 a.zrEvents.click({offsetX:2,offsetY:1,event:{}});await flush();a.policy.setOption({...source,series:[{...source.series[0],data:[0,null,20]}]});assert.equal(a.host.dataset.chartTooltipOpen,'false','数据变化关闭旧值');
 a.zrEvents.click({offsetX:0,offsetY:1,event:{}});await flush();doc.defaultView.location.href='http://localhost/?page=home&day=2026-01-01';a.policy.setOption({...source,series:[{...source.series[0],data:[0,null,20]}]});assert.equal(a.host.dataset.chartTooltipOpen,'false','换范围关闭旧提示');
 b.events.click({seriesIndex:0,dataIndex:0,event:{event:{}}});await flush();let noticeClosed=false;const notice={};claimChartHint({owner:notice,root:a.host,close:()=>noticeClosed=true});assert.equal(b.host.dataset.chartTooltipOpen,'false','条件说明也必须与数值卡互斥');b.events.click({seriesIndex:0,dataIndex:0,event:{event:{}}});await flush();assert.equal(noticeClosed,true);releaseChartHint(notice);
 a.policy.dispose();assert.equal(b.host.dataset.chartTooltipOpen,'true','销毁别的图不能关闭当前图');b.policy.dispose();assert.equal(b.host.dataset.chartTooltipOpen,'false');assert.equal(frames.size,0);assert.deepEqual(Object.keys(a.events),[]);assert.deepEqual(Object.keys(a.zrEvents),[]);
 assert.equal(JSON.stringify(source),raw);
}finally{for(const [key,value]of Object.entries(saved)){if(value===undefined)delete globalThis[key];else globalThis[key]=value;}}
console.log(JSON.stringify({status:'passed',initializers,checks:['global exclusive ownership','same numeric data and formatter','zero and missing values','scope/data reset','condition-card exclusion','dispose and listener cleanup','no unguarded renderer or chart group']}));
