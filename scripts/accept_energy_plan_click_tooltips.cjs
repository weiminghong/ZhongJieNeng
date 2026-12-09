const {chromium}=require(process.env.CECEP_PLAYWRIGHT_MODULE||'playwright');
const assert=require('node:assert/strict'),fs=require('node:fs');
const base=process.env.CECEP_UI_BASE_URL;
if(process.platform!=='linux'||process.env.CECEP_UI_ISOLATED!=='1'||!base||new URL(base).hostname!=='127.0.0.1'||new URL(base).port==='8503')throw Error('仅在服务器隔离服务核验。');
const out='runtime/plan-click-tooltip-check';fs.mkdirSync(out,{recursive:true});
(async()=>{
 const browser=await chromium.launch({headless:true,executablePath:process.env.CECEP_CHROMIUM_PATH,args:['--no-sandbox']});
 const receipt={commit:require('node:child_process').execFileSync('git',['rev-parse','HEAD'],{encoding:'utf8'}).trim(),status:'running',checks:[],pageErrors:[],businessWrites:[],production:false};
 try{
  const context=await browser.newContext({baseURL:base,viewport:{width:1440,height:810},locale:'zh-CN',hasTouch:true}),page=await context.newPage(),password=require('node:crypto').randomBytes(24).toString('base64url');
  assert.ok((await context.request.post('/api/v1/auth/register',{data:{username:'plan_tip_'+Date.now(),display_name:'方案图点击核验',password,confirm_password:password}})).ok());
  page.on('pageerror',error=>receipt.pageErrors.push(error.message));
  await page.route('**/api/**',route=>{if(!['GET','HEAD','OPTIONS'].includes(route.request().method())){receipt.businessWrites.push(new URL(route.request().url()).pathname);return route.fulfill({status:403,contentType:'application/json',body:'{"detail":"隔离核验只读"}'});}return route.continue();});
  const planId=process.env.CECEP_PLAN_CLICK_PLAN_ID;assert.ok(planId);
  const response=await context.request.get('/api/v1/energy/plans/'+planId);assert.ok(response.ok());const plan=await response.json(),before=structuredClone(plan.points);
  const usable=plan.points.map((p,i)=>({p,i})).filter(({p})=>[p.pv,p.model_pv].some(v=>typeof v==='number'&&Number.isFinite(v))&&[p.price,p.model_price].some(v=>typeof v==='number'&&Number.isFinite(v)));assert.ok(usable.length>=2);
  const first=usable[0].i,second=usable[1].i;
  const url=id=>'/?'+new URLSearchParams({page:'plan',plan:id,task:'pv_update'});
  await page.goto(url(planId));
  const power=page.getByRole('img',{name:'方案功率对照图',exact:true}),price=page.getByRole('img',{name:'方案价格对照图',exact:true}),pvTip=page.locator('.plan-point-tooltip-pv'),priceTip=page.locator('.plan-point-tooltip-price');await power.locator('canvas').waitFor();
  assert.equal(await power.getAttribute('data-chart-interaction'),'independent');assert.equal(await price.getAttribute('data-chart-interaction'),'independent');
  const position=async(chart,index)=>{const box=await chart.boundingBox();return {x:44+(box.width-56)*index/(plan.points.length-1),y:Math.max(20,box.height*.4)};};
  const visible=()=>page.locator('.plan-point-tooltip:visible').count();
  async function pick(chart,index,touch=false){await chart.scrollIntoViewIfNeeded();const point=await position(chart,index);if(touch)await chart.locator('canvas').tap({position:point});else await chart.locator('canvas').click({position:point});await page.waitForFunction(start=>document.querySelector('.plan-time-step time')?.textContent?.includes(start.slice(11,16)),plan.points[index].start);}
  await power.hover({position:await position(power,first)});await page.waitForTimeout(250);assert.equal(await visible(),0);
  await pick(power,first);await pvTip.waitFor({state:'visible'});await priceTip.waitFor({state:'hidden'});assert.equal(await visible(),1);assert.match(await pvTip.innerText(),/模型参考|本版采用/);assert.ok((await pvTip.innerText()).includes(plan.points[first].start.slice(11,16)));
  await price.hover({position:await position(price,second)});await page.waitForTimeout(200);assert.equal(await priceTip.isVisible(),false);assert.ok(await visible()<=1);
  await pick(price,second);await priceTip.waitFor({state:'visible'});await pvTip.waitFor({state:'hidden'});assert.equal(await visible(),1);assert.match(await priceTip.innerText(),/美元\/MWh/);assert.ok((await priceTip.innerText()).includes(plan.points[second].start.slice(11,16)));
  await pick(price,second);await priceTip.waitFor({state:'visible'});assert.equal(await visible(),1);
  await page.screenshot({path:out+'/price-only-1440.png',fullPage:true});
  await page.getByRole('heading',{name:'量价方案',exact:true}).click();await priceTip.waitFor({state:'hidden'});assert.equal(await visible(),0);
  receipt.checks.push('悬停不弹卡；点击功率只显示功率，点击价格关闭功率且只显示价格；重复点击不叠加，所选小时仍联动，点空白关闭');
  const powerRegion=page.getByRole('region',{name:'方案功率对照图',exact:true});await powerRegion.focus();await page.keyboard.press('Enter');await pvTip.waitFor({state:'visible'});await priceTip.waitFor({state:'hidden'});await page.keyboard.press('Escape');await pvTip.waitFor({state:'hidden'});
  await powerRegion.focus();await page.keyboard.press('Space');await pvTip.waitFor({state:'visible'});assert.equal(await visible(),1);await page.keyboard.press('Escape');await pvTip.waitFor({state:'hidden'});
  const baseline=page.getByRole('checkbox',{name:'显示日前基线',exact:true});await baseline.check();await pick(power,first);await pvTip.waitFor({state:'visible'});assert.match(await pvTip.innerText(),/日前基线/);await page.keyboard.press('Escape');
  receipt.checks.push('每张图可独立用Enter/Space打开，Escape关闭；日前基线开关及数值口径保留');
  await page.setViewportSize({width:375,height:812});await pick(price,second,true);await priceTip.waitFor({state:'visible'});await pvTip.waitFor({state:'hidden'});assert.equal(await visible(),1);const t=await priceTip.boundingBox(),b=await price.boundingBox();assert.ok(t.x>=b.x-2&&t.x+t.width<=b.x+b.width+2,JSON.stringify({t,b}));assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+2));await page.screenshot({path:out+'/price-only-375.png',fullPage:true});await page.keyboard.press('Escape');await priceTip.waitFor({state:'hidden'});
  receipt.checks.push('375窄屏点按只显示所点图的提示，提示卡保持在图内，无横向溢出');
  if(process.env.CECEP_PLAN_CLICK_SECOND_ID){await page.setViewportSize({width:1440,height:810});await pick(power,first);await pvTip.waitFor({state:'visible'});await page.goto(url(process.env.CECEP_PLAN_CLICK_SECOND_ID));await power.locator('canvas').waitFor();assert.equal(await visible(),0);await page.goto(url(planId));await power.locator('canvas').waitFor();assert.equal(await visible(),0);receipt.checks.push('切换方案及返回原方案均不恢复旧提示卡');}
  assert.deepEqual((await(await context.request.get('/api/v1/energy/plans/'+planId)).json()).points,before);assert.deepEqual(receipt.pageErrors,[]);assert.deepEqual(receipt.businessWrites,[]);receipt.status='passed_independent_click_tooltips';
 }catch(error){receipt.status='failed';receipt.error=String(error);throw error;}
 finally{fs.writeFileSync(out+'/receipt.json',JSON.stringify(receipt,null,2));await browser.close();}
 console.log(JSON.stringify(receipt));
})().catch(error=>{console.error(error);process.exitCode=1});
