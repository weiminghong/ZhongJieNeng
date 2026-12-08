import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {mkdirSync} from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
const root=fileURLToPath(new URL('../',import.meta.url)),require=createRequire(import.meta.url);
const modules=process.env.CECEP_WEB_NODE_MODULES||path.join(root,'apps/web/node_modules');
const esbuild=require(path.join(modules,'esbuild'));
const output=path.join(root,'runtime/energy-time-context-test.cjs');mkdirSync(path.dirname(output),{recursive:true});
esbuild.buildSync({stdin:{contents:`export * from './energyTimePresentation';import React from 'react';import {renderToStaticMarkup} from 'react-dom/server';import Context,{EnergyRecordTimeScope,EnergyReviewTimeRange} from './EnergyTimeContext';import Workspace from './EnergyWorkspace';export const renderContext=(props:any)=>renderToStaticMarkup(<Context {...props} changeDay={()=>{}}/>);export const renderRecord=(props:any)=>renderToStaticMarkup(<EnergyRecordTimeScope {...props}/>);export const renderReview=()=>renderToStaticMarkup(<EnergyReviewTimeRange observedUntil="2025-12-31T12:00:37" max="2026-01-01T00:00:00" change={()=>{}} record={<output>2025-12-31 12:00:37 UTC</output>}><button>追加复盘</button></EnergyReviewTimeRange>);export const renderWorkspace=()=>renderToStaticMarkup(<Workspace account={{username:'private_fixture',display_name:'显式软件检查',enterprise_verified:false,role_name:'测试'}} logout={async()=>{}}/>);`,resolveDir:path.join(root,'apps/web/src'),loader:'tsx'},outfile:output,bundle:true,platform:'node',format:'cjs',jsx:'automatic',loader:{'.css':'empty'},nodePaths:[modules],logLevel:'silent'});
const m=require(output);
assert.equal(m.utcLabel('2025-12-31T23:00:00-08:00'),'2026-01-01 07:00');
assert.equal(m.utcLabel('2025-12-31T12:00:37Z'),'2025-12-31 12:00:37');
assert.equal(m.utcLabel('2025-12-31T12:00:37.123Z'),'2025-12-31 12:00:37.123');
assert.equal(m.utcLabel('2025-02-30T00:00:00Z'),'未记录');
assert.equal(m.utcLabel('2025-12-31T12:00:00'),'未记录');
assert.equal(m.utcLabel('bad'),'未记录');
assert.match(m.utcRange('2025-12-31T23:00:00Z','2026-01-01T00:00:00Z'),/2025-12-31 23:00—次日00:00/);
assert.equal(m.utcRange('2025-12-31T12:00:37Z','2025-12-31T13:00:42Z'),'2025-12-31 12:00:37—13:00:42');
assert.equal(m.utcRange('2025-12-31T13:00:00Z','2025-12-31T12:00:00Z'),'范围待核对');
assert.match(m.marketLocalLabel('2025-03-09T09:00:00Z'),/01:00.*GMT-8/);
assert.match(m.marketLocalLabel('2025-03-09T10:00:00Z'),/03:00.*GMT-7/);
assert.match(m.marketLocalLabel('2025-11-02T08:00:00Z'),/01:00.*GMT-7/);
assert.match(m.marketLocalLabel('2025-11-02T09:00:00Z'),/01:00.*GMT-8/);
const html=m.renderContext({day:'2025-12-31',minDay:'2023-04-01',maxDay:'2025-12-31',cutoff:'2026-01-01T00:00:00Z',scope:'历史研究'});
assert.equal((html.match(/type="date"/g)||[]).length,1);assert.match(html,/业务日期/);assert.match(html,/观察截至/);assert.doesNotMatch(html,/前一天|后一天|刷新|检查更新|energy-time-scope/);
const record=m.renderRecord({cutoff:'2025-12-30T12:00:37Z',start:'2025-12-31T00:00:00Z',end:'2026-01-01T00:00:00Z'});
assert.match(record,/决策信息截止/);assert.match(record,/2025-12-30 12:00:37/);assert.match(record,/目标覆盖范围/);assert.equal((record.match(/<input/g)||[]).length,0);
const review=m.renderReview();assert.match(review,/当前观察快照/);assert.match(review,/追加实绩截至/);assert.equal((review.match(/type="datetime-local"/g)||[]).length,1);assert.match(review,/2025-12-31T12:00:37/);
const previous={location:globalThis.location,sessionStorage:globalThis.sessionStorage};
try{
  globalThis.sessionStorage={getItem:()=>null,setItem:()=>{},removeItem:()=>{}};
  for(const page of ['home','data','day','intraday','plan','review','evidence']){
    globalThis.location={search:'?'+new URLSearchParams({page,day:'2025-12-31',task:page==='intraday'?'pv_update':'pv_day'})};
    const rendered=m.renderWorkspace();
    assert.equal((rendered.match(/class="energy-context energy-time-context"/g)||[]).length,page==='data'?0:1,page+'时间职责');
    assert.equal((rendered.match(/type="date"/g)||[]).length,page==='data'?2:1,page+'日期数量');
    if(page==='data'){
      assert.match(rendered,/基础数据图表/);assert.match(rendered,/历史范围开始日期/);assert.match(rendered,/历史范围结束日期/);
      assert.doesNotMatch(rendered,/CAISO|NP15|原值记录|质量与来源|上一页|下一页|开始模拟预测/);
    }
    assert.doesNotMatch(rendered,/aria-label="前一天"|aria-label="后一天"|private_fixture|结果查看方式|energy-time-scope|本轮运行|历史回看/);
  }
}finally{
  if(previous.location===undefined)delete globalThis.location;else globalThis.location=previous.location;
  if(previous.sessionStorage===undefined)delete globalThis.sessionStorage;else globalThis.sessionStorage=previous.sessionStorage;
}
console.log('通过：预测与记录保留原业务日，基础数据独立选择历史范围；跨日、秒精度和市场夏令时保留。');
