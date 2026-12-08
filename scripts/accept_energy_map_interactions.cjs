const {chromium}=require(process.env.CECEP_PLAYWRIGHT_MODULE||'playwright');
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
if(process.platform!=='linux')throw Error('地图验收仅在服务器候选运行。');
const base=process.env.CECEP_UI_BASE_URL;
if(!base||new URL(base).hostname!=='127.0.0.1'||new URL(base).port==='8503'||process.env.CECEP_UI_ISOLATED!=='1')throw Error('仅验证明确隔离的服务。');
const out=path.resolve('runtime/map-interaction-check');fs.mkdirSync(out,{recursive:true});
(async()=>{
 const browser=await chromium.launch({headless:true,executablePath:process.env.CECEP_CHROMIUM_PATH,args:['--no-sandbox']});
 const receipt={commit:require('node:child_process').execFileSync('git',['rev-parse','HEAD'],{encoding:'utf8'}).trim(),production:false,checks:[],pageErrors:[],blockedBusinessWrites:[],fixtures:[],status:'running'};
 try{
  const c=await browser.newContext({baseURL:base,viewport:{width:1440,height:810},locale:'zh-CN'}),p=await c.newPage();
  p.on('pageerror',e=>receipt.pageErrors.push(e.message));
  const password=require('node:crypto').randomBytes(24).toString('base64url');
  assert.ok((await c.request.post('/api/v1/auth/register',{data:{username:'map_ui_'+Date.now(),display_name:'地图布局核对',password,confirm_password:password}})).ok());
  await p.route('**/api/**',route=>{if(!['GET','HEAD','OPTIONS'].includes(route.request().method())){receipt.blockedBusinessWrites.push(new URL(route.request().url()).pathname);return route.fulfill({status:403,contentType:'application/json',body:JSON.stringify({detail:'隔离核验只读。'})});}return route.continue();});
  const directory=await(await c.request.get('/api/v1/energy/sites')).json(),site=directory.sites[0];
  assert.ok(site,'需使用已有真实登记电厂');
  const marker=p.locator('.leaflet-marker-icon').first(),info=p.getByRole('article',{name:'电厂信息'}),profile=p.getByRole('region',{name:'电厂完整档案',exact:true});
  async function geometry(){
   const bounds=await p.evaluate(()=>({width:innerWidth,scroll:document.documentElement.scrollWidth}));
   assert.ok(bounds.scroll<=bounds.width+2,JSON.stringify(bounds));
   assert.equal(await p.locator('.energy-site-directory,.energy-site-profile,.energy-site-summary').count(),0);
   const map=await p.locator('.energy-site-map-panel').boundingBox(),bar=await p.locator('.energy-site-commandbar').boundingBox();
   assert.ok(Math.abs(map.width-bar.width)<2);return bounds;
  }
  await p.goto('/?page=sites');await marker.waitFor();
  try{await p.waitForFunction(()=>document.querySelectorAll('.leaflet-tile-loaded').length>0,{},{timeout:15000});}catch{receipt.checks.push('实际底图尚未加载，保留加载或失败提示；交互与档案独立核验');}
  assert.equal(await p.getByLabel('电厂资产汇总').innerText(),directory.sites.length+' 座电厂\n总装机 '+directory.sites.reduce((n,s)=>n+s.capacity_mw,0).toLocaleString('zh-CN')+' MW\n覆盖 '+new Set(directory.sites.map(s=>s.region)).size+' 个地区');
  for(const [width,height]of [[1440,810],[1280,720],[1720,720],[375,812]]){
   await p.setViewportSize({width,height});await p.waitForTimeout(200);await geometry();await p.screenshot({path:out+'/map-'+width+'.png',fullPage:true});
  }
  receipt.checks.push('真实汇总为紧凑文字，目录/右侧档案/三块统计卡无渲染，地图四尺寸全宽无横溢');
  await p.setViewportSize({width:1440,height:810});await p.waitForTimeout(200);
  await marker.hover();await info.waitFor();assert.equal(await info.getByRole('tab',{name:'概况',exact:true}).getAttribute('aria-selected'),'true');assert.ok((await info.innerText()).includes(String(site.capacity_mw)));
  const pin=await marker.boundingBox(),card=await info.boundingBox();assert.ok(card.y>=0&&card.x>=0&&card.x+card.width<=1440&&card.y+card.height<=pin.y+6,JSON.stringify({pin,card}));
  await p.mouse.move(240,110);await info.waitFor({state:'hidden'});
  await marker.hover();await info.waitFor();await info.hover();await p.waitForTimeout(350);assert.ok(await info.isVisible());
  await info.getByRole('tab',{name:'接入',exact:true}).click();await info.getByText(site.data_status,{exact:true}).waitFor();await p.waitForTimeout(500);assert.equal(await info.getByRole('tab',{name:'接入',exact:true}).getAttribute('aria-selected'),'true');await p.screenshot({path:out+'/hover-access-1440.png',fullPage:true});
  await info.getByLabel('关闭电厂信息',{exact:true}).click();await info.waitFor({state:'hidden'});assert.ok(await marker.evaluate(e=>e===document.activeElement));
  receipt.checks.push('悬浮出现、移出消失、移入可操作、两标签真实字段与关闭焦点返回');
  await marker.press('Enter');await info.waitFor();const chosenTab=info.locator('[role=tab][aria-selected=true]');await chosenTab.focus();await p.keyboard.press('Home');await p.keyboard.press('End');assert.equal(await info.getByRole('tab',{name:'接入',exact:true}).getAttribute('aria-selected'),'true');
  await p.keyboard.press('Escape');await info.waitFor({state:'hidden'});assert.ok(await marker.evaluate(e=>e===document.activeElement));
  const scroll=await p.evaluate(()=>scrollY);await marker.press('Space');await info.waitFor();assert.equal(await p.evaluate(()=>scrollY),scroll);
  await info.getByRole('button',{name:'查看完整档案',exact:true}).click();await profile.waitFor();await info.waitFor({state:'hidden'});
  for(const value of [site.name,site.company,site.market,site.data_status,site.location.label])assert.ok((await profile.innerText()).includes(value));
  assert.ok((await profile.boundingBox()).y<(await p.locator('.energy-site-map-panel').boundingBox()).y);assert.equal(await p.getByRole('dialog').count(),0);
  assert.ok(await profile.locator('h3').evaluate(e=>e===document.activeElement));await p.screenshot({path:out+'/top-profile-1440.png',fullPage:true});
  await p.keyboard.press('Escape');await profile.waitFor({state:'hidden'});assert.ok(await p.getByRole('button',{name:'电厂档案',exact:true}).evaluate(e=>e===document.activeElement));
  await p.getByRole('button',{name:'电厂档案',exact:true}).click();await profile.waitFor();await p.getByLabel('收起电厂档案',{exact:true}).click();await profile.waitFor({state:'hidden'});
  receipt.checks.push('Enter/Space打开、标签方向键切换、Escape关闭；完整档案顶部展开、真实字段和两入口焦点返回');
  await p.setViewportSize({width:375,height:812});await marker.click();await info.waitFor();assert.equal(await p.locator('.energy-site-mobile-information').count(),1);await info.getByRole('tab',{name:'概况',exact:true}).click();await geometry();await p.screenshot({path:out+'/touch-information-375.png',fullPage:true});
  await info.getByRole('button',{name:'查看完整档案',exact:true}).click();await profile.waitFor();await geometry();await p.screenshot({path:out+'/top-profile-375.png',fullPage:true});await p.getByLabel('收起电厂档案',{exact:true}).click();
  await p.getByRole('button',{name:'定位电厂',exact:true}).click();await p.getByRole('button',{name:'进入业务',exact:true}).click();await p.locator('.energy-topbar h1').filter({hasText:'业务总览'}).waitFor();receipt.checks.push('手机点按信息、两标签、顶部档案、定位及进入业务可用');
  const many=Array.from({length:12},(_,i)=>({...site,id:'software-'+i,name:'软件核验电厂'+(i+1),capacity_mw:10+i,region:'软件核验地区'+i%3,location:{...site.location,latitude:site.location.latitude+i*.002}}));
  await p.route('**/api/v1/energy/sites',route=>route.fulfill({status:200,contentType:'application/json',body:JSON.stringify({sites:many,count:many.length,default_site:many[0].id})}));
  await p.setViewportSize({width:1440,height:810});await p.goto('/?page=sites');await p.getByRole('button',{name:'选择电厂',exact:true}).click();const picker=p.getByRole('dialog');await picker.waitFor();assert.ok(await picker.getByRole('searchbox').count());await p.keyboard.press('Escape');await picker.waitFor({state:'hidden'});await p.unroute('**/api/v1/energy/sites');
  receipt.fixtures.push('明确软件夹具：12电厂长列表使用搜索选择弹窗，未写正式档案');
  await p.route('**/api/v1/energy/sites',route=>route.fulfill({status:200,contentType:'application/json',body:JSON.stringify({sites:[],count:0,default_site:null})}));await p.reload();await p.getByText('暂无登记电厂',{exact:true}).waitFor();assert.equal(await p.getByLabel('电厂资产汇总').count(),0);await p.unroute('**/api/v1/energy/sites');
  await p.route('**/api/v1/energy/sites',route=>route.fulfill({status:503,contentType:'application/json',body:JSON.stringify({detail:'电厂档案暂不可用，请稍后再试。'})}));await p.reload();await p.getByRole('alert').filter({hasText:'电厂档案暂不可用'}).waitFor();assert.equal(await p.getByLabel('电厂资产汇总').count(),0);
  receipt.fixtures.push('明确软件夹具：空态与失败不显示虚假的零汇总');
  assert.deepEqual(receipt.pageErrors,[]);assert.deepEqual(receipt.blockedBusinessWrites,[]);receipt.status='passed_isolated_only';
 }catch(error){receipt.status='failed';receipt.error=String(error);throw error;}
 finally{fs.writeFileSync(out+'/receipt.json',JSON.stringify(receipt,null,2));await browser.close();}
 console.log(JSON.stringify(receipt));
})().catch(error=>{console.error(error);process.exitCode=1;});
