// Real built product against an isolated GB10 copy, with no production writes.
const {chromium}=require('../runtime/ui-qa/node_modules/playwright');
const fs=require('fs'),crypto=require('crypto');
const base='http://127.0.0.1:18529';
const folder='runtime/prediction-inputs-ui';
fs.mkdirSync(folder,{recursive:true});
(async()=>{
 const browser=await chromium.launch({headless:true,executablePath:'C:/Users/wmh/AppData/Local/ms-playwright/chromium-1208/chrome-win64/chrome.exe'});
 const checks=[],errors=[];
 const context=await browser.newContext({viewport:{width:1440,height:1000}});
 const page=await context.newPage();page.on('pageerror',e=>errors.push(e.message));
 try{
  const password=crypto.randomBytes(24).toString('base64url');
  const auth=await context.request.post(base+'/api/v1/auth/register',{data:{username:'inputs_ui_'+crypto.randomBytes(8).toString('hex'),display_name:'隔离页面核验',password,confirm_password:password}});
  if(!auth.ok())throw new Error('Isolated authentication failed '+auth.status());
  await page.goto(base+'/?source=market%3Ashandong&tab=operating&date=2025-11-29');
  await page.getByRole('heading',{name:'预测数据准备',exact:true}).waitFor();
  const rows=page.locator('.prediction-input-row');
  await rows.nth(4).waitFor({state:'visible'});
  if(await rows.count()!==5)throw new Error('Expected five categories');
  if(await page.getByText('预留 · 未接入',{exact:true}).count()!==5)throw new Error('Missing honest status');
  if(await page.locator('input[type=file]').count())throw new Error('Unexpected upload control');
  checks.push('five_categories_without_profile_or_fake_upload');
  await page.screenshot({path:folder+'/01-overview.png',fullPage:true});
  for(const name of ['天气预报','天气实测','本站功率','设备与运行事件','电厂基础参数']){
   const opener=page.getByRole('button',{name:'查看'+name+'字段与用途',exact:true});
   await opener.click();
   const dialog=page.getByRole('dialog',{name:name+' · 字段与用途',exact:true});
   await dialog.getByRole('heading',{name:'所需字段',exact:true}).waitFor();
   await dialog.getByRole('heading',{name:'接入后怎样处理',exact:true}).waitFor();
   if(await dialog.locator('.prediction-input-fields dt').count()<10)throw new Error('Incomplete field guide '+name);
   if(name==='天气预报')await page.screenshot({path:folder+'/02-weather-fields.png'});
   if(name==='电厂基础参数')await page.screenshot({path:folder+'/03-station-fields.png'});
   await page.keyboard.press('Escape');
   if(await page.getByRole('dialog').count())throw new Error('Escape did not close');
   if(!await opener.evaluate(el=>el===document.activeElement))throw new Error('Focus not restored');
   checks.push(name+'_fields_processing_and_keyboard');
  }
  await page.getByRole('button',{name:'经营资料',exact:true}).click();
  await page.getByLabel('浙江经营业务步骤').waitFor();
  await page.getByRole('button',{name:'预测数据准备',exact:true}).click();
  await page.getByRole('heading',{name:'预测数据准备',exact:true}).waitFor();
  checks.push('existing_operating_records_preserved');
  await page.locator('.prediction-input-row').nth(4).waitFor({state:'visible'});
  await page.setViewportSize({width:375,height:812});
  await page.screenshot({path:folder+'/04-mobile.png',fullPage:true});
  if(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth+1))throw new Error('Mobile horizontal overflow');
  await page.getByRole('button',{name:'查看天气预报字段与用途',exact:true}).click();
  await page.screenshot({path:folder+'/05-mobile-dialog.png'});
  if(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth+1))throw new Error('Dialog horizontal overflow');
  await page.keyboard.press('Escape');checks.push('mobile_width_and_modal');
  await page.route('**/api/v1/operations/prediction-data-catalog',route=>route.fulfill({status:503,contentType:'application/json',body:JSON.stringify({detail:'接入说明暂时不可读'})}));
  await page.reload();
  await page.getByRole('alert').filter({hasText:'数据读取失败'}).waitFor();
  if(await page.locator('.prediction-input-row').count())throw new Error('Failure displayed stale success');
  checks.push('explicit_error_no_stale_catalog');
  if(errors.length)throw new Error(errors.join('\n'));
  await context.request.post(base+'/api/v1/auth/logout');
  fs.writeFileSync(folder+'/receipt.json',JSON.stringify({environment:'isolated_actual_product',checks,errors,productionWrites:false},null,2));
  console.log(JSON.stringify({passed:checks.length,errors,productionWrites:false}));
 }finally{await context.close();await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
