const {chromium}=require(process.env.CECEP_PLAYWRIGHT_MODULE||'playwright');
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
if(process.platform!=='linux')throw Error('地图验收仅在服务器候选运行。');
const base=process.env.CECEP_UI_BASE_URL;
if(!base||new URL(base).hostname!=='127.0.0.1'||new URL(base).port==='8503'||process.env.CECEP_UI_ISOLATED!=='1')throw Error('仅验证明确隔离的服务。');
const out=path.resolve('runtime/map-interaction-check');fs.mkdirSync(out,{recursive:true});
(async()=>{
 const browser=await chromium.launch({headless:true,executablePath:process.env.CECEP_CHROMIUM_PATH,args:['--no-sandbox']});
 const receipt={commit:require('node:child_process').execFileSync('git',['rev-parse','HEAD'],{encoding:'utf8'}).trim(),production:false,checks:[],zoomEvidence:[],pageErrors:[],blockedBusinessWrites:[],fixtures:[],status:'running'};
 try{
  const c=await browser.newContext({baseURL:base,viewport:{width:1440,height:810},locale:'zh-CN',hasTouch:true}),p=await c.newPage();
  p.on('pageerror',e=>receipt.pageErrors.push(e.message));
  const password=require('node:crypto').randomBytes(24).toString('base64url');
  assert.ok((await c.request.post('/api/v1/auth/register',{data:{username:'map_ui_'+Date.now(),display_name:'地图固定信息核对',password,confirm_password:password}})).ok());
  await p.route('**/api/**',route=>{if(!['GET','HEAD','OPTIONS'].includes(route.request().method())){receipt.blockedBusinessWrites.push(new URL(route.request().url()).pathname);return route.fulfill({status:403,contentType:'application/json',body:JSON.stringify({detail:'隔离核验只读。'})});}return route.continue();});
  const directory=await(await c.request.get('/api/v1/energy/sites')).json(),site=directory.sites.find(s=>s.id===directory.default_site)||directory.sites[0];
  assert.ok(site,'需使用已有真实登记电厂');
  const map=p.locator('.energy-site-map'),fields=p.getByRole('region',{name:'所选电厂信息',exact:true}),marker=p.getByRole('button',{name:site.name+'：查看信息',exact:true});
  async function check(){
   const geometry=await p.evaluate(()=>({width:innerWidth,scroll:document.documentElement.scrollWidth}));
   assert.ok(geometry.scroll<=geometry.width+2,JSON.stringify(geometry));
   assert.equal(await p.locator('.energy-site-directory,.energy-site-profile,.energy-site-summary,.energy-site-top-profile,.energy-site-mobile-information,.leaflet-popup,.energy-map-key,.energy-site-map-panel > footer,.energy-account small,.energy-site-field-grid small').count(),0);
   assert.equal(await p.getByRole('dialog').count(),0);assert.equal(await p.getByRole('button',{name:'电厂档案',exact:true}).count(),0);
   assert.equal(await p.locator('.energy-site-field-grid > div').count(),6);
   assert.ok((await fields.boundingBox()).y<(await map.boundingBox()).y);
  }
  async function state(){return map.evaluate(e=>({zoom:Number(e.dataset.mapZoom),bounds:e.dataset.mapBounds.split(',').map(Number),ratio:devicePixelRatio,pageWidth:innerWidth}));}
  async function zoomTo(value){await p.waitForFunction(value=>Number(document.querySelector('.energy-site-map').dataset.mapZoom)===value,value);}
  await p.goto('/?page=sites');await marker.waitFor();await fields.waitFor();
  for(const value of [site.name,site.company,site.market,site.data_status,site.location.label])assert.ok((await fields.innerText()).includes(value));
  assert.equal(await marker.getAttribute('aria-pressed'),'true');
  await p.waitForFunction(()=>document.querySelectorAll('.leaflet-tile-loaded').length>=4,{},{timeout:25000});
  receipt.basemap={tiles:await p.locator('.leaflet-tile-loaded').evaluateAll(images=>images.map(image=>({url:image.src,width:image.naturalWidth}))),attribution:await p.locator('.leaflet-control-attribution').innerText()};
  assert.ok(receipt.basemap.tiles.every(tile=>/^https:\/\/[abc]\.tile\.openstreetmap\.fr\/hot\//.test(tile.url)&&tile.width===256));
  assert.doesNotMatch(receipt.basemap.attribution,/Leaflet|Esri/);
  for(const [width,height]of [[1440,810],[1280,720],[1720,720],[375,812]]){
   await p.setViewportSize({width,height});await p.waitForTimeout(150);await check();await p.screenshot({path:out+'/map-'+width+'.png',fullPage:true});
   if(width>=1280)assert.ok((await fields.boundingBox()).height<=165,'办公网格仍占用过高空间');
  }
  receipt.checks.push('真实中文地名底图加载，六字段办公网格桌面高度不超过165px，四尺寸无常驻说明、账号副标题或横溢');
  await p.setViewportSize({width:1440,height:810});await p.waitForTimeout(200);
  const fixed=await fields.boundingBox(),before=await state();await marker.click();await p.waitForTimeout(200);await check();
  assert.equal(Math.round((await fields.boundingBox()).height),Math.round(fixed.height));assert.equal((await state()).zoom,before.zoom);
  await marker.press('Space');await marker.press('Enter');await check();assert.equal((await state()).zoom,before.zoom);
  receipt.checks.push('点击、Enter、Space仅选中对象，固定信息区高度与地图缩放保持');
  const search=p.getByRole('searchbox',{name:'搜索电厂名称',exact:true}),results=p.getByRole('list',{name:'电厂搜索结果',exact:true});
  await search.fill(site.name.slice(0,2));assert.equal(await results.getByRole('button').count(),1);await results.getByRole('button').click();await zoomTo(12);assert.ok((await fields.innerText()).includes(site.name));
  await search.fill('没有这个电厂的名称');await p.getByText('没有匹配的电厂',{exact:true}).waitFor();assert.ok((await fields.innerText()).includes(site.name));assert.equal(await results.getByRole('button').count(),0);await search.fill('');
  receipt.checks.push('真实电厂名称搜索、结果定位与无匹配状态，输入不偷换已选对象');
  const zoomBefore=await state();await p.getByRole('button',{name:'缩小地图',exact:true}).click();await zoomTo(zoomBefore.zoom-1);const smaller=await state();
  assert.ok(smaller.bounds[2]-smaller.bounds[0]>(zoomBefore.bounds[2]-zoomBefore.bounds[0])*1.8);
  assert.equal(smaller.ratio,zoomBefore.ratio);assert.equal(smaller.pageWidth,zoomBefore.pageWidth);receipt.zoomEvidence.push({action:'缩小地图按钮',before:zoomBefore,after:smaller});
  await p.getByRole('button',{name:'放大地图',exact:true}).click();await zoomTo(zoomBefore.zoom);
  await map.hover();await p.mouse.wheel(0,500);await p.waitForFunction(before=>Number(document.querySelector('.energy-site-map').dataset.mapZoom)<before,zoomBefore.zoom);const wheelOut=await state();
  assert.ok(wheelOut.bounds[2]-wheelOut.bounds[0]>(zoomBefore.bounds[2]-zoomBefore.bounds[0])*1.8);assert.equal(wheelOut.ratio,zoomBefore.ratio);assert.equal(wheelOut.pageWidth,zoomBefore.pageWidth);
  await p.waitForTimeout(1500);await p.screenshot({path:out+'/chinese-map-zoomed-out.png'});
  await p.mouse.wheel(0,-500);await p.waitForFunction(before=>Number(document.querySelector('.energy-site-map').dataset.mapZoom)>before,wheelOut.zoom);receipt.zoomEvidence.push({action:'普通滚轮缩小',before:zoomBefore,after:wheelOut});
  await p.getByRole('button',{name:'定位电厂',exact:true}).click();await zoomTo(12);assert.ok(await p.locator('.leaflet-control-scale-line').isVisible());
  receipt.checks.push('地图按钮与普通滚轮改变真实经纬度范围，放大/定位/比例尺可用，网页比例与宽度不变');
  const second={...site,id:'software-second',name:'软件核验电厂',company:'软件核验所属单位',market:'软件核验市场',data_status:'软件核验待接入',location:{...site.location,longitude:site.location.longitude+.045}};
  await p.route('**/api/v1/energy/sites',route=>route.fulfill({status:200,contentType:'application/json',body:JSON.stringify({sites:[second,site],count:2,default_site:site.id})}));
  await p.goto('/?page=sites');await marker.waitFor();assert.ok((await fields.innerText()).includes(site.name));assert.ok(!(await fields.innerText()).includes(second.company));
  const prior=await state(),height=(await fields.boundingBox()).height;await p.getByRole('button',{name:second.name+'：查看信息',exact:true}).click();
  await fields.getByText(second.company,{exact:true}).waitFor();assert.ok((await fields.innerText()).includes(second.market));assert.ok(!(await fields.innerText()).includes(site.company));assert.equal((await state()).zoom,prior.zoom);assert.equal(Math.round((await fields.boundingBox()).height),Math.round(height));await check();
  await p.getByRole('button',{name:'全部电厂',exact:true}).click();assert.ok((await fields.innerText()).includes(second.company));await p.unroute('**/api/v1/energy/sites');
  receipt.fixtures.push('明确软件夹具：两电厂默认项不依赖列表顺序，另一图标点击只更新同一字段区，未写正式资料');
  const many=[site,...Array.from({length:12},(_,i)=>({...site,id:'fixture-'+i,name:'核验电厂'+String(i+1).padStart(2,'0'),location:{...site.location,longitude:site.location.longitude+(i+1)*.005}}))];
  await p.route('**/api/v1/energy/sites',route=>route.fulfill({status:200,contentType:'application/json',body:JSON.stringify({sites:many,count:many.length,default_site:site.id})}));
  await p.goto('/?page=sites');await marker.waitFor();assert.equal(await results.getByRole('button').count(),5);await p.getByRole('region',{name:'电厂名称搜索',exact:true}).getByRole('button',{name:'下一页',exact:true}).click();assert.equal(await results.getByRole('button').count(),5);
  await search.fill('核验电厂12');assert.equal(await results.getByRole('button').count(),1);await results.getByRole('button').click();await fields.getByText('核验电厂12',{exact:true}).waitFor();await zoomTo(12);
  const target=many[many.length-1];await p.waitForFunction(location=>{const b=document.querySelector('.energy-site-map').dataset.mapBounds.split(',').map(Number);return b[0]<location.longitude&&b[2]>location.longitude&&b[1]<location.latitude&&b[3]>location.latitude;},target.location);
  await check();await p.screenshot({path:out+'/search-location.png',fullPage:true});await p.unroute('**/api/v1/energy/sites');
  receipt.fixtures.push('明确软件夹具：13项搜索结果每页最多5项、独立翻页、过滤回首页并实际定位所选对象');
  await p.setViewportSize({width:375,height:812});await p.goto('/?page=sites');await marker.waitFor();await marker.tap();await check();const mobileBefore=await state();await p.getByRole('button',{name:'缩小地图',exact:true}).tap();await zoomTo(mobileBefore.zoom-1);await check();await p.screenshot({path:out+'/touch-selected-375.png',fullPage:true});
  receipt.checks.push('手机点按更新固定信息，地图缩小按钮独立工作');
  await p.route('**/api/v1/energy/sites',route=>route.fulfill({status:200,contentType:'application/json',body:JSON.stringify({sites:[],count:0,default_site:null})}));await p.reload();await p.getByText('暂无登记电厂',{exact:true}).waitFor();assert.equal(await fields.count(),0);await p.unroute('**/api/v1/energy/sites');
  await p.route('**/api/v1/energy/sites',route=>route.fulfill({status:503,contentType:'application/json',body:JSON.stringify({detail:'电厂信息暂不可用，请稍后再试。'})}));await p.reload();await p.getByRole('alert').filter({hasText:'电厂信息暂不可用'}).waitFor();assert.equal(await fields.count(),0);
  receipt.fixtures.push('明确软件夹具：空态与失败不编造默认对象或汇总');
  assert.deepEqual(receipt.pageErrors,[]);assert.deepEqual(receipt.blockedBusinessWrites,[]);receipt.status='passed_isolated_only';
 }catch(error){receipt.status='failed';receipt.error=String(error);throw error;}
 finally{fs.writeFileSync(out+'/receipt.json',JSON.stringify(receipt,null,2));await browser.close();}
 console.log(JSON.stringify(receipt));
})().catch(error=>{console.error(error);process.exitCode=1;});
