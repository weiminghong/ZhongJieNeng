// Server-only QA: real routes and a clearly marked isolated software fixture.
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {spawn} from 'node:child_process';
import {mkdirSync,writeFileSync,existsSync} from 'node:fs';
import {fileURLToPath} from 'node:url';
import path from 'node:path';
if(process.platform!=='linux')throw new Error('请在已同步GitHub提交的服务器隔离候选运行。');
const root=fileURLToPath(new URL('../',import.meta.url)),require=createRequire(import.meta.url),out=path.join(root,'runtime/day-ahead-view-qa');mkdirSync(out,{recursive:true});
const modules=process.env.CECEP_WEB_NODE_MODULES||path.join(root,'apps/web/node_modules'),{chromium}=require(process.env.CECEP_PLAYWRIGHT_MODULE||'playwright');
const receipt={source_mode:'synthetic',production:false,status:'running',checks:[],pageErrors:[],screenshots:[]};
const entry=`import React from 'react';import{createRoot}from'react-dom/client';import Workspace from './EnergyWorkspace';import './styles/tokens.css';import './styles/app.css';createRoot(document.getElementById('root')!).render(<><div className="qa-disclosure">隔离软件验证 · 非真实模型执行</div><Workspace account={{display_name:'界面核对人员',role_name:'编辑人员'} as any} logout={async()=>{}}/></>);`;
require(path.join(modules,'esbuild')).buildSync({stdin:{contents:entry,resolveDir:path.join(root,'apps/web/src'),loader:'tsx'},outfile:path.join(out,'fixture.js'),bundle:true,platform:'browser',format:'iife',jsx:'automatic',nodePaths:[modules],logLevel:'silent'});
writeFileSync(path.join(out,'index.html'),'<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><link rel="stylesheet" href="/fixture.css"><style>.qa-disclosure{position:fixed;bottom:0;left:0;z-index:50;padding:4px 10px;background:var(--ce-color-warning-container);color:var(--ce-color-warning);font-size:12px;pointer-events:none}</style></head><body><div id="root"></div><script src="/fixture.js"></script></body></html>');
const python=String.raw`
import os,socket
from pathlib import Path
from unittest.mock import patch
out=Path(os.environ['DA_VIEW_UI_OUT'])
os.environ.update(CECEP_DB_PATH=str(out/'auth.sqlite3'),CECEP_AUTH_REQUIRED='1',CECEP_LLM_SETTINGS_PATH=str(out/'unconfigured-provider.json'),CECEP_LLM_API_KEY='',CECEP_KNOWLEDGE_ACCESS_JSON='',CECEP_ML_WORKER='0',CECEP_AGENT_WORKER='0')
from tests.test_energy_workflow import EnergyFlow
from cecep_console.energy_api import create_app
from cecep_console.energy_store import opened
from fastapi.responses import FileResponse
import uvicorn
class Fixture(EnergyFlow):
 def write_csv(self,name,headers,rows):
  if name=='source.csv':rows[25][1]='0';rows[26][2:5]=['-3','-1','2']
  if name=='pred.csv':rows[26][4]='-2';rows[26][6]='0'
  return super().write_csv(name,headers,rows)
f=Fixture(methodName='runTest');f.setUp();clock={'at':'2026-12-05T01:37:00+00:00'}
patched=patch('cecep_console.energy_day_ahead_view.now',side_effect=lambda:clock['at']);patched.start()
app=create_app(f.db,start_worker=False);first=len(app.router.routes)
@app.get('/__fixture')
def info():
 with opened(f.db) as c:counts={t:c.execute('SELECT count(*) FROM '+t).fetchone()[0] for t in ('energy_run','energy_job','energy_plan','energy_archive')}
 return {'source':f.sid,'counts':counts}
@app.get('/__clock/{hour}')
def advance(hour:int):clock['at']=f'2026-12-05T{hour-8:02d}:37:00+00:00';return clock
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
finally:patched.stop();f.tearDown()
`;
const child=spawn(process.env.CECEP_PYTHON||path.join(root,'.venv/bin/python'),['-u','-c',python],{cwd:root,env:{...process.env,PYTHONPATH:[root,path.join(root,'src'),process.env.PYTHONPATH||''].join(path.delimiter),DA_VIEW_UI_OUT:out},stdio:['ignore','pipe','pipe']});
let stderr='',browser,base;child.stderr.on('data',chunk=>stderr+=chunk);
try{
 const port=await new Promise((resolve,reject)=>{let text='';child.stdout.on('data',chunk=>{text+=chunk;const match=text.match(/PORT=(\d+)/);if(match)resolve(match[1]);});child.once('error',reject);child.once('exit',()=>reject(new Error(stderr||'隔离接口退出')));setTimeout(()=>reject(new Error('隔离接口启动超时')),30000).unref();});base='http://127.0.0.1:'+port;
 const executablePath=process.env.CECEP_BROWSER_EXECUTABLE||chromium.executablePath();assert.ok(existsSync(executablePath));browser=await chromium.launch({headless:true,executablePath});const context=await browser.newContext({viewport:{width:1440,height:810}}),page=await context.newPage();page.on('pageerror',e=>receipt.pageErrors.push(e.message));
 const registration=await context.request.post(base+'/api/v1/auth/register',{data:{username:'da_view_fixture',display_name:'界面核对人员',password:'isolated-da-fixture-pass',confirm_password:'isolated-da-fixture-pass'}});assert.equal(registration.status(),200);
 const fixture=await(await context.request.get(base+'/__fixture')).json();let writes=0;page.on('request',r=>{if(r.method()==='POST'&&r.url().includes('/api/v1/energy/'))writes++;});
 const endpoint=base+'/api/v1/energy/day-ahead-context?'+new URLSearchParams({source_id:fixture.source,day:'2025-01-02',cutoff:'2025-01-03T00:00:00Z'});const before=await(await context.request.get(endpoint)).json();assert.equal(before.coverage.find(c=>c.key==='pv_day').count,24);assert.equal(before.points[1].pv_comparison,0);assert.equal(before.points[2].predictions.price_day.value,-2);assert.equal(before.points[2].observation_values.dam_lmp,-3);assert.equal(before.points[9].pv_comparison,null);
 await page.goto(base+'/?page=day&day=2025-01-02&task=pv_day&hour=09');assert.equal(await page.getByRole('button',{name:'本轮运行',exact:true}).getAttribute('aria-pressed'),'true');await page.getByText(/日前固定基线 · 原保存预测/).waitFor();await page.getByRole('region',{name:'所选时段光伏出力'}).getByText('固定日前预测',{exact:true}).waitFor();assert.equal(await page.locator('.energy-chart').count(),2);assert.doesNotMatch(await page.locator('body').innerText(),/日前光伏功率尚未完成|原模型调用合同待修复|当天模拟尚未开始/);assert.equal(writes,0);receipt.checks.push('日前页直接读取固定保存结果，不等待或发起当前仿真、模型及方案任务');
 await context.request.get(base+'/__clock/13');const later=await(await context.request.get(endpoint)).json();assert.equal(before.day_ahead_baseline.baseline_key,later.day_ahead_baseline.baseline_key);assert.deepEqual(before.points.map(p=>p.predictions),later.points.map(p=>p.predictions));assert.equal(later.points[9].pv_comparison,53);await page.getByRole('region',{name:'所选时段光伏出力'}).getByText('53.00',{exact:true}).waitFor({timeout:15000});receipt.checks.push('09点到13点只更新已到实绩，全天日前数值和固定版本保持不变');
 await page.getByRole('button',{name:'日前电价预测',exact:true}).click();await page.getByRole('heading',{name:'日前电价预测',exact:true}).waitFor();await page.getByRole('region',{name:'所选时段电价'}).getByText('日前出清价',{exact:true}).waitFor();assert.equal(writes,0);receipt.checks.push('出力与电价两项均读取固定基线；已知日前出清价与实时实绩明确区分');
 for(const [width,height] of [[1280,720],[1440,810],[1720,720],[375,812]]){await page.setViewportSize({width,height});await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth+1),false);await page.evaluate(()=>{document.activeElement?.blur();scrollTo(0,0)});const name='day-ahead-'+width+'.png';await page.screenshot({path:path.join(out,name),fullPage:true});receipt.screenshots.push(name);}receipt.checks.push('1280、1440、1720及375窄屏两张曲线和同点数据可用、无横向溢出');
 await page.getByRole('button',{name:'业务总览',exact:true}).click();await page.getByRole('navigation',{name:'四项核心功能'}).getByRole('button',{name:/日前电价预测/}).waitFor();assert.match(await page.locator('.energy-home-core-tabs').innerText(),/24\/24小时/);assert.equal(writes,0);const after=await(await context.request.get(base+'/__fixture')).json();assert.deepEqual(after.counts,fixture.counts);assert.deepEqual(receipt.pageErrors,[]);receipt.database=after.counts;receipt.status='passed';
}catch(error){receipt.status='failed';receipt.error=String(error);const page=browser?.contexts()[0]?.pages()[0];if(page){receipt.visible=await page.locator('body').innerText();await page.screenshot({path:path.join(out,'failure.png'),fullPage:true});}throw error;}
finally{writeFileSync(path.join(out,'receipt.json'),JSON.stringify(receipt,null,2));if(browser)await browser.close();if(base)await fetch(base+'/__stop').catch(()=>{});await new Promise(resolve=>{if(child.exitCode!==null)return resolve();child.once('exit',resolve);setTimeout(()=>{child.kill();resolve();},5000).unref();});if(stderr)process.stderr.write(stderr);}
console.log(JSON.stringify(receipt));
