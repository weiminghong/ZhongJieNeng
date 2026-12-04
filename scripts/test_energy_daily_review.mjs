// Server-only isolated UI verification. Requires existing browser dependencies.
// Synthetic API records do not establish real model execution or human approval.
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {spawn} from 'node:child_process';
import {existsSync,mkdirSync,writeFileSync} from 'node:fs';
import {fileURLToPath} from 'node:url';
import path from 'node:path';

const root=fileURLToPath(new URL('../',import.meta.url));
if(process.platform==='win32')throw new Error('按项目合同，此检查须在已同步GitHub提交的服务器候选目录运行。');
const require=createRequire(import.meta.url),out=path.join(root,'runtime/daily-review-qa');mkdirSync(out,{recursive:true});
const modules=process.env.CECEP_WEB_NODE_MODULES||path.join(root,'apps/web/node_modules');
const esbuild=require(path.join(modules,'esbuild'));
const {chromium}=require(process.env.CECEP_PLAYWRIGHT_MODULE||'playwright');
const receipt={source_mode:'synthetic',production:false,checks:[],screenshots:[],pageErrors:[],status:'running'};
const entry=`import React,{useState}from'react';import{createRoot}from'react-dom/client';import Daily from './EnergyDailyReview';import './styles/tokens.css';import './styles/app.css';import './styles/energy.css';
fetch('/__fixture').then(r=>r.json()).then(f=>{function App(){const[s,setS]=useState(f.session),[until,setUntil]=useState(f.end),[selected,choose]=useState(f.start),[opened,open]=useState('');return <main style={{maxWidth:1200,margin:'auto',padding:16}}><h2>合成软件验证 · 非生产记录</h2><button onClick={()=>setS(s===f.session?f.other:f.session)}>切换测试轮次</button><button onClick={()=>setUntil(until===f.end?f.mid:f.end)}>改变测试观察截止</button><output data-testid="opened">{opened}</output><Daily sourceId={f.source} sessionId={s} observedUntil={until} selected={selected} choose={choose} openPlan={(id,start)=>open(id+'|'+start)}/></main>};createRoot(document.getElementById('root')!).render(<App/>)});`;
esbuild.buildSync({stdin:{contents:entry,resolveDir:path.join(root,'apps/web/src'),loader:'tsx'},outfile:path.join(out,'fixture.js'),bundle:true,platform:'browser',format:'iife',jsx:'automatic',nodePaths:[modules],logLevel:'silent'});
writeFileSync(path.join(out,'index.html'),'<html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><link rel="stylesheet" href="/fixture.css"><body data-theme="standard-light"><div id="root"></div><script src="/fixture.js"></script></body></html>');
const python=`import os,socket
from pathlib import Path
from fastapi import FastAPI,HTTPException
from fastapi.responses import FileResponse
from tests.test_energy_daily_review import DailyReviewTests
from cecep_console.energy_daily_review_api import attach
from cecep_console.knowledge_core import Access
import uvicorn
f=DailyReviewTests();f.setUp();f.advance(12);early=f.save(12);second=f.make_plan('second');f.advance(24);late=f.save(24,'late-ui-snapshot');f.make_session('synthetic-other-cycle')
app=FastAPI();identity={'authenticated':True,'reader':False}
def access(request):
 if not identity['authenticated']:raise HTTPException(401,'请先登录工作台')
 return Access(principal=f.actor,roles=('reader',) if identity['reader'] else ('reader','editor'))
attach(app,f.db,access,lambda request:f.actor)
@app.get('/api/v1/auth/session')
def session():return {'authenticated':identity['authenticated'],'user':{'username':'synthetic-account'} if identity['authenticated'] else None}
@app.get('/__fixture')
def info():return {'source':f.sid,'session':f.session_id,'other':'synthetic-other-cycle','start':f.hour(0),'end':f.hour(24),'mid':f.hour(18),'first':f.p1,'second':second,'early':early['id'],'late':late['id']}
@app.get('/__identity/{mode}')
def mode(mode:str):identity.update(authenticated=mode!='logout',reader=mode=='reader');return identity
@app.get('/__stop')
def stop():server.should_exit=True;return {'stopping':True}
@app.get('/{page:path}')
def page(page:str):
 if page not in ('','fixture.js','fixture.css'):raise HTTPException(404)
 return FileResponse(Path(os.environ['DAILY_REVIEW_UI_OUT'])/(page or 'index.html'))
sock=socket.socket();sock.bind(('127.0.0.1',0));server=uvicorn.Server(uvicorn.Config(app,log_level='error'));print('PORT='+str(sock.getsockname()[1]),flush=True)
try:server.run(sockets=[sock])
finally:f.doCleanups()
`;
const child=spawn(process.env.CECEP_PYTHON||path.join(root,'.venv/bin/python'),['-u','-c',python],{cwd:root,env:{...process.env,PYTHONPATH:[root,path.join(root,'src'),process.env.PYTHONPATH||''].join(path.delimiter),DAILY_REVIEW_UI_OUT:out},stdio:['ignore','pipe','pipe']});
let stderr='',browser,base;child.stderr.on('data',chunk=>stderr+=chunk);
try{
 const port=await new Promise((resolve,reject)=>{let text='';child.stdout.on('data',chunk=>{text+=chunk;const match=text.match(/PORT=(\d+)/);if(match)resolve(match[1]);});child.once('error',reject);child.once('exit',()=>reject(new Error(stderr||'临时接口未启动')));setTimeout(()=>reject(new Error('临时接口启动超时')),30000).unref();});
 base='http://127.0.0.1:'+port;
 const executablePath=process.env.CECEP_BROWSER_EXECUTABLE||chromium.executablePath();assert.ok(existsSync(executablePath),'请复用服务器已安装浏览器，本脚本不下载依赖');
 browser=await chromium.launch({headless:true,executablePath});
 const context=await browser.newContext({viewport:{width:1440,height:810}}),page=await context.newPage();page.on('pageerror',e=>receipt.pageErrors.push(e.message));
 let posts=[];page.on('request',r=>{if(r.method()==='POST'&&r.url().endsWith('/daily-reviews'))posts.push(r.postDataJSON());});
 await page.goto(base);await page.getByText('当前观察预览 · 全天观察已覆盖',{exact:true}).waitFor();
 const fixture=await(await context.request.get(base+'/__fixture')).json(),scope=new URLSearchParams({source_id:fixture.source,session_id:fixture.session});
 const count=async()=>(await(await context.request.get(base+'/api/v1/energy/daily-reviews?'+scope)).json()).total;
 assert.equal(posts.length,0);assert.equal(await count(),2);receipt.checks.push('预览只读、不自动保存，原数据日与北京轮次独立呈现');
 const table=page.getByRole('region',{name:'全天逐时明细'});await table.getByRole('button',{name:'下一页',exact:true}).click();await table.getByRole('button',{name:'下一页',exact:true}).click();await table.getByRole('button',{name:'12:00–13:00',exact:true}).click();await page.getByRole('button',{name:'查看该采用版本',exact:true}).click();assert.equal(await page.getByTestId('opened').textContent(),fixture.second+'|2025-01-02T12:00:00+00:00');receipt.checks.push('逐时选择联动当时确认版本，可携同一点返回该方案');
 await page.getByLabel('全天复盘核对目标').selectOption('rt_price');await page.getByLabel('全天复盘同目标对照').selectOption({label:'实时价格：模型与出清锚'});assert.match(await page.getByRole('region',{name:'全天逐时采用复盘'}).innerText(),/两侧都与同一实时实际配对/);
 for(const [width,height] of [[1280,720],[1440,810],[1720,720],[375,812]]){await page.setViewportSize({width,height});await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));await page.evaluate(()=>scrollTo(0,0));assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth+1),false);const name='screen-'+width+'.png';await page.screenshot({path:path.join(out,name)});receipt.screenshots.push(name);}
 receipt.checks.push('1280×720、1440×810、1720×720与375窄屏无页面横向溢出');
 await page.setViewportSize({width:1440,height:810});const history=page.getByRole('region',{name:'全天复盘观察快照'});await history.getByRole('button',{name:'查看此快照',exact:true}).nth(1).click();await page.getByText('已保存快照 · 部分观察 / 部分配对',{exact:true}).waitFor();await page.getByRole('button',{name:'改变测试观察截止',exact:true}).click();assert.equal(await page.getByRole('button',{name:'保存观察快照',exact:true}).count(),0);assert.match(await page.locator('.energy-daily-review-scope').innerText(),/12:00:00/);receipt.checks.push('选择旧12小时快照后，外部截止变化不替换为最新快照');
 await page.getByRole('button',{name:'查看当前观察',exact:true}).click();await page.getByRole('button',{name:'保存观察快照',exact:true}).click();await page.getByLabel('全天观察快照保存说明').fill('合成界面观察保存');await page.keyboard.press('Escape');assert.equal(posts.length,0);await page.getByRole('button',{name:'保存观察快照',exact:true}).click();assert.equal(await page.getByLabel('全天观察快照保存说明').inputValue(),'合成界面观察保存');await page.getByRole('button',{name:'确认保存观察快照',exact:true}).click();await page.getByText('观察快照已保存，早先快照保持原值。',{exact:true}).waitFor();assert.equal(await count(),3);receipt.checks.push('取消不提交，明确保存后读取独立追加快照');
 await page.getByRole('button',{name:'查看当前观察',exact:true}).click();let dropped=false;await page.route('**/daily-reviews',async route=>{if(route.request().method()==='POST'&&!dropped){dropped=true;await route.fetch();await route.abort('failed');}else await route.continue();});await page.getByRole('button',{name:'保存观察快照',exact:true}).click();await page.getByLabel('全天观察快照保存说明').fill('合成网络丢回执重试');await page.getByRole('button',{name:'确认保存观察快照',exact:true}).click();await page.getByRole('dialog').getByRole('alert').waitFor();const key=posts.at(-1).key;await page.getByRole('button',{name:'确认保存观察快照',exact:true}).click();await page.getByText('观察快照已保存，早先快照保持原值。',{exact:true}).waitFor();assert.equal(posts.at(-1).key,key);assert.equal(await count(),4);await page.unroute('**/daily-reviews');receipt.checks.push('服务器保存后丢回执，原内容重试复用key且只追加一条');
 await page.getByRole('button',{name:'查看当前观察',exact:true}).click();await context.request.get(base+'/__identity/reader');await page.getByRole('button',{name:'保存观察快照',exact:true}).click();await page.getByLabel('全天观察快照保存说明').fill('合成只读权限变更');await page.getByRole('button',{name:'确认保存观察快照',exact:true}).click();await page.getByRole('dialog').getByRole('alert').waitFor();assert.equal(await count(),4);await page.keyboard.press('Escape');await context.request.get(base+'/__identity/reset');receipt.checks.push('编辑权限变更为只读后真实接口拒绝，不假成功');
 await page.getByRole('button',{name:'切换测试轮次',exact:true}).click();await page.getByText('当前观察预览 · 尚无共同样本',{exact:true}).waitFor();assert.equal(await page.getByRole('button',{name:'保存观察快照',exact:true}).count(),0);assert.equal(await history.locator('li').count(),0);receipt.checks.push('切换轮次清除原快照，无确认映射时没有保存入口');
 await page.route('**/preview?*',route=>route.fulfill({status:503,contentType:'application/json',body:JSON.stringify({detail:'Service Unavailable'})}));await page.getByRole('button',{name:'切换测试轮次',exact:true}).click();await page.getByRole('alert').waitFor();assert.equal(await page.getByRole('button',{name:'保存观察快照',exact:true}).count(),0);await page.unroute('**/preview?*');receipt.checks.push('服务失败显式报错且阻断保存');
 await page.getByRole('button',{name:'切换测试轮次',exact:true}).click();await page.getByText('当前观察预览 · 尚无共同样本',{exact:true}).waitFor();let release,arrived;const held=new Promise(resolve=>release=resolve),started=new Promise(resolve=>arrived=resolve);await page.route('**/preview?*',async route=>{if(new URL(route.request().url()).searchParams.get('session_id')===fixture.session){const response=await route.fetch();arrived();await held;await route.fulfill({response}).catch(()=>{});}else await route.continue();});await page.getByRole('button',{name:'切换测试轮次',exact:true}).click();await started;await page.getByRole('button',{name:'切换测试轮次',exact:true}).click();await page.getByText('当前观察预览 · 尚无共同样本',{exact:true}).waitFor();release();await page.waitForTimeout(150);assert.equal(await page.getByRole('button',{name:'保存观察快照',exact:true}).count(),0);assert.equal(await history.locator('li').count(),0);await page.unroute('**/preview?*');receipt.checks.push('轮次切换取消旧读取，迟到预览不覆盖新轮次');
 await page.getByRole('button',{name:'切换测试轮次',exact:true}).click();await page.getByRole('button',{name:'保存观察快照',exact:true}).waitFor();await context.request.get(base+'/__identity/logout');const before=posts.length;await page.getByRole('button',{name:'保存观察快照',exact:true}).click();await page.getByLabel('全天观察快照保存说明').fill('合成登录失效核验');await page.getByRole('button',{name:'确认保存观察快照',exact:true}).click();await page.getByText('请登录后查看本轮内部复盘记录。',{exact:true}).waitFor();assert.equal(posts.length,before);assert.equal(await page.locator('.energy-daily-review-scope').count(),0);receipt.checks.push('登录失效在提交前阻断，隐藏原内部快照且无新增写入');
 assert.deepEqual(receipt.pageErrors,[]);receipt.status='passed';
}catch(error){receipt.status='failed';receipt.error=String(error);const page=browser?.contexts()[0]?.pages()[0];if(page){await page.screenshot({path:path.join(out,'failure.png'),fullPage:true});receipt.layout=await page.evaluate(()=>({width:innerWidth,scrollWidth:document.documentElement.scrollWidth,overflow:Array.from(document.querySelectorAll('body *')).filter(e=>e.getBoundingClientRect().right>innerWidth+1).slice(0,12).map(e=>({tag:e.tagName,className:String(e.className),right:e.getBoundingClientRect().right}))}));}throw error;}
finally{
 writeFileSync(path.join(out,'receipt.json'),JSON.stringify(receipt,null,2));
 if(browser)await browser.close();if(base)await fetch(base+'/__stop').catch(()=>{});
 await new Promise(resolve=>{if(child.exitCode!==null)return resolve();child.once('exit',resolve);setTimeout(()=>{child.kill();resolve();},5000).unref();});
 if(stderr)process.stderr.write(stderr);
}
console.log(JSON.stringify(receipt));
