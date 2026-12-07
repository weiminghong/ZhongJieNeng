// Server-only browser verification, real API and isolated SQLite software fixtures.
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {spawn} from 'node:child_process';
import {mkdirSync,writeFileSync,existsSync} from 'node:fs';
import {fileURLToPath} from 'node:url';
import path from 'node:path';
if(process.platform!=='linux')throw new Error('此检查仅在服务器隔离候选运行。');
const root=fileURLToPath(new URL('../',import.meta.url)),require=createRequire(import.meta.url),out=process.env.CECEP_REPORT_QA_OUT||path.join(root,'runtime/period-report-qa');mkdirSync(out,{recursive:true});
const sourceRoot=process.env.CECEP_UI_TEST_SOURCE||root,baseline=process.env.CECEP_UI_BASELINE==='1',firstChapter=baseline?'经验摘要':'本期结论',preparationHeading=baseline?'选择日期后生成复盘':'本期复盘准备';
const modules=process.env.CECEP_WEB_NODE_MODULES||path.join(root,'apps/web/node_modules'),{chromium}=require(process.env.CECEP_PLAYWRIGHT_MODULE||'playwright');
const receipt={source_mode:'synthetic',production:false,status:'running',checks:[],pageErrors:[],screenshots:[]};
const entry=`import React from 'react';import{createRoot}from'react-dom/client';import Workspace from './EnergyWorkspace';import './styles/tokens.css';import './styles/app.css';createRoot(document.getElementById('root')!).render(<><p className="qa-disclosure">隔离软件验证 · 非生产业务记录</p><Workspace account={{display_name:'复盘测试人员',role_name:'编辑人员'} as any} logout={async()=>{}}/></>);`;
require(path.join(modules,'esbuild')).buildSync({stdin:{contents:entry,resolveDir:path.join(sourceRoot,'apps/web/src'),loader:'tsx'},outfile:path.join(out,'fixture.js'),bundle:true,platform:'browser',format:'iife',jsx:'automatic',loader:{'.png':'dataurl'},nodePaths:[modules],logLevel:'silent'});
writeFileSync(path.join(out,'index.html'),'<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><link rel="stylesheet" href="/fixture.css"><style>.qa-disclosure{position:fixed;bottom:0;left:0;z-index:50;margin:0;padding:4px 10px;background:var(--ce-color-warning-container);color:var(--ce-color-warning);font-size:12px;pointer-events:none}</style></head><body><div id="root"></div><script src="/fixture.js"></script></body></html>');
const python=String.raw`
import os,socket
from pathlib import Path
from unittest.mock import patch
out=Path(os.environ['PERIOD_REPORT_UI_OUT'])
os.environ.update(CECEP_DB_PATH=str(out/'auth.sqlite3'),CECEP_AUTH_REQUIRED='1',CECEP_LLM_SETTINGS_PATH=str(out/'unconfigured-provider.json'),CECEP_LLM_API_KEY='',CECEP_KNOWLEDGE_ACCESS_JSON='',CECEP_ML_WORKER='0',CECEP_AGENT_WORKER='0')
from tests.test_energy_period_forecasts import ForecastReportTests
from cecep_console.energy_api import create_app
from cecep_console import energy_period_report as reports
from cecep_console.energy_store import opened
from fastapi.responses import FileResponse
import uvicorn
fixture=ForecastReportTests(methodName='runTest');fixture.setUp()
app=create_app(fixture.f.db,start_worker=False);first=len(app.router.routes)
@app.get('/__fixture')
def info():
 with opened(fixture.f.db) as c:counts={t:c.execute('SELECT count(*) FROM '+t).fetchone()[0] for t in ('energy_plan','energy_archive','energy_review','energy_period_report','energy_period_report_archive','energy_period_report_lesson')}
 return {'source':fixture.f.sid,'counts':counts}
@app.get('/__work')
def work():
 analysis=dict(mode='deterministic_tools_only',status='not_configured',summary='隔离软件验证',recommendations=[],risks=[],counterview=[])
 with patch('cecep_console.energy_guidance.analyze',return_value=analysis):return {'processed':reports.run_one(fixture.f.db)}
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
finally:fixture.tearDown()
`;
const child=spawn(process.env.CECEP_PYTHON||path.join(root,'.venv/bin/python'),['-u','-c',python],{cwd:root,env:{...process.env,PYTHONPATH:[root,path.join(root,'src'),process.env.PYTHONPATH||''].join(path.delimiter),PERIOD_REPORT_UI_OUT:out},stdio:['ignore','pipe','pipe']});
let stderr='',browser,base;child.stderr.on('data',chunk=>stderr+=chunk);
try{
 const port=await new Promise((resolve,reject)=>{let output='';child.stdout.on('data',chunk=>{output+=chunk;const match=output.match(/PORT=(\d+)/);if(match)resolve(match[1]);});child.once('error',reject);child.once('exit',()=>reject(new Error(stderr||'隔离接口未启动')));setTimeout(()=>reject(new Error('隔离接口启动超时')),30000).unref();});base='http://127.0.0.1:'+port;
 const executablePath=process.env.CECEP_BROWSER_EXECUTABLE||chromium.executablePath();assert.ok(existsSync(executablePath));browser=await chromium.launch({headless:true,executablePath});
 const context=await browser.newContext({viewport:{width:1440,height:810}}),page=await context.newPage();page.on('pageerror',error=>receipt.pageErrors.push(error.message));
 const register=await context.request.post(base+'/api/v1/auth/register',{data:{username:'report_ui_'+Date.now(),display_name:'复盘测试人员',password:'isolated-report-fixture-pass',confirm_password:'isolated-report-fixture-pass'}});assert.equal(register.status(),200,await register.text());
 const fixture=await(await context.request.get(base+'/__fixture')).json();assert.equal(fixture.counts.energy_plan,0);let starts=0;page.on('request',r=>{if(r.method()==='POST'&&r.url().endsWith('/simulations/start'))starts++;});
 await page.goto(base+'/?page=review&day=2025-01-01');await page.getByRole('heading',{name:preparationHeading,exact:true}).waitFor();assert.equal(await page.getByLabel('业务日期',{exact:true}).count(),1);
 async function generate(){const response=page.waitForResponse(r=>r.request().method()==='POST'&&r.url().endsWith('/period-reports'));await page.getByRole('button',{name:'生成复盘',exact:true}).click();const enqueued=await response;assert.equal(enqueued.status(),200,await enqueued.text());const work=await context.request.get(base+'/__work');assert.equal((await work.json()).processed,true);await page.getByRole('heading',{name:'本期核心经验',exact:true}).waitFor();const job=await enqueued.json();return (await(await context.request.get(base+'/api/v1/energy/period-reports/jobs/'+job.job_id)).json()).report_id;}
 const first=await generate(),original=await(await context.request.get(base+'/api/v1/energy/period-reports/'+first)).json();assert.equal(original.body.scope_kind,'forecast_only');assert.equal(original.evidence.forecasts[1].pv_actual,0);assert.equal(original.evidence.forecasts[2].day_price_actual,-3);assert.equal(original.evidence.forecasts[2].updated_price,0);assert.equal(original.evidence.forecasts[0].pv_actual,null);receipt.checks.push('无方案历史日期独立生成；零值、负价、缺值保持原样');
 await page.getByRole('button',{name:'确认归档',exact:true}).click();await page.getByLabel('报告复核意见').fill('软件核验：按本期保存预测与实绩形成经验参考');await page.getByRole('checkbox',{name:'已核对报告及依据',exact:true}).check();await page.getByRole('button',{name:'确认并归档',exact:true}).click();await page.getByRole('button',{name:'归档与经验',exact:true}).waitFor();
 let state=await(await context.request.get(base+'/__fixture')).json();assert.equal(state.counts.energy_period_report_archive,1);assert.equal(state.counts.energy_archive,0);
 await page.reload();await page.getByRole('button',{name:'归档与经验',exact:true}).waitFor();await page.getByRole('button',{name:'归档与经验',exact:true}).click();await page.getByRole('button',{name:'留存报告结论',exact:true}).click();await page.getByLabel('报告结论适用条件').fill('仅本报告出力校正的共同小时');await page.getByLabel('报告结论确认理由').fill('保留局部退化案例，继续核验其他日期');await page.getByRole('checkbox',{name:'确认留存，不自动采用或训练',exact:true}).check();await page.getByRole('button',{name:'确认留存',exact:true}).click();await page.getByText('已留存 1 项',{exact:true}).waitFor();
 const reread=await(await context.request.get(base+'/api/v1/energy/period-reports/'+first)).json();assert.equal(reread.archive.opinion,'软件核验：按本期保存预测与实绩形成经验参考');assert.equal(reread.lessons[0].conditions,'仅本报告出力校正的共同小时');assert.equal(reread.content_hash,original.content_hash);receipt.checks.push('真实HTTP→SQLite归档及经验留存；重载后重新读取确认意见和适用条件');
 await page.locator('.epr-experience-list article').first().getByRole('button',{name:'查看依据',exact:true}).click();assert.equal(await page.getByRole('dialog').count(),0);await page.getByRole('table',{name:'逐时偏差明细'}).waitFor();const pagination=page.getByRole('navigation',{name:'逐时偏差明细分页'});await pagination.getByRole('button',{name:'下一页',exact:true}).click();const rows=page.getByRole('table',{name:'逐时偏差明细'}).locator('tbody tr');assert.equal(await rows.count(),5);const selected=await rows.nth(3).locator('button').innerText();await rows.nth(3).locator('button').click();await page.getByRole('tab',{name:new RegExp(firstChapter)}).click();await page.getByRole('tab',{name:/依据明细/}).click();assert.equal(await page.getByRole('table',{name:'逐时偏差明细'}).locator('button[aria-pressed=true]').innerText(),selected);receipt.checks.push('依据页内定位；每表5条独立翻页，切章保留同点选择');
 for(const [width,height] of [[1280,720],[1440,810],[1720,720],[375,812]]){await page.setViewportSize({width,height});for(const tab of [firstChapter,'改进清单','风险与异常','依据明细']){await page.getByRole('tab',{name:new RegExp(tab)}).click();const layout=await page.evaluate(()=>({width:innerWidth,scroll:document.documentElement.scrollWidth,nested:[...document.querySelectorAll('.energy-period-report *')].filter(e=>{const s=getComputedStyle(e);return ['auto','scroll'].includes(s.overflowY)&&e.scrollHeight>e.clientHeight+1}).length}));assert.ok(layout.scroll<=layout.width+1,JSON.stringify(layout));assert.equal(layout.nested,0);}await page.getByRole('tab',{name:new RegExp(firstChapter)}).click();await page.evaluate(()=>{document.activeElement?.blur();scrollTo(0,0)});const screenshot='report-'+width+'.png';await page.screenshot({path:path.join(out,screenshot),fullPage:true});receipt.screenshots.push(screenshot);}receipt.checks.push('四章在1280、1440、1720和375尺寸无横向溢出或表内纵滚');
 await page.setViewportSize({width:1440,height:810});await page.getByLabel('业务日期',{exact:true}).fill('2025-01-02');await page.getByRole('heading',{name:preparationHeading,exact:true}).waitFor();const second=await generate();assert.notEqual(second,first);assert.equal(starts,0);const latest=await(await context.request.get(base+'/api/v1/energy/period-reports/'+second)).json();assert.match(latest.period_start,/2025-01-02/);assert.equal(latest.archive,null);await page.getByRole('button',{name:'历史报告',exact:true}).click();await page.getByRole('dialog').getByRole('button',{name:/2025-01-01/}).click();await page.getByRole('button',{name:'归档与经验',exact:true}).waitFor();assert.equal(await page.getByLabel('业务日期',{exact:true}).inputValue(),'2025-01-02');receipt.checks.push('最后一天不强制启动模型；切换历史报告保留原范围、原结论和归档记录');
 state=await(await context.request.get(base+'/__fixture')).json();assert.equal(state.counts.energy_plan,0);assert.equal(state.counts.energy_review,0);assert.equal(state.counts.energy_archive,0);assert.equal(state.counts.energy_period_report,2);assert.equal(state.counts.energy_period_report_archive,1);assert.equal(state.counts.energy_period_report_lesson,1);
 if(!baseline){for(const [periodKey,label]of [['week','周报'],['month','月报']]){await page.getByRole('button',{name:label,exact:true}).click();const id=await generate();const saved=await(await context.request.get(base+'/api/v1/energy/period-reports/'+id)).json();assert.equal(saved.period,periodKey);await page.locator('.business-report-summary').filter({hasText:label}).waitFor();for(const [width,height]of [[1440,810],[375,812]]){await page.setViewportSize({width,height});assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));const name='report-'+periodKey+'-'+width+'.png';await page.screenshot({path:path.join(out,name),fullPage:true});receipt.screenshots.push(name);}await page.setViewportSize({width:1440,height:810});}receipt.checks.push('周报、月报正文使用隔离保存数据，周期/观察范围与配对缺项保留');}
 assert.deepEqual(receipt.pageErrors,[]);receipt.source_commit=require('node:child_process').execFileSync('git',['-C',sourceRoot,'rev-parse','HEAD'],{encoding:'utf8'}).trim();receipt.baseline=baseline;receipt.database=(await(await context.request.get(base+'/__fixture')).json()).counts;receipt.status='passed';
}catch(error){receipt.status='failed';receipt.error=String(error);const page=browser?.contexts()[0]?.pages()[0];if(page){receipt.visible=await page.locator('body').innerText();await page.screenshot({path:path.join(out,'failure.png'),fullPage:true});}throw error;}
finally{writeFileSync(path.join(out,'receipt.json'),JSON.stringify(receipt,null,2));if(browser)await browser.close();if(base)await fetch(base+'/__stop').catch(()=>{});await new Promise(resolve=>{if(child.exitCode!==null)return resolve();child.once('exit',resolve);setTimeout(()=>{child.kill();resolve();},5000).unref();});if(stderr)process.stderr.write(stderr);}
console.log(JSON.stringify(receipt));
