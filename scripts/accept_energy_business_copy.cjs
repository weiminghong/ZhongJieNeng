// Server-only acceptance against an isolated database snapshot and the built UI.
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
if(process.platform!=='linux')throw Error('请在服务器候选中执行界面验收。');
const base=process.env.CECEP_UI_BASE_URL;
if(!base||new URL(base).hostname!=='127.0.0.1'||new URL(base).port==='8503'||process.env.CECEP_UI_ISOLATED!=='1')throw Error('仅验证明确隔离的服务。');
const {chromium}=require(process.env.CECEP_PLAYWRIGHT_MODULE||'playwright');
const out=path.resolve(process.env.CECEP_UI_OUT||'runtime/business-copy-qa');
assert.ok(out.startsWith(path.resolve('runtime')+path.sep));fs.mkdirSync(out,{recursive:true});
const forbidden=/研究资料已连接|公开市场研究原型|量价结果概览|保存预测与业务接续|当前保存范围|小时已保存/;
(async()=>{
 const browser=await chromium.launch({headless:true,executablePath:process.env.CECEP_BROWSER_EXECUTABLE,args:['--no-sandbox']});
 const receipt={commit:require('node:child_process').execFileSync('git',['rev-parse','HEAD'],{encoding:'utf8'}).trim(),production:false,data:'isolated real-data snapshot',routes:[],states:[],pageErrors:[],blockedBusinessWrites:[]};
 try{
  const c=await browser.newContext({baseURL:base,viewport:{width:1440,height:810},locale:'zh-CN'}),p=await c.newPage();
  p.on('pageerror',e=>receipt.pageErrors.push(e.message));
  const password=require('node:crypto').randomBytes(24).toString('base64url');
  assert.ok((await c.request.post('/api/v1/auth/register',{data:{username:'copy_'+Date.now(),display_name:'界面精简核对',password,confirm_password:password}})).ok());
  await p.route('**/api/**',route=>{
   const request=route.request();
   if(!['GET','HEAD','OPTIONS'].includes(request.method())){
    receipt.blockedBusinessWrites.push({method:request.method(),path:new URL(request.url()).pathname});
    return route.fulfill({status:403,contentType:'application/json',body:JSON.stringify({detail:'隔离核验仅查看已有记录。'})});
   }
   return route.continue();
  });
  const catalog=await(await c.request.get('/api/v1/energy/catalog')).json(),source=catalog.default_source,day='2025-12-18';
  const ctx=await(await c.request.get('/api/v1/energy/context?'+new URLSearchParams({source_id:source,day,cutoff:day+'T23:59:59Z',mode:'reconstruction'}))).json();
  const plan=ctx.plans?.[0]?.id;
  const routes=[['home','home','pv_day'],['power-day','day','pv_day'],['power-update','intraday','pv_update'],['price-day','day','price_day'],['spread','intraday','price_update'],['sites','sites'],['data','data'],['plan','plan'],['proposals','proposals'],['corrections','corrections'],['review','review'],['evidence','evidence']];
  async function check(name,screenshot=true){
   assert.doesNotMatch(await p.locator('body').innerText(),forbidden,name);
   assert.equal(await p.locator('.energy-topbar h1').count(),1,name);
   assert.equal(await p.locator('.energy-topbar-context,.business-home-heading,.business-task-summary,.business-chart-role').count(),0,name);
   const geometry=await p.evaluate(()=>({width:innerWidth,scroll:document.documentElement.scrollWidth}));
   assert.ok(geometry.scroll<=geometry.width+2,JSON.stringify({name,...geometry}));
   if(screenshot)await p.screenshot({path:path.join(out,name+'.png'),fullPage:true});
   return geometry;
  }
  for(const [name,page,task] of routes){
   await p.setViewportSize({width:1440,height:810});
   await p.goto('/?'+new URLSearchParams({page,day,...(task?{task}:{}),...(plan&&['plan','evidence'].includes(page)?{plan}:{})}));
   await p.locator('.energy-app').waitFor();
   if(task){await p.locator('.energy-chart canvas').first().waitFor();}
   await p.waitForTimeout(400);
   const title=await p.locator('.energy-topbar h1').innerText();
   if(name==='home'){
    assert.equal(await p.locator('[data-function]').count(),4);
    assert.equal(await p.locator('[data-function] > .energy-home-error-summary').count(),4);
    assert.equal(await p.locator('.energy-chart canvas').count(),2);
   }
   for(const [width,height] of [[1440,810],[1280,720],[1720,720],[375,812]]){
    await p.setViewportSize({width,height});await p.waitForTimeout(100);
    receipt.routes.push({name,title,...await check(name+'-'+width,width===1440||width===375)});
   }
  }
  const historicalCutoff=new Date(Date.parse(day+'T00:00:00Z')+86400000).toISOString();const historical=await(await c.request.get('/api/v1/energy/history-context?'+new URLSearchParams({source_id:source,day,cutoff:historicalCutoff}))).json();
  await p.setViewportSize({width:1440,height:810});await p.goto('/?'+new URLSearchParams({page:'home',day}));await p.locator('.energy-chart canvas').first().waitFor();
  receipt.errorMetrics=[];
  for(const task of ['pv_day','pv_update','price_day','price_update']){
   const field=task.startsWith('pv')?'solar_actual_mw':task==='price_day'?'dam_lmp':'rt_minus_da_lmp';
   const errors=historical.points.flatMap(point=>{
    const predicted=task==='price_update'?point.predictions[task]?.correction:point.predictions[task]?.value,actual=field==='solar_actual_mw'?point.pv_comparison:point.observation_values?.[field];
    return point.actual_visible&&(point.field_availability?.[field]?.available??true)&&typeof predicted==='number'&&Number.isFinite(predicted)&&typeof actual==='number'&&Number.isFinite(actual)?[predicted-actual]:[];
   });
   const expected={mae:errors.length?errors.reduce((s,e)=>s+Math.abs(e),0)/errors.length:null,rmse:errors.length?Math.sqrt(errors.reduce((s,e)=>s+e*e,0)/errors.length):null,bias:errors.length?errors.reduce((s,e)=>s+e,0)/errors.length:null};
   const card=p.locator('[data-function="'+task+'"]');await card.waitFor();
   const texts=await card.locator('.energy-home-error-summary > span > b').allInnerTexts();assert.equal(texts.length,2);
   for(const [index,key] of ['mae','rmse'].entries())if(expected[key]!==null)assert.ok(Math.abs(Number(texts[index].replaceAll(',',''))-expected[key])<=.00501,JSON.stringify({task,key,text:texts[index],expected:expected[key]}));
   await card.click();const title={pv_day:'日前出力误差',pv_update:'日内出力修正误差',price_day:'日前电价误差',price_update:'日前—实时价差误差'}[task];await p.getByRole('heading',{name:title,exact:true}).waitFor();
   const values=await p.locator('.energy-selected-error dd').allInnerTexts();assert.equal(values.length,3);
   if(expected.bias!==null)assert.ok(Math.abs(Number(values[2].replaceAll(',',''))-expected.bias)<=.00501);
   receipt.errorMetrics.push({task,count:errors.length,...expected});
  }
  receipt.states.push('真实历史数据独立复算四模块MAE/RMSE及右侧Bias，显示舍入一致');
  await p.setViewportSize({width:1440,height:810});await p.goto('/?page=data');
  for(const name of ['天气','光伏与风电','系统负荷','源预报','价格分项']){
   await p.getByRole('navigation',{name:'数据类别'}).getByRole('button',{name,exact:true}).click();await p.waitForTimeout(100);await check('data-'+name);receipt.states.push('基础数据：'+name);
  }
  for(const name of ['历史管理','合作方接入']){
   await p.getByRole('button',{name,exact:true}).click();await p.waitForTimeout(150);await check('data-'+name);receipt.states.push(name);
  }
  for(const [name,page,task] of routes.filter(x=>x[2]&&x[0]!=='home')){
   await p.goto('/?'+new URLSearchParams({page,task,day}));await p.locator('.energy-chart canvas').first().waitFor();
   for(const tab of ['误差分析','关联数据','历史结果']){
    await p.getByRole('button',{name:tab,exact:true}).click();await p.waitForTimeout(100);await check(name+'-'+tab);receipt.states.push(name+'：'+tab);
   }
  }
  await p.goto('/?page=proposals');await p.getByRole('button',{name:'提出改进',exact:true}).click();await p.getByRole('dialog').waitFor();await check('proposal-dialog');await p.keyboard.press('Escape');receipt.states.push('提案弹窗只读检查');
  if(plan){
   await p.goto('/?'+new URLSearchParams({page:'plan',plan,day}));
   for(const name of ['查看完整审核','依据与记录','改进意见']){
    const button=p.getByRole('button',{name,exact:name!=='查看完整审核'});
    await button.click();await p.getByRole('dialog').waitFor();await check('plan-'+name);await p.keyboard.press('Escape');await p.getByRole('dialog').waitFor({state:'hidden'});receipt.states.push('方案：'+name);
   }
  }
  await p.goto('/?'+new URLSearchParams({page:'review',day}));await p.getByRole('button',{name:'历史报告',exact:true}).click();await p.getByRole('dialog').waitFor();await p.waitForTimeout(200);await check('review-history');
  const report=p.locator('.epr-history-item').first();
  if(await report.count()){await report.click();await p.waitForTimeout(300);await check('review-saved-report');receipt.states.push('已有真实复盘报告只读检查');}
  else{await p.keyboard.press('Escape');receipt.states.push('当前来源无已有报告，核对空态与历史报告窗口');}
  await p.route('**/api/v1/energy/source-history?*',route=>route.fulfill({status:503,contentType:'application/json',body:JSON.stringify({detail:'资料暂不可用，请稍后重试。'})}));
  await p.goto('/?page=data');await p.getByRole('alert').filter({hasText:'资料暂不可用'}).waitFor();await check('data-error-fixture');await p.unroute('**/api/v1/energy/source-history?*');
  await p.route('**/api/v1/energy/source-history?*',route=>route.fulfill({status:200,contentType:'application/json',body:JSON.stringify({start:day,end:day,available_start:day,available_end:day,observed_until:day+'T23:59:59Z',rows:[]})}));
  await p.goto('/?page=data');await p.getByText('这个范围暂无数据，请选择其他日期。',{exact:true}).waitFor();await check('data-empty-fixture');
  receipt.states.push('明确软件夹具：数据失败和空态仍可见');
  assert.deepEqual(receipt.pageErrors,[]);
  receipt.status='passed_isolated_only';
 }catch(error){receipt.status='failed';receipt.error=String(error);throw error;}
 finally{fs.writeFileSync(path.join(out,'receipt.json'),JSON.stringify(receipt,null,2));await browser.close();}
 console.log(JSON.stringify({status:receipt.status,routes:receipt.routes.length,states:receipt.states,pageErrors:receipt.pageErrors}));
})().catch(error=>{console.error(error);process.exitCode=1;});
