// Server-only QA: real routes and a clearly marked isolated software fixture.
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {spawn} from 'node:child_process';
import {mkdirSync,writeFileSync,existsSync} from 'node:fs';
import {fileURLToPath} from 'node:url';
import path from 'node:path';
if(process.platform!=='linux')throw new Error('请在已同步GitHub提交的服务器隔离候选运行。');
const root=fileURLToPath(new URL('../',import.meta.url)),require=createRequire(import.meta.url),out=path.join(root,'runtime/home-restore-qa');mkdirSync(out,{recursive:true});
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
 const registration=await context.request.post(base+'/api/v1/auth/register',{data:{username:'home_restore_fixture',display_name:'首页对照核验',password:'isolated-home-fixture-pass',confirm_password:'isolated-home-fixture-pass'}});assert.equal(registration.status(),200);
 const fixture=await(await context.request.get(base+'/__fixture')).json();let writes=0;page.on('request',r=>{if(r.method()==='POST'&&r.url().includes('/api/v1/energy/'))writes++;});
 const wait=async()=>{await page.locator('.energy-detail-concise').waitFor();await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));};
 for(const module of ['pv_day','pv_update','price_day','price_update']){
  const scope='&day=2025-01-01&task='+module+'&hour=08';await page.goto(base+'/?page=home'+scope);await wait();const overview=await page.getByRole('complementary',{name:'选中小时详情'}).innerText();
  const boxes=await page.evaluate(()=>{const box=s=>{const r=document.querySelector(s).getBoundingClientRect();return {x:r.x,y:r.y,right:r.right,bottom:r.bottom}};return {power:box('[aria-label="功率联动图"]'),price:box('[aria-label="价格联动图"]'),detail:box('[aria-label="选中小时详情"]'),forbidden:document.querySelectorAll('.home-work-surface,.home-hour-strip,.home-chart-columns').length};});
  assert.ok(boxes.power.bottom<=boxes.price.y+2,JSON.stringify(boxes));assert.ok(Math.abs(boxes.power.x-boxes.price.x)<2);assert.ok(boxes.detail.x>=boxes.power.right-2);assert.equal(boxes.forbidden,0);
  await page.goto(base+'/?page='+(module.endsWith('day')?'day':'intraday')+scope);await wait();const core=await page.getByRole('complementary',{name:'选中小时详情'}).innerText();assert.equal(overview,core,'同任务同小时的总览与核心详情须一致');
 }
 receipt.checks.push('四任务逐一验证：恢复上功率下价格/价差＋右侧同点详情；与原核心页面同小时数值完全一致');
 await page.goto(base+'/?page=home&day=2025-01-02&task=pv_day&hour=09');await wait();await page.waitForFunction(()=>[...document.querySelectorAll('.energy-home-core-tabs span')].every(e=>!e.textContent.includes('读取中')));const live=await(await context.request.get(base+'/api/v1/energy/context?'+new URLSearchParams({source_id:fixture.source,day:'2025-01-02',cutoff:'2025-01-02T09:00:00Z',mode:'reconstruction'}))).json();
 for(const m of ['pv_update','price_update']){const c=live.coverage.find(x=>x.key===m);assert.equal(await page.locator('[data-function="'+m+'"] span').innerText(),c.count+'/'+c.expected+'小时');}
 assert.equal(await page.getByRole('button',{name:'本轮运行',exact:true}).getAttribute('aria-pressed'),'true');assert.equal(writes,0);receipt.checks.push('默认实时保持；首页日内覆盖数来自核心实时上下文，不把固定日前视图的未载入误记为零结果；查看无业务写入');
 for(const [width,height] of [[1280,720],[1440,810],[1720,720],[375,812]]){await page.setViewportSize({width,height});await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth+1),false);const name='home-restored-'+width+'.png';await page.screenshot({path:path.join(out,name),fullPage:true});receipt.screenshots.push(name);}
 const after=await(await context.request.get(base+'/__fixture')).json();assert.deepEqual(after.counts,fixture.counts);assert.deepEqual(receipt.pageErrors,[]);receipt.database=after.counts;receipt.status='passed';
}catch(error){receipt.status='failed';receipt.error=String(error);const page=browser?.contexts()[0]?.pages()[0];if(page){receipt.visible=await page.locator('body').innerText();await page.screenshot({path:path.join(out,'failure.png'),fullPage:true});}throw error;}
finally{writeFileSync(path.join(out,'receipt.json'),JSON.stringify(receipt,null,2));if(browser)await browser.close();if(base)await fetch(base+'/__stop').catch(()=>{});await new Promise(resolve=>{if(child.exitCode!==null)return resolve();child.once('exit',resolve);setTimeout(()=>{child.kill();resolve();},5000).unref();});if(stderr)process.stderr.write(stderr);}
console.log(JSON.stringify(receipt));