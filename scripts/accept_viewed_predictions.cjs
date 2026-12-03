// Existing weights on a loopback-only acceptance copy. Never create production accounts.
const {chromium}=require('../runtime/ui-qa/node_modules/playwright');
const fs=require('fs'),crypto=require('crypto');
const base='http://127.0.0.1:18515',dir='runtime/date-forecast-ui';fs.mkdirSync(dir,{recursive:true});
(async()=>{
 const browser=await chromium.launch({headless:true,executablePath:'C:/Users/wmh/AppData/Local/ms-playwright/chromium-1208/chrome-win64/chrome.exe'}),context=await browser.newContext({viewport:{width:1440,height:810}}),page=await context.newPage();
 const errors=[],requests=[],commands=[],checks=[];page.on('pageerror',e=>errors.push(e.message));
 page.on('request',r=>{if(r.url().includes('/api/v1/simulation/context'))requests.push(Object.fromEntries(new URL(r.url()).searchParams));if(r.url().endsWith('/api/v1/simulation/commands')&&r.method()==='POST')commands.push(r.postDataJSON());});
 try{
  const password=crypto.randomBytes(32).toString('base64url');const auth=await context.request.post(base+'/api/v1/auth/register',{data:{username:'date_qa_'+crypto.randomBytes(6).toString('hex'),display_name:'日期预测隔离验收',password,confirm_password:password}});if(!auth.ok())throw Error('Isolated login failed');
  await context.addInitScript(()=>{if(!sessionStorage.getItem('date-qa-initialized')){sessionStorage.setItem('simulation-cutoff','2025-11-29T12:00');sessionStorage.setItem('simulation-cutoff-target','2025-12-18');sessionStorage.setItem('date-qa-initialized','1');}});
  async function ready(day){
   for(let i=0;i<50;i++){
    const d=await (await context.request.get(base+'/api/v1/simulation/context?'+new URLSearchParams({day,cutoff_at:day+'T12:00:00+08:00'}))).json();
    if(d.tasks?.length===6&&d.tasks.every(t=>t.points.length===t.expected)){console.log(day+' six tasks ready');return d;}
    await page.waitForTimeout(1000);
   }
   throw Error(day+' did not auto-complete');
  }
  await page.goto(base+'/?source=market%3Ashandong&tab=overview&ml_date=2025-12-18');await page.getByRole('heading',{name:'业务总览',exact:true}).waitFor();
  if(await page.getByLabel('业务信息截止').inputValue()!=='2025-12-18T12:00')throw Error('Stale stored cutoff');
  const first=await ready('2025-12-18');checks.push('selected_date_auto_generates_six_tasks_without_manual_action');
  await page.getByRole('tab',{name:'六任务',exact:true}).click();await page.waitForTimeout(2200);await page.screenshot({path:dir+'/12月18日-六项预测.png'});
  await page.reload();await page.getByRole('heading',{name:'业务总览',exact:true}).waitFor();if(await page.getByLabel('业务信息截止').inputValue()!=='2025-12-18T12:00')throw Error('Reload cutoff drift');checks.push('date_and_cutoff_survive_reload');
  await page.getByLabel('交易日期',{exact:true}).fill('2025-12-19');await page.waitForFunction(()=>document.querySelector('input[aria-label="业务信息截止"]')?.value==='2025-12-19T12:00');
  await ready('2025-12-19');if(requests.some(q=>q.day==='2025-12-19'&&q.cutoff_at?.slice(0,10)!=='2025-12-19'))throw Error('Date request used previous cutoff');checks.push('date_change_has_no_stale_cutoff_request');
  const before=commands.length;await page.getByLabel('交易日期',{exact:true}).fill('2025-12-18');await page.waitForTimeout(2400);const again=await ready('2025-12-18');if(commands.slice(before).some(x=>x.day==='2025-12-18'))throw Error('Existing complete date was requeued');
  if(first.tasks.some((t,i)=>t.run_id!==again.tasks[i].run_id))throw Error('Saved prediction changed on revisit');checks.push('revisit_reuses_saved_results');
  await page.getByLabel('交易日期',{exact:true}).fill('2024-01-04');await page.getByText(/当前日期没有符合边界的已有训练模型/).first().waitFor({timeout:15000});checks.push('unsupported_model_date_explains_reason');
  await page.goto(base+'/?'+new URLSearchParams({source:'market:shandong',tab:'overview',ml_date:'2025-12-18',cutoff_at:'2025-11-29T12:00:00+08:00'}));await page.getByText(/信息截止早于现有模型可预测时间/).waitFor();
  await page.getByRole('button',{name:'按业务日12:00查看',exact:true}).click();await page.waitForFunction(()=>document.querySelector('input[aria-label="业务信息截止"]')?.value==='2025-12-18T12:00');checks.push('explicit_early_cutoff_is_explained_and_can_be_corrected');
  await page.waitForTimeout(700);await page.screenshot({path:dir+'/12月18日-总览.png'});
  if(errors.length)throw Error(errors.join(','));fs.writeFileSync(dir+'/receipt.json',JSON.stringify({status:'passed_isolated_real_model_ui',checks,errors,manual_predict_clicks:0,training:false,production_actions:false},null,2));console.log(JSON.stringify(checks));
 }catch(e){await page.screenshot({path:dir+'/failure.png'});fs.writeFileSync(dir+'/failure.txt',String(e));throw e;}finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
