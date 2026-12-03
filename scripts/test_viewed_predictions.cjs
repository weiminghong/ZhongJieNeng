const assert=require('node:assert/strict'),path=require('node:path'),Module=require('node:module');
const esbuild=require('../apps/web/node_modules/esbuild');
async function load(name){const file=path.resolve('apps/web/src/'+name+'.ts');const out=await esbuild.build({entryPoints:[file],bundle:true,write:false,platform:'node',format:'cjs',logLevel:'silent'});const m=new Module(file,module);m.filename=file;m.paths=Module._nodeModulePaths(path.dirname(file));m._compile(out.outputFiles[0].text,file);return m.exports;}
(async()=>{
 const {restoredBusinessCutoff}=await load('useBusinessCutoff');
 assert.equal(restoredBusinessCutoff('2025-11-29T12:00','2025-11-29','2025-12-18'),'2025-12-18T12:00');
 assert.equal(restoredBusinessCutoff('2025-11-28T09:00','2025-11-29','2025-12-18'),'2025-12-17T09:00');
 assert.equal(restoredBusinessCutoff('2025-11-29T12:00','2025-12-18','2025-12-18'),'2025-12-18T12:00');
 assert.equal(restoredBusinessCutoff('2025-11-28T01:00Z','2025-11-29','2025-12-18'),'2025-12-17T09:00');
 const {viewedPredictionTasks,earliestPredictionTime}=await load('useViewedPredictions');
 assert.equal(earliestPredictionTime('2026-01-01'),'2025-12-31T09:00');
 const ids=['rt_price_day_ahead_reference','pv_day_ahead_reference','pv_intraday_reference','da_price_reference','prebid_spread_reference','intraday_spread_reference'];
 const data={day:'2025-12-18',cutoff_at:'2025-12-18T12:00:00+08:00',tasks:ids.map(id=>({id,points:[],expected:24}))};
 assert.equal(viewedPredictionTasks(data).length,6);
 data.cutoff_at='2025-12-17T09:00:00+08:00';assert.equal(viewedPredictionTasks(data).length,4);
 data.cutoff_at='2025-12-18T12:00:00+08:00';for(const t of data.tasks)if(!t.id.includes('intraday'))t.points=Array(24).fill({});
 assert.deepEqual(viewedPredictionTasks(data),['intraday_spread_reference','pv_intraday_reference']);
 for(const t of data.tasks)t.points=Array(24).fill({});assert.deepEqual(viewedPredictionTasks(data),[]);
 console.log('通过：日期与截止同帧联动、旧缓存恢复、日前四任务、日内补齐与完整结果复用。');
})().catch(e=>{console.error(e);process.exitCode=1;});
