import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {mkdirSync,readFileSync,writeFileSync,existsSync,readdirSync} from 'node:fs';
import {createServer} from 'node:http';
import path from 'node:path';
import {fileURLToPath} from 'node:url';

const require=createRequire(import.meta.url),root=fileURLToPath(new URL('../',import.meta.url));
const ts=require('../apps/web/node_modules/typescript'),esbuild=require('../apps/web/node_modules/esbuild');
const {chromium}=require('../runtime/ui-qa/node_modules/playwright');
const out=path.join(root,'runtime/详情弹窗排查');mkdirSync(out,{recursive:true});
const seen=new Set(),inline=[];
function inspect(file){
 if(seen.has(file)||!existsSync(file))return;seen.add(file);
 const source=readFileSync(file,'utf8'),tree=ts.createSourceFile(file,source,ts.ScriptTarget.Latest,true,file.endsWith('x')?ts.ScriptKind.TSX:ts.ScriptKind.TS);
 function visit(n){if(ts.isJsxElement(n)&&n.openingElement.tagName.getText(tree)==='details')inline.push(path.relative(root,file)+':'+(tree.getLineAndCharacterOfPosition(n.pos).line+1));ts.forEachChild(n,visit);}visit(tree);
 for(const n of tree.statements)if(ts.isImportDeclaration(n)&&ts.isStringLiteral(n.moduleSpecifier)&&n.moduleSpecifier.text.startsWith('.')){
  const stem=path.resolve(path.dirname(file),n.moduleSpecifier.text);for(const f of [stem,stem+'.tsx',stem+'.ts'])if(existsSync(f)){inspect(f);break;}
 }
}
inspect(path.join(root,'apps/web/src/main.tsx'));assert.deepEqual(inline,[],'辅助详情不能在当前应用正文中展开');
const entry=`import React,{useState} from 'react';import {createRoot} from 'react-dom/client';
import {EnergyRiskAnalysis} from './EnergyRiskAnalysis';import EnergyProjectMetrics from './EnergyProjectMetrics';import EnergyAdoptedRisk from './EnergyAdoptedRisk';import EnergyExperienceManager from './EnergyExperienceManager';import EnergyDetail from './EnergyDetail';
import './styles/tokens.css';import './styles/app.css';import './styles/energy.css';import './styles/energy-layout.css';import './styles/energy-data-presentation.css';
const starts=['2025-12-31T20:00:00+00:00','2025-12-31T21:00:00+00:00'];const statistics={count:2,mae:1,rmse:1,bias:0,absolute_error_p95:1,error_q10:-1,error_q90:1};
const report:any={source_id:'synthetic-ui-test',day:'2025-12-31',cutoff:'2026-01-01T00:00:00+00:00',mode:'reconstruction',context_key:'synthetic-ui-test',snapshot_key:'synthetic-ui-test',history_method:'合成界面测试的计算说明',error_direction:'预测减实际',history_is_forecast_interval:false,revisions:[],modules:[{module:'price_day',name:'日前价格',unit:'美元/MWh',prediction_count:2,expected:2,current:statistics,negative_predictions:[],history:{...statistics,days:2,start:'2025-12-29',end:'2025-12-30'},model_interval:{available:false,reason:'仅为界面交互测试'},ranges:starts.map((start,i)=>({start,prediction:10+i,sample_count:2,lower:9+i,upper:11+i,confidence:null}))}]};
const accuracy={state:'available',count:2,absolute_error_mwh:1,actual_mwh:10,accuracy_percent:90};const metrics:any={price_day:statistics,spread_direction:{count:2,correct:1,accuracy_percent:50,zero_count:0,neutral_threshold:null},power_day:accuracy,power_revision:{baseline:accuracy,updated:accuracy,accuracy_change_percentage_points:0},price_revision:{count:2,mae_reduction_percent:0},enterprise_acceptance:{reason:'合成交互测试'},revenue_acceptance:{reason:'不含业务收益'}};
const adopted:any={reference_digest:'synthetic-ui-test',purpose:'day_ahead',cutoff:report.cutoff,intent:'retrospective',evaluated_points:2,analysis_current:true,requires_review:true,automatic_actions:[],notice:'合成交互测试',warnings:[{key:'synthetic-risk',name:'交互测试警告',start:starts[0],end:starts[1],state:'attention',transition:'new',requires_human:true,text:'仅验证表单是否独立弹出'}],resolved:[{key:'synthetic-resolved',name:'交互测试已解除项',start:starts[1],end:'2025-12-31T22:00:00+00:00',state:'attention',transition:'resolved',resolution:'合成测试条件已变化'}]};
const ctx:any={source_id:'synthetic-ui-test',day:report.day,cutoff:report.cutoff,mode:'reconstruction',context_key:'synthetic-ui-test',coverage:[{key:'price_day',run_id:'synthetic-ui-run'}],points:starts.map((start,i)=>({start,end:i? '2025-12-31T22:00:00+00:00':starts[1],actual_visible:true,predictions:{price_day:{value:10+i,correction:null,baseline:null}},observation_values:{dam_lmp:10},values:{}}))};
function Fixture(){const [selected,choose]=useState(starts[0]);return <div className="energy-app" style={{display:'block'}}><main className="energy-content"><p>合成界面测试：不调用业务模型，不写业务记录。</p><label>业务日期<input aria-label="业务日期" type="date" value={report.day} readOnly/></label><p data-testid="selection">{selected}</p><EnergyRiskAnalysis report={report} module="price_day" selected={selected} choose={choose}/><EnergyProjectMetrics metrics={metrics}/><EnergyAdoptedRisk report={adopted} selected={selected} choose={choose} scope={{planId:'synthetic-ui-plan',sourceId:ctx.source_id,day:ctx.day,cutoff:ctx.cutoff,mode:ctx.mode}}/><EnergyExperienceManager sourceId={ctx.source_id}/><EnergyDetail ctx={ctx} module="price_day" start={selected}/></main></div>;}createRoot(document.getElementById('root')!).render(<Fixture/>);`;
esbuild.buildSync({stdin:{contents:entry,resolveDir:path.join(root,'apps/web/src'),loader:'tsx'},outfile:path.join(out,'fixture.js'),bundle:true,platform:'browser',format:'iife',jsx:'automatic',logLevel:'silent'});
let posts=0;const server=createServer((req,res)=>{
 const url=new URL(req.url,'http://localhost');
 if(req.method==='POST')posts++;
 if(url.pathname.startsWith('/api/')){res.setHeader('Content-Type','application/json');res.end(JSON.stringify({items:[],total:0,page:0,page_size:5}));return;}
 if(url.pathname==='/fixture.js'||url.pathname==='/fixture.css'){res.setHeader('Content-Type',url.pathname.endsWith('.js')?'application/javascript':'text/css');res.end(readFileSync(path.join(out,url.pathname.slice(1))));return;}
 res.setHeader('Content-Type','text/html');res.end('<html lang="zh-CN"><meta charset="utf-8"><link rel="stylesheet" href="/fixture.css"><body data-theme="standard-light"><div id="root"></div><script src="/fixture.js"></script></body></html>');
});
await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
let browser;const receipt={production:false,source_mode:'synthetic',reachableSourceFiles:seen.size,inlineDisclosuresRemaining:0,checks:[],errors:[]};
try{
 let executablePath=chromium.executablePath();
 if(!existsSync(executablePath)){
  const cache=path.dirname(path.dirname(path.dirname(executablePath)));
  executablePath=(existsSync(cache)?readdirSync(cache):[]).filter(n=>/^chromium-\d+$/.test(n)).sort((a,b)=>Number(b.split('-')[1])-Number(a.split('-')[1])).map(n=>path.join(cache,n,'chrome-win64/chrome.exe')).find(existsSync);
 }
 assert(executablePath,'本机没有可用的测试浏览器；未自动下载软件');
 browser=await chromium.launch({headless:true,executablePath});
 const page=await browser.newPage({viewport:{width:1440,height:900}});page.on('pageerror',e=>receipt.errors.push(e.message));
 await page.goto('http://127.0.0.1:'+server.address().port);await page.getByRole('button',{name:'计算依据',exact:true}).waitFor();
 async function verifyInfo(name,target){
  const button=page.getByRole('button',{name,exact:true});await button.scrollIntoViewIfNeeded();const region=page.locator(target),before=await region.boundingBox(),date=await page.getByLabel('业务日期',{exact:true}).inputValue(),selection=await page.getByTestId('selection').textContent();
  await button.click();const dialog=page.getByRole('dialog',{name,exact:true});await dialog.waitFor();const after=await region.boundingBox();assert.deepEqual(after,before,name+'不能挤动正文');assert.equal(await page.getByLabel('业务日期',{exact:true}).inputValue(),date);assert.equal(await page.getByTestId('selection').textContent(),selection);assert.equal(await page.getByRole('dialog').count(),1);
  await page.keyboard.press('Escape');await dialog.waitFor({state:'detached'});assert.equal(await button.evaluate(el=>el===document.activeElement),true,name+'关闭后焦点返回入口');
 }
 await verifyInfo('计算依据','.energy-risk-layout');await verifyInfo('计算口径','section[aria-label="复盘配对统计"]');receipt.checks.push('计算依据与指标口径独立弹窗，正文尺寸、日期、时段保持；Esc关闭并恢复焦点');
 await page.getByRole('button',{name:'记录处理意见',exact:true}).click();await page.getByRole('dialog',{name:'记录风险处理意见',exact:true}).waitFor();await page.getByLabel('风险核对意见',{exact:true}).fill('界面测试，不提交');await page.keyboard.press('Escape');assert.equal(await page.getByRole('dialog').count(),0);receipt.checks.push('风险处理表单使用弹窗，取消未触发业务提交');
 await page.getByRole('button',{name:/^本版本已解除\s*1\s*项$/}).click();await page.getByRole('dialog').getByRole('button',{name:'21:00',exact:true}).click();assert.equal(await page.getByRole('dialog').count(),0);assert.match(await page.getByTestId('selection').textContent(),/21:00/);receipt.checks.push('记录中的时段定位关闭详情后回到对应小时');
 await page.getByRole('button',{name:'改进待办',exact:true}).click();const add=page.getByRole('button',{name:'提出改进事项',exact:true});await add.waitFor();await add.click();await page.getByRole('dialog',{name:'提出改进事项',exact:true}).waitFor();await page.getByLabel('改进事项名称',{exact:true}).fill('界面测试草稿');await page.keyboard.press('Escape');await add.click();assert.equal(await page.getByLabel('改进事项名称',{exact:true}).inputValue(),'界面测试草稿');await page.keyboard.press('Escape');receipt.checks.push('新增事项独立弹窗，取消保留未提交草稿');
 await verifyInfo('结果来源与计算关系','.energy-detail');
 await page.setViewportSize({width:375,height:812});await page.getByRole('button',{name:'计算依据',exact:true}).click();await page.getByRole('dialog').waitFor();await page.screenshot({path:path.join(out,'mobile-dialog.png')});assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth+1),false);await page.keyboard.press('Escape');receipt.checks.push('窄屏弹窗无横向溢出');
 assert.equal(posts,0);assert.deepEqual(receipt.errors,[]);receipt.status='passed';writeFileSync(path.join(out,'ui-receipt.json'),JSON.stringify(receipt,null,2));console.log(JSON.stringify(receipt));
}finally{if(browser)await browser.close();await new Promise(resolve=>server.close(resolve));}
