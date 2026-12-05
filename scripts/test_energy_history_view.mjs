// Server-only: actual API, isolated SQLite and browser; no production model calls.
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {spawn} from 'node:child_process';
import {mkdirSync,writeFileSync,existsSync} from 'node:fs';
import {fileURLToPath} from 'node:url';
import path from 'node:path';
if(process.platform!=='linux')throw new Error('请在服务器已同步提交的隔离候选中运行。');
const root=fileURLToPath(new URL('../',import.meta.url)),require=createRequire(import.meta.url),out=path.join(root,'runtime/history-view-qa');mkdirSync(out,{recursive:true});
const modules=process.env.CECEP_WEB_NODE_MODULES||path.join(root,'apps/web/node_modules'),esbuild=require(path.join(modules,'esbuild')),{chromium}=require(process.env.CECEP_PLAYWRIGHT_MODULE||'playwright');
const receipt={source_mode:'synthetic',production:false,status:'running',checks:[],pageErrors:[],screenshots:[]};
const entry=`import React from 'react';import{createRoot}from'react-dom/client';import Workspace from './EnergyWorkspace';import './styles/tokens.css';import './styles/app.css';createRoot(document.getElementById('root')!).render(<><div className="qa-disclosure">隔离软件验证 · 历史交互，非新模型执行</div><Workspace account={{display_name:'历史查看核对',role_name:'编辑人员'} as any} logout={async()=>{}}/></>);`;
esbuild.buildSync({stdin:{contents:entry,resolveDir:path.join(root,'apps/web/src'),loader:'tsx'},outfile:path.join(out,'fixture.js'),bundle:true,platform:'browser',format:'iife',jsx:'automatic',nodePaths:[modules],logLevel:'silent'});
esbuild.buildSync({stdin:{contents:`export {linkedForecastLines} from './EnergyLinkedForecast';import React from 'react';import{renderToStaticMarkup}from'react-dom/server';import Metrics from './EnergySelectedMetrics';export const metrics=(ctx:any,start:string)=>renderToStaticMarkup(<Metrics ctx={ctx} start={start} module="price_update" kind="current" warnings={[]} loading={false} error="" openInputs={()=>{}}/>);`,resolveDir:path.join(root,'apps/web/src'),loader:'tsx'},outfile:path.join(out,'readers.cjs'),bundle:true,platform:'node',format:'cjs',jsx:'automatic',loader:{'.css':'empty'},nodePaths:[modules],logLevel:'silent'});
const readers=require(path.join(out,'readers.cjs'));
writeFileSync(path.join(out,'index.html'),'<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><link rel="stylesheet" href="/fixture.css"><style>.qa-disclosure{position:fixed;bottom:0;left:0;z-index:50;padding:4px 10px;background:var(--ce-color-warning-container);color:var(--ce-color-warning);font-size:12px;pointer-events:none}</style></head><body><div id="root"></div><script src="/fixture.js"></script></body></html>');
const python=String.raw`
import os,socket,json
from pathlib import Path
out=Path(os.environ['HISTORY_VIEW_UI_OUT'])
os.environ.update(CECEP_DB_PATH=str(out/'auth.sqlite3'),CECEP_AUTH_REQUIRED='1',CECEP_LLM_SETTINGS_PATH=str(out/'unconfigured-provider.json'),CECEP_LLM_API_KEY='',CECEP_KNOWLEDGE_ACCESS_JSON='',CECEP_ML_WORKER='0',CECEP_AGENT_WORKER='0')
from tests.test_energy_workflow import EnergyFlow
from cecep_console.energy_api import create_app
from cecep_console.energy_store import opened,ident,encoded
from cecep_console.energy_core_call_contract import HISTORY_VARIANT
from cecep_console import energy_simulation as simulation
from fastapi.responses import FileResponse
import uvicorn
class Fixture(EnergyFlow):
 def write_csv(self,name,headers,rows):
  if name=='source.csv':rows[25][1]='0';rows[26][2:5]=['-3','-1','2']
  if name=='pred.csv':rows[26][4]='-2';rows[26][6]='0'
  return super().write_csv(name,headers,rows)
f=Fixture(methodName='runTest');f.setUp()
with opened(f.db,write=True) as c:
 for row in list(c.execute('SELECT * FROM energy_model')):
  model=dict(row);manifest=json.loads(model['manifest']);manifest['original_sequence_protocol']=HISTORY_VARIANT
  model.update(id=ident('model'),status='callable_verified',manifest=encoded(manifest))
  c.execute('INSERT INTO energy_model VALUES('+','.join('?' for _ in model)+')',list(model.values()))
simulation.start(f.db,{'source_id':f.sid,'step_seconds':1},f.actor,'explicit-blocked-history-fixture')
app=create_app(f.db,start_worker=False);first=len(app.router.routes)
@app.get('/__fixture')
def info():
 with opened(f.db) as c:counts={t:c.execute('SELECT count(*) FROM '+t).fetchone()[0] for t in ('energy_run','energy_job','energy_plan','energy_archive','energy_action')}
 return {'source':f.sid,'counts':counts}
@app.get('/__stop')
def stop():server.should_exit=True;return {'stopping':True}
@app.get('/')
def home():return FileResponse(out/'index.html')
@app.get('/fixture.js')
def js():return FileResponse(out/'fixture.js')
@app.get('/fixture.css')
def css():return FileResponse(out/'fixture.css')
added=app.router.routes[first:];del app.router.routes[first:];app.router.routes[0:0]=added
sock=socket.socket();sock.bind(('127.0.0.1',0));server=uvicorn.Server(uvicorn.Config(app,log_level='error'));print('PORT='+str(sock.getsockname()[1]),flush=True)
try:server.run(sockets=[sock])
finally:f.tearDown()
`;
const child=spawn(process.env.CECEP_PYTHON||path.join(root,'.venv/bin/python'),['-u','-c',python],{cwd:root,env:{...process.env,PYTHONPATH:[root,path.join(root,'src'),process.env.PYTHONPATH||''].join(path.delimiter),HISTORY_VIEW_UI_OUT:out},stdio:['ignore','pipe','pipe']});
let stderr='',browser,base;child.stderr.on('data',chunk=>stderr+=chunk);
try{
 const port=await new Promise((resolve,reject)=>{let output='';child.stdout.on('data',chunk=>{output+=chunk;const match=output.match(/PORT=(\d+)/);if(match)resolve(match[1]);});child.once('error',reject);child.once('exit',()=>reject(new Error(stderr||'隔离接口未启动')));setTimeout(()=>reject(new Error('隔离接口启动超时')),30000).unref();});base='http://127.0.0.1:'+port;
 const executablePath=process.env.CECEP_BROWSER_EXECUTABLE||chromium.executablePath();assert.ok(existsSync(executablePath));browser=await chromium.launch({headless:true,executablePath});const context=await browser.newContext({viewport:{width:1440,height:810}}),page=await context.newPage();page.on('pageerror',e=>receipt.pageErrors.push(e.message));
 const reg=await context.request.post(base+'/api/v1/auth/register',{data:{username:'history_view_fixture',display_name:'历史查看核对',password:'isolated-history-view-pass',confirm_password:'isolated-history-view-pass'}});assert.equal(reg.status(),200);
 const fixture=await(await context.request.get(base+'/__fixture')).json(),scope=new URLSearchParams({source_id:fixture.source,day:'2025-01-02',cutoff:'2025-01-03T00:00:00Z'});let writes=0;page.on('request',r=>{if(r.method()==='POST'&&r.url().includes('/api/v1/energy/'))writes++;});
 const history=await(await context.request.get(base+'/api/v1/energy/history-context?'+scope)).json();assert.equal(history.history_view.full_day_observation,true);assert.ok(history.coverage.every(c=>c.count===24));
 for(const [quantity,count] of [['power',3],['price',4],['spread',2]]){const lines=readers.linkedForecastLines(history,true,quantity);assert.equal(lines.length,count);assert.equal(new Set(lines.map(l=>l.name)).size,count);assert.ok(lines.every(l=>!l.name.includes('本轮真实修订点')&&!l.name.includes('未更新处沿用日前')));}
 const missing=structuredClone(history);missing.points[2].predictions.pv_update=null;assert.equal(readers.linkedForecastLines(missing,true,'power')[1].values[2],null);assert.equal(history.points[1].pv_comparison,0);assert.equal(history.points[2].predictions.price_day.value,-2);assert.equal(history.points[2].predictions.price_update.value,0);
 const partial=await(await context.request.get(base+'/api/v1/energy/history-context?'+new URLSearchParams({source_id:fixture.source,day:'2025-01-02',cutoff:'2025-01-02T10:00:00Z'}))).json();const current={...partial,history_view:undefined,simulation:{id:'explicit-partial-ui'}};const details=readers.metrics(current,current.points[10].start);assert.match(details,/日前出清价/);assert.match(details,/最近已知实时价/);assert.match(details,/09:00—10:00 UTC/);assert.equal(partial.points[10].observation_values.rt_lmp,null);receipt.checks.push('历史曲线去重，缺修订保持缺项；真实零和负价保留；当前小时未知时单列日前出清和最近已知实时价');
 for(const url of ['/?page=home&day=2025-01-02','/?page=day&day=2025-01-02&task=pv_day','/?page=day&day=2025-01-02&task=price_day','/?page=intraday&day=2025-01-02&task=pv_update','/?page=intraday&day=2025-01-02&task=price_update']){await page.goto(base+url);await page.getByRole('button',{name:'历史回看',exact:true}).click();await page.getByRole('button',{name:'历史回看',exact:true}).waitFor();assert.equal(await page.locator('.energy-chart').count(),2);const text=await page.locator('body').innerText();assert.doesNotMatch(text,/本轮真实修订点|未更新处沿用日前|10项特征|尚未完成|研究变体/);if(url.includes('page=home')){assert.match(await page.locator('.home-reading-scope').innerText(),/24\/24/);assert.equal(await page.getByRole('navigation',{name:'四项核心功能'}).getByRole('button').count(),4);}}
 receipt.checks.push('总览和四核心显式选择历史回看，即使当前模型被拦截也显示四模块原保存结果，不显示开发术语');
 await page.getByLabel('业务日期',{exact:true}).fill('2025-01-01');await page.getByRole('button',{name:'历史回看',exact:true}).waitFor();await page.getByRole('button',{name:'本轮运行',exact:true}).click();await page.getByRole('button',{name:'历史回看',exact:true}).click();await page.getByRole('button',{name:'历史回看',exact:true}).waitFor();assert.equal(writes,0);
 for(const [width,height] of [[1280,720],[1440,810],[1720,720],[375,812]]){await page.setViewportSize({width,height});await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth+1),false);assert.equal(await page.evaluate(()=>[...document.querySelectorAll('.energy-forecast-grid *')].filter(e=>['auto','scroll'].includes(getComputedStyle(e).overflowY)&&e.scrollHeight>e.clientHeight+1).length),0);await page.evaluate(()=>{document.activeElement?.blur();scrollTo(0,0)});const name='history-'+width+'.png';await page.screenshot({path:path.join(out,name),fullPage:true});receipt.screenshots.push(name);}
 const after=await(await context.request.get(base+'/__fixture')).json();assert.deepEqual(after.counts,fixture.counts);assert.deepEqual(receipt.pageErrors,[]);receipt.database=after.counts;receipt.checks.push('跨日/查看方式切换不写业务；四种尺寸无横向溢出和嵌套纵滚');receipt.status='passed';
}catch(error){receipt.status='failed';receipt.error=String(error);const page=browser?.contexts()[0]?.pages()[0];if(page){receipt.visible=await page.locator('body').innerText();await page.screenshot({path:path.join(out,'failure.png'),fullPage:true});}throw error;}
finally{writeFileSync(path.join(out,'receipt.json'),JSON.stringify(receipt,null,2));if(browser)await browser.close();if(base)await fetch(base+'/__stop').catch(()=>{});await new Promise(resolve=>{if(child.exitCode!==null)return resolve();child.once('exit',resolve);setTimeout(()=>{child.kill();resolve();},5000).unref();});if(stderr)process.stderr.write(stderr);}
console.log(JSON.stringify(receipt));
