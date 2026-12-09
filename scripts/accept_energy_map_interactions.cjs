const {chromium}=require(process.env.CECEP_PLAYWRIGHT_MODULE||'playwright');
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
if(process.platform!=='linux')throw Error('地图验收仅在服务器候选运行。');
const base=process.env.CECEP_UI_BASE_URL;
const allowTileNetworkLimits=process.env.CECEP_MAP_ALLOW_TILE_NETWORK_LIMITS==='1';
if(!base||new URL(base).hostname!=='127.0.0.1'||new URL(base).port==='8503'||process.env.CECEP_UI_ISOLATED!=='1')throw Error('仅验证明确隔离的服务。');
const out=path.resolve('runtime/map-interaction-check');fs.mkdirSync(out,{recursive:true});
(async()=>{
 const browser=await chromium.launch({headless:true,executablePath:process.env.CECEP_CHROMIUM_PATH,args:['--no-sandbox']});
 const receipt={commit:require('node:child_process').execFileSync('git',['rev-parse','HEAD'],{encoding:'utf8'}).trim(),production:false,checks:[],zoomEvidence:[],pageErrors:[],blockedBusinessWrites:[],fixtures:[],tileWarnings:[],status:'running'};
 try{
  const c=await browser.newContext({baseURL:base,viewport:{width:1440,height:810},locale:'zh-CN',hasTouch:true}),p=await c.newPage();
  p.on('pageerror',e=>receipt.pageErrors.push(e.message));
  const password=require('node:crypto').randomBytes(24).toString('base64url');
  assert.ok((await c.request.post('/api/v1/auth/register',{data:{username:'map_ui_'+Date.now(),display_name:'地图精简核对',password,confirm_password:password}})).ok());
  await p.route('**/api/**',route=>{if(!['GET','HEAD','OPTIONS'].includes(route.request().method())){receipt.blockedBusinessWrites.push(new URL(route.request().url()).pathname);return route.fulfill({status:403,contentType:'application/json',body:JSON.stringify({detail:'隔离核验只读。'})});}return route.continue();});
  const directory=await(await c.request.get('/api/v1/energy/sites')).json(),site=directory.sites.find(s=>s.id===directory.default_site)||directory.sites[0];
  assert.ok(site);
  const map=p.locator('.energy-site-map'),fields=p.getByRole('region',{name:'所选电厂信息',exact:true}),marker=p.getByRole('button',{name:site.name+'：查看信息',exact:true}),card=p.getByRole('article',{name:'地图电厂卡片',exact:true});
  const search=p.getByRole('searchbox',{name:'搜索电厂名称',exact:true}),results=p.getByRole('list',{name:'电厂搜索结果',exact:true});
  async function check(open=false){
   if(!open)await p.locator('.leaflet-popup').waitFor({state:'detached'});
   assert.ok(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+2));
   assert.equal(await p.locator('.energy-site-directory,.energy-site-profile,.energy-site-summary,.energy-site-top-profile,.energy-site-mobile-information,.energy-map-key,.energy-site-map-panel > footer,.energy-account small,.energy-site-field-grid small,.energy-site-aggregate').count(),0);
   assert.equal(await p.getByRole('dialog').count(),0);assert.equal(await p.getByRole('button',{name:'电厂档案',exact:true}).count(),0);
   assert.equal(await p.locator('.energy-site-field-grid > div').count(),2);
   assert.equal(await p.locator('.energy-site-key-metrics > div,.energy-replay-summary dl > div').count(),5);
   const canvas=await map.boundingBox(),main=await p.locator('.energy-main').boundingBox(),top=await p.locator('.energy-topbar').boundingBox(),float=await fields.boundingBox();
   const viewport=p.viewportSize();
   assert.ok(Math.abs(canvas.x-main.x)<=2&&Math.abs(canvas.x+canvas.width-viewport.width)<=2&&Math.abs(canvas.y-top.y-top.height)<=2&&Math.abs(canvas.y+canvas.height-viewport.height)<=2,JSON.stringify({canvas,main,top,viewport}));
   assert.ok(float.x>=canvas.x&&float.x+float.width<=canvas.x+canvas.width&&float.y>=canvas.y&&float.y+float.height<=canvas.y+canvas.height-28,JSON.stringify({float,canvas}));
   assert.ok(await p.evaluate(()=>document.documentElement.scrollHeight<=innerHeight+2),'地图不得使整页溢出');
   assert.equal(await card.count(),open?1:0);assert.equal(await p.locator('.leaflet-popup').count(),open?1:0);
   if(open){
    const r=await card.boundingBox(),m=await map.boundingBox();
    assert.ok(r.width<=280&&r.height<=230,JSON.stringify(r));
    assert.ok(r.x>=m.x-2&&r.x+r.width<=m.x+m.width+2&&r.y>=m.y-2&&r.y+r.height<=m.y+m.height+2,JSON.stringify({r,m}));
    const panel=await fields.boundingBox();assert.ok(r.x+r.width<=panel.x||r.x>=panel.x+panel.width||r.y+r.height<=panel.y||r.y>=panel.y+panel.height,'信息浮层不得遮挡地图卡片');
    const controls=await p.locator('.energy-map-zoom-controls').boundingBox();assert.ok(r.x+r.width<=controls.x||r.x>=controls.x+controls.width||r.y+r.height<=controls.y||r.y>=controls.y+controls.height,'缩放控件不得遮挡卡片');
   }
  }
  async function state(){return map.evaluate(e=>({zoom:Number(e.dataset.mapZoom),bounds:e.dataset.mapBounds.split(',').map(Number),ratio:devicePixelRatio,pageWidth:innerWidth}));}
  async function zoomTo(value){await p.waitForFunction(value=>Number(document.querySelector('.energy-site-map').dataset.mapZoom)===value,value);}
  async function provinceVisible(){await p.waitForFunction(()=>{const b=document.querySelector('.energy-site-map').dataset.mapBounds.split(',').map(Number);return b[0]<=117.9&&b[1]<=26.9&&b[2]>=123.4&&b[3]>=31.6;});}
  async function tilesReady(timeout=60000){await p.waitForFunction(()=>{const map=document.querySelector('.energy-site-map'),box=map.getBoundingClientRect(),tiles=[...map.querySelectorAll('img.leaflet-tile')].filter(tile=>{const r=tile.getBoundingClientRect();return r.right>box.left&&r.left<box.right&&r.bottom>box.top&&r.top<box.bottom;});return tiles.length>0&&tiles.every(tile=>tile.complete&&tile.naturalWidth>0&&tile.classList.contains('leaflet-tile-loaded'));},{},{timeout});await p.waitForTimeout(250);}
  let interruptedTile='';await p.route('https://*.tile.openstreetmap.fr/hot/**',route=>{if(!interruptedTile){interruptedTile=route.request().url();return route.abort('internetdisconnected');}return route.continue();});
  async function captureCard(file){try{await tilesReady(15000);}catch{receipt.tileWarnings.push({viewport:p.viewportSize(),scope:'卡片交互截图；五个初始视图另行要求全部真实瓦片完成',tiles:await map.evaluate(e=>({loaded:e.querySelectorAll('img.leaflet-tile-loaded').length,failed:[...e.querySelectorAll('img.leaflet-tile')].filter(t=>t.complete&&!t.naturalWidth).length}))});}await p.screenshot({path:out+'/'+file,fullPage:true});}
  await p.goto('/?page=sites');await marker.waitFor();
  await provinceVisible();assert.ok((await state()).zoom<12);assert.equal(await marker.getAttribute('aria-pressed'),'true');
  for(const value of [site.name,site.company,site.location.label,site.region])assert.ok((await fields.innerText()).includes(value));
  const statusText=site.data_status==='场站运行数据待接入'?'待接入':site.data_status;assert.equal(await fields.getByRole('region',{name:'当前业务摘要',exact:true}).count(),1);assert.doesNotMatch(await fields.innerText(),/交易市场|总装机|覆盖.*地区/);assert.equal(await search.count(),1);const text=await fields.innerText();assert.equal(text.split(site.name).length-1,1);assert.match((await fields.locator('.energy-site-project-capacity').innerText()).replace(/\s+/g,' '),new RegExp(site.capacity_mw+' MW'));assert.equal(await results.count(),0);
  const weather=(await (await c.request.get('/api/v1/energy/sites/'+site.id+'/weather')).json());
  if(['ready','stale'].includes(weather.status)){
   const weatherFields=fields.getByRole('definition').filter({hasText:weather.condition||'__no_condition__'});if(weather.condition)await weatherFields.waitFor();
   const weatherRegion=fields.getByLabel('电厂所在地天气',{exact:true});
   for(const [label,value] of [['气温',weather.temperature_c],['风速',weather.wind_speed_ms]])if(value!==null){const metric=weatherRegion.locator('div').filter({has:p.getByText(label,{exact:true})});await p.waitForFunction(({label,value})=>[...document.querySelectorAll('.energy-site-key-metrics > div,.energy-replay-summary dl > div')].some(e=>e.querySelector('dt')?.textContent===label&&e.querySelector('dd')?.textContent?.includes(new Intl.NumberFormat('zh-CN',{minimumFractionDigits:2,maximumFractionDigits:2}).format(value))),{label,value});assert.ok((await metric.innerText()).includes(new Intl.NumberFormat('zh-CN',{minimumFractionDigits:2,maximumFractionDigits:2}).format(value)));}
   receipt.localWeather={status:weather.status,valid_at:weather.valid_at,temperature_c:weather.temperature_c,wind_speed_ms:weather.wind_speed_ms,condition:weather.condition,provider:weather.provider,kind:'registered-coordinate public forecast; not replay model input'};
  }else receipt.localWeather={status:weather.status,boundary:'upstream unavailable; values not fabricated'};
  const catalog=await (await c.request.get('/api/v1/energy/catalog')).json(),currentSession=await(await c.request.get('/api/v1/energy/simulations/current?'+new URLSearchParams({source_id:catalog.default_source}))).json();
  if(currentSession.session_id){const ctx=await(await c.request.get('/api/v1/energy/simulations/'+currentSession.session_id+'/context')).json();if(ctx.simulation?.wall_clock?.is_current_cycle){const ended=ctx.points.filter(point=>Date.parse(point.end)<=Date.parse(ctx.cutoff)).sort((a,b)=>Date.parse(a.start)-Date.parse(b.start));const latest=ended.at(-1),power=latest?.pv_comparison??null,energy=ended.every(point=>point.pv_comparison!==null)?ended.reduce((sum,point)=>sum+point.pv_comparison*(Date.parse(point.end)-Date.parse(point.start))/3600000,0):null;for(const[label,value]of [['出力参考',power],['累计估算电量',energy]])if(value!==null)await p.waitForFunction(({label,value})=>[...document.querySelectorAll('.energy-site-key-metrics > div,.energy-replay-summary dl > div')].some(e=>e.querySelector('dt')?.textContent===label&&e.querySelector('dd')?.textContent?.includes(new Intl.NumberFormat('zh-CN',{minimumFractionDigits:2,maximumFractionDigits:2}).format(value))),{label,value});receipt.liveReplay={session_id:currentSession.session_id,cutoff:ctx.cutoff,power_mw:power,estimated_energy_mwh:energy,source_id:ctx.source_id,read_only:true};}}
  assert.equal(await fields.getByRole('button',{name:'定位电厂',exact:true}).count(),1);
  await p.waitForFunction(()=>document.querySelectorAll('.leaflet-tile-loaded').length>=4,{},{timeout:25000});
  for(const [width,height]of [[1440,810],[1280,720],[1720,720],[2560,1080],[375,812]]){
   await p.setViewportSize({width,height});await p.waitForTimeout(150);await provinceVisible();await check();try{await tilesReady(allowTileNetworkLimits?20000:60000);}catch(error){if(!allowTileNetworkLimits)throw error;const tiles=await map.evaluate(e=>({loaded:e.querySelectorAll('img.leaflet-tile-loaded').length,failed:[...e.querySelectorAll('img.leaflet-tile')].filter(t=>t.complete&&!t.naturalWidth).length}));assert.ok(tiles.loaded>0,'底图完全不可达，不能仅以容器存在作为可用证据');receipt.tileWarnings.push({viewport:{width,height},scope:'外部底图未完整加载；此尺寸仅通过布局与省域范围核验',tiles});}await p.screenshot({path:out+'/map-'+width+'.png',fullPage:true});
   if(width>=1280)assert.ok((await fields.boundingBox()).width<=338);
   for(const label of ['出力参考','累计估算电量','天气','气温','风速'])assert.equal(await fields.locator('.energy-site-key-metrics dt,.energy-replay-summary dt').getByText(label,{exact:true}).count(),1);
   assert.equal(await fields.getByText('未接入',{exact:true}).count(),0);
  }
  assert.ok(interruptedTile);receipt.fixtures.push('明确网络夹具：首块真实瓦片请求中断一次；持续失败及重试上限另行断网核验，底图完整性受限情况单独记录');
  receipt.checks.push('默认浙江全景覆盖完整概览边界，仍选中默认电厂；五尺寸地图贴边铺满主工作区，浙江全景自适应，右上常驻半透明浮层，无页面溢出；本轮揭示出力与累计估算电量接通工作台，天气按所选电厂地点读取，缺数与失败明确反馈');
  await p.setViewportSize({width:1440,height:810});await p.waitForTimeout(200);
  const expanded=await map.boundingBox();await p.getByRole('button',{name:'收起导航',exact:true}).click();await p.waitForTimeout(250);await provinceVisible();await check();assert.ok((await map.boundingBox()).width>expanded.width+80);await p.getByRole('button',{name:'展开导航',exact:true}).click();await p.waitForTimeout(250);await provinceVisible();await check();
  const fixedHeight=(await fields.boundingBox()).height,before=await state();
  await marker.click();await card.waitFor();await p.waitForTimeout(300);await check(true);
  assert.equal(Math.round((await fields.boundingBox()).height),Math.round(fixedHeight));assert.equal((await state()).zoom,before.zoom);
  await card.getByRole('tab',{name:'数据',exact:true}).click();await card.getByText('可查看',{exact:true}).first().waitFor();await p.waitForTimeout(250);await captureCard('marker-card-1440.png');
  await card.getByRole('button',{name:'关闭地图卡片',exact:true}).click();await card.waitFor({state:'hidden'});assert.ok(await marker.evaluate(e=>e===document.activeElement));
  await marker.press('Enter');await card.waitFor();await card.getByRole('tab',{name:'概况',exact:true}).focus();await p.keyboard.press('ArrowRight');assert.equal(await card.getByRole('tab',{name:'数据',exact:true}).getAttribute('aria-selected'),'true');assert.ok(await card.getByRole('tab',{name:'数据',exact:true}).evaluate(e=>e===document.activeElement));await p.keyboard.press('Escape');await card.waitFor({state:'hidden'});assert.ok(await marker.evaluate(e=>e===document.activeElement));
  await marker.press('Space');await card.waitFor();await map.click({position:{x:80,y:80}});await card.waitFor({state:'hidden'});await check();
  receipt.checks.push('图标点击/Enter/Space恢复贴近标记的精简卡片，两标签真实字段、关闭/Escape/点击空白及焦点返回；不挤动顶部或重置缩放');
  await search.fill(site.name.slice(0,2));assert.equal(await results.getByRole('button').count(),1);await results.getByRole('button').click();await zoomTo(12);assert.equal(await search.inputValue(),'');assert.equal(await results.count(),0);await search.fill('没有这个电厂的名称');await p.getByText('没有匹配的电厂',{exact:true}).waitFor();assert.ok((await fields.innerText()).includes(site.name));await search.fill('');assert.equal(await results.count(),0);
  receipt.checks.push('单电厂搜索始终可见，真实名称匹配、选中定位、选后收起及无匹配状态通过；无默认重复列表或汇总');
  await p.getByRole('button',{name:'收起导航',exact:true}).click();await p.waitForTimeout(250);assert.equal((await state()).zoom,12);await check();await p.getByRole('button',{name:'展开导航',exact:true}).click();await p.waitForTimeout(250);assert.equal((await state()).zoom,12);await check();
  const paneZoom=await state();await search.hover();await p.mouse.wheel(0,250);await p.waitForTimeout(250);assert.equal((await state()).zoom,paneZoom.zoom);
  receipt.checks.push('导航收放真实改变地图宽度，初始省域保持完整，用户定位后不重置缩放；浮层滚轮不影响地图');
  const zoomBefore=await state();await p.getByRole('button',{name:'缩小地图',exact:true}).click();await zoomTo(zoomBefore.zoom-1);const smaller=await state();assert.ok(smaller.bounds[2]-smaller.bounds[0]>(zoomBefore.bounds[2]-zoomBefore.bounds[0])*1.8);assert.equal(smaller.ratio,zoomBefore.ratio);assert.equal(smaller.pageWidth,zoomBefore.pageWidth);receipt.zoomEvidence.push({action:'缩小地图',before:zoomBefore,after:smaller});
  await p.getByRole('button',{name:'放大地图',exact:true}).click();await zoomTo(zoomBefore.zoom);await map.hover({position:{x:100,y:300}});await p.mouse.wheel(0,500);await p.waitForFunction(before=>Number(document.querySelector('.energy-site-map').dataset.mapZoom)<before,zoomBefore.zoom);const wheel=await state();assert.equal(wheel.ratio,zoomBefore.ratio);receipt.zoomEvidence.push({action:'滚轮缩小',before:zoomBefore,after:wheel});await p.getByRole('button',{name:'定位电厂',exact:true}).click();await zoomTo(12);
  receipt.checks.push('中文底图与独立地图按钮/滚轮缩放保留，网页比例不变');
  const many=[site,...Array.from({length:12},(_,i)=>({...site,id:'fixture-'+i,name:'核验电厂'+String(i+1).padStart(2,'0'),company:'软件核验单位'+i,location:{...site.location,longitude:site.location.longitude+(i+1)*.005}}))];
  await p.route('**/api/v1/energy/sites',route=>route.fulfill({status:200,contentType:'application/json',body:JSON.stringify({sites:many,count:many.length,default_site:site.id})}));
  await p.goto('/?page=sites');await marker.waitFor();assert.equal(await results.count(),0);await search.fill('没有这个电厂的名称');await p.getByText('没有匹配的电厂',{exact:true}).waitFor();assert.ok((await fields.innerText()).includes(site.name));await search.fill('核验电厂');assert.equal(await results.getByRole('button').count(),5);await p.getByRole('region',{name:'电厂名称搜索',exact:true}).getByRole('button',{name:'下一页',exact:true}).click();assert.equal(await results.getByRole('button').count(),5);await search.fill('核验电厂12');await results.getByRole('button').click();await fields.getByText('核验电厂12',{exact:true}).waitFor();assert.equal(await results.count(),0);
  const target=many[many.length-1];await p.getByRole('button',{name:target.name+'：查看信息',exact:true}).click();await card.waitFor();assert.ok((await card.innerText()).includes(target.name));assert.ok(!(await card.innerText()).includes(site.name));await card.getByRole('button',{name:'关闭地图卡片',exact:true}).click();await p.unroute('**/api/v1/energy/sites');
  receipt.fixtures.push('明确软件夹具：13项不默认复制列表，关键词候选每页最多5项、独立翻页、选后收起定位，新对象卡片无旧对象残留');
  await p.setViewportSize({width:375,height:812});await p.goto('/?page=sites');await marker.waitFor();await marker.tap();await card.waitFor();await p.waitForTimeout(300);await check(true);await captureCard('marker-card-375.png');await card.getByRole('tab',{name:'数据',exact:true}).tap();await card.getByText('可查看',{exact:true}).first().waitFor();await card.getByRole('button',{name:'关闭地图卡片',exact:true}).tap();await card.waitFor({state:'hidden'});await check();receipt.checks.push('375手机点按卡片、标签及关闭可用，未恢复页内大窗体');
  const failures=new Map(),failTiles=route=>{const url=route.request().url();failures.set(url,(failures.get(url)||0)+1);return route.abort('internetdisconnected');};await p.route('https://*.tile.openstreetmap.fr/hot/**',failTiles);await p.reload();await marker.waitFor();await p.getByRole('alert').filter({hasText:'部分地图暂不可用'}).waitFor();await p.waitForTimeout(2500);assert.ok([...failures.values()].some(count=>count===3));assert.ok([...failures.values()].every(count=>count<=3));assert.ok(await fields.isVisible());await p.unroute('https://*.tile.openstreetmap.fr/hot/**',failTiles);receipt.fixtures.push('明确网络夹具：持续断网最多原请求加两次重试，失败提示保留，信息浮层仍可读，不无限请求');
  await p.route('**/api/v1/energy/sites',route=>route.fulfill({status:200,contentType:'application/json',body:JSON.stringify({sites:[],count:0,default_site:null})}));await p.reload();await p.getByText('暂无登记电厂',{exact:true}).waitFor();assert.equal(await fields.count(),0);await p.unroute('**/api/v1/energy/sites');
  await p.route('**/api/v1/energy/sites',route=>route.fulfill({status:503,contentType:'application/json',body:JSON.stringify({detail:'电厂信息暂不可用，请稍后再试。'})}));await p.reload();await p.getByRole('alert').filter({hasText:'电厂信息暂不可用'}).waitFor();assert.equal(await fields.count(),0);receipt.fixtures.push('明确软件夹具：空态与失败不编造已选对象');
  assert.deepEqual(receipt.pageErrors,[]);assert.deepEqual(receipt.blockedBusinessWrites,[]);receipt.status=receipt.tileWarnings.length?'passed_interactions_with_tile_network_limits':'passed_isolated_only';
 }catch(error){receipt.status='failed';receipt.error=String(error);throw error;}
 finally{fs.writeFileSync(out+'/receipt.json',JSON.stringify(receipt,null,2));await browser.close();}
 console.log(JSON.stringify(receipt));
})().catch(error=>{console.error(error);process.exitCode=1;});
