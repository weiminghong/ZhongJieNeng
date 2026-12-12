import assert from 'node:assert/strict';
import path from 'node:path';
import {createRequire} from 'node:module';
import {fileURLToPath} from 'node:url';

if(process.platform!=='linux')throw Error('请在服务器候选核验。');
const root=fileURLToPath(new URL('../',import.meta.url));
const require=createRequire(import.meta.url);
const modules=process.env.CECEP_WEB_NODE_MODULES||path.join(root,'apps/web/node_modules');
const output=path.join(root,'runtime/chart-projections.cjs');
require(path.join(modules,'esbuild')).buildSync({
 entryPoints:[path.join(root,'apps/web/src/energyChartDisplay.ts')],bundle:true,platform:'node',format:'cjs',outfile:output,logLevel:'silent'
});
const {axisRange,timelineRuns,comparisonPair,bandSegments,priceSteps,savedChartView,chartViews}=require(output);
assert.equal(new Set(chartViews.map(([key])=>key)).size,6);
assert.equal(savedChartView(),'band');
assert.equal(axisRange([{values:[null,undefined,NaN,Infinity]}]),null);
assert.equal(axisRange([{values:[0,null,0]}]).position(0),50);
const range=axisRange([{values:[-2,0,null,3]},{values:[-5,2]}]);
assert.deepEqual([range.lo,range.hi],[-5,3]);
assert.ok(range.position(-2)<range.position(0)&&range.position(0)<range.position(2));
assert.deepEqual(timelineRuns([null,0,-1,null,2,NaN,0,3]),[[1,2],[4],[6,7]]);
const baseline={style:'reference',name:'日前基线',values:[2,1,0,null,7,5]};
const revised={style:'model',name:'日内修订',values:[0,-2,null,4,null,0]};
const cleared={style:'reference',name:'日前出清价',tone:'price',values:[4,3,-4,5,7,6]};
const actual={style:'actual',name:'实际',values:[-1,0,null,null,null,null]};
const input=Object.freeze([cleared,baseline,revised,actual]);
const before=JSON.stringify(input);
const pair=comparisonPair(input,true,false);
assert.deepEqual(bandSegments(pair),[[0,2,1,-2,0]],'缺失时段的两侧不连接，零和负价保持原值');
assert.equal(comparisonPair([cleared,revised],true,false),null,'日前出清不能冒充模型基线');
assert.equal(comparisonPair([baseline,revised],true,true),null,'价差不与价格画差异带');
assert.equal(comparisonPair([{...baseline,values:[null,0]},{...revised,values:[1,null]}],true,false),null);
assert.deepEqual(bandSegments(comparisonPair(input,false,false)),[[0,0,-2,0,-1]]);
assert.equal(JSON.stringify(input),before);
const steps=priceSteps([{quantity:'0.5',price:'-3'},{quantity:'0',price:'4'},{quantity:'2',price:'0'}]);
assert.deepEqual(steps,{total:2.5,values:[[0,-3],[.5,-3],[.5,0],[2.5,0]]});
for(const part of [{quantity:'1',price:''},{quantity:'',price:'8'},{quantity:'-2',price:'8'},{quantity:'1',price:'NaN'},{quantity:'0',price:'0'}]){
 assert.equal(priceSteps([part]),null);
}
console.log('量价图表核验通过。包含缺项、真实零、负价、分段宽度、同点配对和基线身份。');
