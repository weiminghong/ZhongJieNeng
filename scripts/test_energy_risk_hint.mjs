import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {mkdirSync,writeFileSync} from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';

const root=fileURLToPath(new URL('../',import.meta.url)),require=createRequire(import.meta.url);
const modules=process.env.CECEP_WEB_NODE_MODULES||path.join(root,'apps/web/node_modules');
const esbuild=require(path.join(modules,'esbuild'));
const output=path.join(root,'runtime/risk-info-icon/component.cjs');
mkdirSync(path.dirname(output),{recursive:true});
globalThis.__riskHintCharts=[];
await esbuild.build({entryPoints:[path.join(root,'apps/web/src/EnergyCharts.tsx')],outfile:output,bundle:true,platform:'node',format:'cjs',jsx:'automatic',loader:{'.css':'empty'},nodePaths:[modules],logLevel:'silent',plugins:[{
 name:'capture-real-chart-options',setup(build){
  build.onResolve({filter:/^\.\/Chart$/},args=>args.importer.endsWith('EnergyCharts.tsx')?{path:'captured-chart',namespace:'risk-hint-test'}:undefined);
  build.onLoad({filter:/.*/,namespace:'risk-hint-test'},()=>({loader:'js',resolveDir:path.join(root,'apps/web/src'),contents:`import React from 'react';export const color=name=>'var(--ce-color-'+name+')';export const baseOption=()=>({});export default function Chart(props){globalThis.__riskHintCharts.push({props,option:props.option()});return React.createElement('div',{'aria-label':props.label});}`}));
 }
}]});
const {EnergyLine}=require(output),React=require(path.join(modules,'react')),{renderToStaticMarkup}=require(path.join(modules,'react-dom/server'));
const labels=Array.from({length:24},(_,i)=>String(i).padStart(2,'0')+':00');
let chosen=-1;
function chart(name){
 renderToStaticMarkup(React.createElement(EnergyLine,{label:'显式合成界面夹具',labels,unit:'MW',selected:'20:00',onPoint:i=>{chosen=i;},lines:[{name:'参考',values:labels.map(()=>10)}],warnings:[{index:20,value:10,state:'attention',count:16,text:name+'\n16个时段\n原条件说明'}]}));
 return globalThis.__riskHintCharts.at(-1);
}
const first=chart('出力下调且价格上行'),marker=first.option.series.at(-1);
assert.equal(marker.data[0].symbol,'circle');assert.equal(marker.data[0].label.formatter,'i');
const tooltip=marker.tooltip.formatter({dataIndex:0});
assert.match(tooltip,/<b>出力下调<\/b>/);assert.match(tooltip,/低于同一时段的日前功率基线/);
assert.match(tooltip,/<b>价格上行<\/b>/);assert.match(tooltip,/不是与实际实时价格比较/);
assert.match(tooltip,/16个时段符合条件/);assert.match(tooltip,/图标为合并代表点/);
assert.equal(first.props.onDatum(0,1),true);assert.equal(chosen,20);
const other=chart('两种价格加回参考不同').option.series.at(-1).tooltip.formatter({dataIndex:0});
assert.match(other,/日前预测价＋预测价差/);assert.match(other,/已知日前出清价＋预测价差/);
const escaped=chart('<img src=x onerror=alert(1)>').option.series.at(-1).tooltip.formatter({dataIndex:0});
assert.doesNotMatch(escaped,/<img/);assert.match(escaped,/&lt;img/);
const receipt={status:'passed',source_mode:'synthetic',model_execution:false,checks:['圆形说明图标','两项条件分行解释','对应基准明确','合并时段说明','点击仍定位原时段','两种价格加回基准分别说明','未知标题转义']};
writeFileSync(path.join(root,'runtime/risk-info-icon/ui-receipt.json'),JSON.stringify(receipt,null,2));
console.log(JSON.stringify(receipt));
