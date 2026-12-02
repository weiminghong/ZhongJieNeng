// Real product UI on a loopback-only isolated acceptance service. Never production.
const {chromium}=require('../runtime/ui-qa/node_modules/playwright');
const fs=require('fs'),crypto=require('crypto');
const base=process.env.CECEP_UI_ACCEPTANCE_URL||'http://127.0.0.1:18503';
if(new URL(base).hostname!=='127.0.0.1'||new URL(base).port!=='18503')throw new Error('Isolated loopback service required');
(async()=>{
 const browser=await chromium.launch({headless:true,executablePath:process.env.CECEP_UI_BROWSER||'C:/Users/wmh/AppData/Local/ms-playwright/chromium-1208/chrome-win64/chrome.exe'});
 const directory='runtime/scoped-ui-copy';fs.mkdirSync(directory,{recursive:true});
 const context=await browser.newContext({viewport:{width:1440,height:1000}}),page=await context.newPage();
 const errors=[],failures=[],checks=[];page.on('pageerror',e=>errors.push(e.message));
 page.on('response',r=>{if(r.url().includes('/api/v1/')&&r.status()>=500)failures.push({path:new URL(r.url()).pathname,status:r.status()});});
 try{
  const password=crypto.randomBytes(24).toString('base64url');
  const result=await context.request.post(base+'/api/v1/auth/register',{data:{username:'scoped_ui_'+crypto.randomBytes(8).toString('hex'),display_name:'隔离页面验收',password,confirm_password:password}});
  if(!result.ok())throw new Error('Isolated registration failed '+result.status());
  async function goto(tab,task='pv_day_ahead_reference'){
   await page.goto(base+'/?'+new URLSearchParams({source:'market:shandong',tab,date:'2025-11-29',task,cutoff_at:'2025-11-29T12:00:00+08:00'}));
   await page.locator('.energy-scroll').waitFor();
   if(['overview','raw','forecast','intraday','plan','review'].includes(tab))await page.locator('.simulation-runtime-line').waitFor();
  }
  await goto('overview');await page.getByRole('heading',{name:'重点核对时段',exact:true}).waitFor();
  await page.screenshot({path:directory+'/01-home.png'});checks.push('home_real_scoped_results');
  await page.getByRole('button',{name:'日前预测核对',exact:true}).click();
  await page.locator('.heat-cell').first().waitFor();
  if(await page.locator('.heat-cell').count()!==96)throw new Error('Quarter map must have96 native points');
  await page.getByRole('button',{name:/^09:15 ·/}).click();
  await page.getByLabel('所选时段详情').getByText('09:15—09:30',{exact:true}).waitFor();
  await page.getByRole('button',{name:'本时段原始数据',exact:true}).click();
  await page.getByRole('dialog').getByText(/源文件第/).first().waitFor();
  await page.screenshot({path:directory+'/02-same-point-original.png'});
  await page.getByRole('dialog').getByRole('button',{name:'关闭弹窗'}).click();
  await page.getByRole('button',{name:/全部输入/}).click();
  await page.getByRole('heading',{name:'两日前同期目标值',exact:true}).waitFor();
  await page.getByText('实际参考历史',{exact:true}).waitFor();
  if(await page.getByRole('dialog').count()!==1)throw new Error('Nested model input dialogs');
  await page.screenshot({path:directory+'/03-input-lineage.png'});
  await page.getByRole('button',{name:/^两日前目标均值/}).click();
  await page.getByLabel('模型输入的历史窗口').waitFor();
  await page.screenshot({path:directory+'/03-input-window.png'});
  await page.getByRole('button',{name:'核对组成原值',exact:true}).click();
  await page.getByRole('dialog').getByText(/第.*行/).first().waitFor();
  await page.getByRole('dialog').getByRole('button',{name:'关闭弹窗'}).click();
  checks.push('quarter_cell_detail_raw_original_input_lineage_linked');
  await page.getByRole('button',{name:'背景',exact:true}).click();
  await page.getByRole('button',{name:/^查看八类背景对照/}).click();
  await page.getByLabel('所选区间供需背景对照').waitFor();
  await page.screenshot({path:directory+'/03-supply-comparison.png'});
  await page.getByRole('button',{name:/^风电，MW，源参考/}).click();
  await page.getByRole('dialog').getByRole('heading',{name:'09:15 · 风电',exact:true}).waitFor();
  if(await page.getByRole('dialog').count()!==1)throw new Error('Background to source opened nested dialogs');
  if(await page.getByRole('dialog').locator('tbody tr').count()!==1)throw new Error('Background did not locate selected field/interval');
  await page.getByRole('dialog').getByRole('button',{name:'关闭弹窗'}).click();
  checks.push('supply_comparison_selects_same_field_and_interval');
  await page.getByRole('button',{name:'历史日历',exact:true}).click();
  await page.locator('.history-day').last().waitFor();
  await page.locator('.history-day').filter({has:page.locator('b',{hasText:'29'})}).waitFor();
  await page.screenshot({path:directory+'/04-calendar.png'});
  checks.push('complete_month_calendar_with_saved_result');
  for(const task of ['da_price_reference','prebid_spread_reference','intraday_spread_reference']){
   await goto(task.includes('intraday')?'intraday':'forecast',task);
   await page.locator('.heat-cell').first().waitFor();
   if(await page.locator('.heat-cell').count()!==24)throw new Error('Hourly map count '+task);
   await page.getByRole('button',{name:/^09:00—10:00 ·/}).click();
   await page.getByLabel('所选时段详情').getByText('09:00—10:00',{exact:true}).waitFor();
  }
  checks.push('three_hourly_native_maps_and_detail_intervals');
  await goto('raw');
  await page.getByLabel('字段组与小时质量分布').waitFor();
  await page.getByRole('button',{name:'光伏与风电 09时 · 可用',exact:true}).click();
  await page.getByLabel('原始数据所选区间').getByText('09:00—09:15',{exact:true}).waitFor();
  checks.push('quality_map_to_source_group_and_same_interval');
  const draft=await (await context.request.post(base+'/api/v1/simulation/commands',{data:{action:'plan',day:'2025-11-29',cutoff_at:'2025-11-29T12:00:00+08:00',key:crypto.randomBytes(16).toString('hex'),reason:'隔离副本页面流程验收'}})).json();
  if(!draft.version_id)throw new Error('No acceptance draft');
  await page.evaluate(id=>sessionStorage.setItem('sim-plan:2025-11-29',id),draft.version_id);
  await goto('plan');
  await page.getByRole('button',{name:'核对本时段依据',exact:true}).waitFor();
  await page.getByRole('button',{name:'修改本时段',exact:true}).click();
  const number=page.getByRole('dialog').getByLabel('人工参考值');
  await page.waitForFunction(()=>document.querySelector('dialog input[type=number]')?.value!=='');
  await number.fill(String(Number(await number.inputValue())+1));
  await page.getByLabel('本次操作依据',{exact:true}).fill('隔离副本验证人工修改，不作为正式用户操作');
  await page.getByRole('button',{name:'另存版本并重算差值',exact:true}).click();
  await page.getByRole('dialog').waitFor({state:'hidden'});
  await page.getByLabel('人工修改差量').waitFor();
  await page.getByRole('button',{name:'确认归档',exact:true}).click();
  await page.getByLabel('本次操作依据',{exact:true}).fill('隔离副本归档验收');
  await page.getByRole('button',{name:'确认方案并归档',exact:true}).click();
  await page.getByRole('button',{name:'配对实际',exact:true}).click();
  await page.getByLabel('本次操作依据',{exact:true}).fill('隔离副本共同区间对照');
  await page.getByRole('button',{name:'确认执行',exact:true}).click();
  await page.getByLabel('共同样本复盘图表').waitFor();
  await page.getByRole('button',{name:'保存复盘意见',exact:true}).click();
  await page.getByLabel('复盘意见',{exact:true}).fill('本次副本对照尚不能证明策略改善');
  await page.getByLabel('本次操作依据',{exact:true}).fill('隔离副本意见提交验收');
  await page.getByRole('button',{name:'确认执行',exact:true}).click();
  await page.getByText('本次副本对照尚不能证明策略改善',{exact:true}).waitFor();
  checks.push('real_ui_plan_edit_new_version_archive_review_confirm');
  for(const tab of ['raw','plan','review']){
   await goto(tab);
   if(tab==='raw')await page.getByLabel('字段组与小时质量分布').waitFor();
   else await page.getByRole('heading',{name:tab==='plan'?'方案对照':'实际对照',exact:true}).waitFor();
   await page.screenshot({path:directory+'/05-'+tab+'.png'});
   if(tab==='plan')await page.getByLabel('人工修改差量').screenshot({path:directory+'/05-plan-difference.png'});
   if(tab==='review')await page.getByLabel('共同样本复盘图表').screenshot({path:directory+'/05-review-difference.png'});
   if(tab==='plan'){await page.getByRole('button',{name:'核对本时段依据',exact:true}).click();const graph=page.getByLabel('证据核对工作区');await graph.scrollIntoViewIfNeeded();if(await graph.evaluate(e=>e.scrollWidth>e.clientWidth+1))throw new Error('Evidence relationship overflow');await graph.screenshot({path:directory+'/05-plan-evidence.png'});await page.screenshot({path:directory+'/05-plan-evidence-page.png'});}
  }
  for(const tab of ['overview','raw','forecast','intraday','plan','review','history','knowledge','knowledge-graph','rules','agent-tasks','learning','rsi','operating','settings']){
   await goto(tab);await page.locator('.energy-scroll').waitFor();
   const overflow=await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth);
   if(overflow)throw new Error('Desktop page overflow '+tab);
  }
  checks.push('all_retained_routes_readonly');
  await goto('intraday','pv_intraday_reference');
  await page.getByText(/当前截止真实修订/).waitFor();
  await page.screenshot({path:directory+'/06-revision.png'});
  await page.setViewportSize({width:390,height:844});
  await page.screenshot({path:directory+'/07-mobile.png'});
  if(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth))throw new Error('Mobile overflow');
  if(errors.length||failures.length)throw new Error(JSON.stringify({errors,failures}));
  fs.writeFileSync(directory+'/receipt.json',JSON.stringify({status:'passed_isolated_ui',checks,errors,failures,production_browser:'pending_manual_sign_in',production_actions:false},null,2));
  console.log(JSON.stringify({checks,errors,failures,scope:'isolated UI, not a production user tour'}));
 }catch(error){await page.screenshot({path:directory+'/failure.png'});fs.writeFileSync(directory+'/failure.txt',String(error));throw error;}
 finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
