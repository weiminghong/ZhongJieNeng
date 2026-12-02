import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {fileURLToPath} from 'node:url';
import {readFileSync} from 'node:fs';
import ts from '../apps/web/node_modules/typescript/lib/typescript.js';
const code=ts.transpileModule(readFileSync('apps/web/src/simulationHeatmap.ts','utf8'),{compilerOptions:{module:ts.ModuleKind.ESNext,target:ts.ScriptTarget.ES2022}}).outputText;
const {heatmapCell}=await import('data:text/javascript;base64,'+Buffer.from(code).toString('base64'));
const fixture=JSON.parse(readFileSync(process.argv[2]||'runtime/hourly-heatmap-input.json','utf8').replace(/^\uFEFF/,''));
assert.equal(fixture.tasks.length,3);
for(const task of fixture.tasks){
 const cells=Array.from({length:24},(_,h)=>heatmapCell(task,h,0));
 assert.deepEqual(cells.map(c=>c.slot),task.expected,task.id+'必须遵守后端登记时段');
 for(const p of task.points){
  const h=Number(p.target_start.slice(11,13)),cell=cells[h];
  assert.strictEqual(cell.point,p,task.id+'必须选中同一保存预测');
  assert.equal(cell.slot,p.slot);assert.equal(cell.point.prediction,p.prediction);assert.equal(cell.point.error,p.error);
  assert.equal(cell.label.slice(0,5),p.target_start.slice(11,16));
 }
 assert.equal(cells[0].label,'00:00—01:00');assert.equal(cells[23].label,'23:00—24:00');
 console.log(`通过：${task.id}，${task.points.length}个真实保存点逐格、数值及小时区间一致。`);
}
const quarter={hourly:false,points:Array.from({length:96},(_,slot)=>({slot,prediction:slot}))};
for(let h=0;h<24;h++)for(let q=0;q<4;q++)assert.strictEqual(heatmapCell(quarter,h,q).point,quarter.points[h*4+q]);
assert.equal(heatmapCell(undefined,0,0).point,undefined);
const require=createRequire(import.meta.url),esbuild=require('../apps/web/node_modules/esbuild');
esbuild.buildSync({stdin:{contents:`import React from 'react';import {renderToStaticMarkup} from 'react-dom/server';import Heatmaps from './SimulationHeatmaps';export const render=(task)=>renderToStaticMarkup(<Heatmaps day="2025-11-29" until="12:00" view="as_of" task={task} slot={task.points[0]?.slot??null} selectSlot={()=>{}} selectDay={()=>{}}/>);`,resolveDir:fileURLToPath(new URL('../apps/web/src/',import.meta.url)),loader:'tsx'},outfile:'runtime/hourly-heatmap-render.cjs',bundle:true,platform:'node',format:'cjs',jsx:'automatic',logLevel:'silent'});
const {render}=require('../runtime/hourly-heatmap-render.cjs');
for(const task of fixture.tasks){
 const html=render({...task,unit:'元/MWh'});
 assert.equal((html.match(/class="heat-cell /g)||[]).length,24);
 assert.equal((html.match(/heat-no-prediction/g)||[]).length,24-task.points.length);
 assert.match(html,/00:00—01:00/);
}
console.log('通过：真实小时任务渲染24格，已有预测格不会被误画为无预测。');
