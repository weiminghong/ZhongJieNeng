// Existing provider and saved evidence in the isolated product service, never production.
const {chromium}=require('../runtime/ui-qa/node_modules/playwright');
const fs=require('fs'),crypto=require('crypto');
const base='http://127.0.0.1:18503',directory='runtime/llm-ui-copy';
(async()=>{
 fs.mkdirSync(directory,{recursive:true});
 const browser=await chromium.launch({headless:true,executablePath:process.env.CECEP_UI_BROWSER||'C:/Users/wmh/AppData/Local/ms-playwright/chromium-1208/chrome-win64/chrome.exe'});
 const context=await browser.newContext({viewport:{width:1440,height:1100}}),page=await context.newPage();const errors=[];page.on('pageerror',e=>errors.push(e.message));
 try{
  const password=crypto.randomBytes(24).toString('base64url');const r=await context.request.post(base+'/api/v1/auth/register',{data:{username:'llm_ui_'+crypto.randomBytes(8).toString('hex'),display_name:'外部模型隔离验收',password,confirm_password:password}});if(!r.ok())throw new Error('clone login failed');
  const response=await context.request.post(base+'/api/v1/simulation/commands',{timeout:60000,data:{action:'plan',day:'2025-11-29',cutoff_at:'2025-11-29T12:00:00+08:00',knowledge_mode:'retrospective_learning',reason:'真实外部模型页面证据验收，仅在隔离副本',key:crypto.randomBytes(16).toString('hex')}});
  if(!response.ok())throw new Error('clone plan failed '+response.status());const created=await response.json();if(created.mode!=='llm_assisted'||created.provider_status!=='succeeded')throw new Error('provider result not verified');
  await page.goto(base);await page.evaluate(id=>sessionStorage.setItem('sim-plan:2025-11-29',id),created.version_id);
  await page.goto(base+'/?'+new URLSearchParams({source:'market:shandong',tab:'plan',date:'2025-11-29',task:'pv_day_ahead_reference',cutoff_at:'2025-11-29T12:00:00+08:00'}));
  await page.getByRole('heading',{name:'方案对照',exact:true}).waitFor();await page.getByRole('button',{name:'分析全文',exact:true}).click();
  await page.getByRole('heading',{name:'大模型辅助分析',exact:true}).waitFor();await page.getByLabel('已选分析重点').getByRole('button').first().waitFor();
  await page.screenshot({path:directory+'/01-verified-analysis.png'});
  const count=await page.getByLabel('已选分析重点').getByRole('button').count();if(count>1)await page.getByLabel('已选分析重点').getByRole('button').nth(1).click();
  await page.getByLabel('本条概要对应依据').waitFor();await page.screenshot({path:directory+'/02-claim-evidence.png'});
  await page.getByRole('button',{name:'依据与经验',exact:true}).click();await page.getByRole('button',{name:'原文',exact:true}).click();
  await page.getByRole('button',{name:'定位原文',exact:true}).first().click();await page.getByRole('dialog').getByRole('heading',{name:'核对引用原文',exact:true}).waitFor();await page.getByRole('link',{name:'查看授权原件',exact:true}).waitFor();
  await page.screenshot({path:directory+'/03-original.png'});await page.getByRole('button',{name:'关闭原文弹窗',exact:true}).click();
  await page.getByRole('button',{name:'分析全文',exact:true}).click();await page.setViewportSize({width:390,height:844});
  if(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth))throw new Error('narrow page overflow');await page.screenshot({path:directory+'/04-mobile.png'});
  if(errors.length)throw new Error('page script errors');fs.writeFileSync(directory+'/receipt.json',JSON.stringify({status:'passed_isolated_real_provider_ui',version_id:created.version_id,claims:count,errors,production_actions:false,formal_browser:'pending_login_takeover'},null,2));
  console.log(JSON.stringify({status:'passed',claims:count,errors,scope:'isolated real-provider page'}));
 }catch(e){await page.screenshot({path:directory+'/failure.png'});throw e;}finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
