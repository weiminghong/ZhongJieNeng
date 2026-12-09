// Data integration acceptance; map tile availability is recorded separately.
const {chromium}=require(process.env.CECEP_PLAYWRIGHT_MODULE||'playwright');
const assert=require('node:assert/strict'),fs=require('node:fs');
if(process.platform!=='linux'||process.env.CECEP_UI_ISOLATED!=='1'||new URL(process.env.CECEP_UI_BASE_URL).hostname!=='127.0.0.1'||new URL(process.env.CECEP_UI_BASE_URL).port==='8503')throw Error('仅在服务器隔离服务核验。');
const out='runtime/site-data-check';fs.mkdirSync(out,{recursive:true});
(async()=>{
 const browser=await chromium.launch({headless:true,executablePath:process.env.CECEP_CHROMIUM_PATH,args:['--no-sandbox']});
 const receipt={commit:require('child_process').execFileSync('git',['rev-parse','HEAD'],{encoding:'utf8'}).trim(),checks:[],pageErrors:[],status:'running',mapTileScope:'geometry and marker card only; provider availability retains separate real-tile receipts'};
 try{
  const context=await browser.newContext({baseURL:process.env.CECEP_UI_BASE_URL,viewport:{width:1440,height:810},locale:'zh-CN',hasTouch:true}),page=await context.newPage(),password=require('crypto').randomBytes(24).toString('base64url');
  assert.ok((await context.request.post('/api/v1/auth/register',{data:{username:'site_data_'+Date.now(),display_name:'地图实时数据核验',password,confirm_password:password}})).ok());
  page.on('pageerror',error=>receipt.pageErrors.push(error.message));
  await page.route('**/api/**',route=>['GET','HEAD','OPTIONS'].includes(route.request().method())?route.continue():route.fulfill({status:403,contentType:'application/json',body:'{"detail":"隔离核验只读"}'}));
  assert.equal((await context.request.get('/')).headers()['cache-control'],'no-store');assert.equal((await context.request.get('/index.html')).headers()['cache-control'],'no-store');
  const directory=await(await context.request.get('/api/v1/energy/sites')).json(),site=directory.sites.find(item=>item.id===directory.default_site);
  assert.equal(directory.sites.length,4);assert.equal(directory.sites.filter(item=>item.source_mode==='synthetic'&&item.name.includes('假设')).length,3);
  const weatherPath='/api/v1/energy/sites/'+site.id+'/weather',weather=await(await context.request.get(weatherPath)).json();
  assert.ok(['ready','stale'].includes(weather.status),JSON.stringify(weather));
  const catalog=await(await context.request.get('/api/v1/energy/catalog')).json(),selected=await(await context.request.get('/api/v1/energy/simulations/current?source_id='+catalog.default_source)).json();
  assert.ok(selected.session_id,'实际当前轮次尚未就绪，不编造本轮数字');
  const ctx=await(await context.request.get('/api/v1/energy/simulations/'+selected.session_id+'/context')).json();assert.ok(ctx.simulation.wall_clock.is_current_cycle);
  const ended=ctx.points.filter(point=>Date.parse(point.end)<=Date.parse(ctx.cutoff)).sort((a,b)=>Date.parse(a.start)-Date.parse(b.start)),power=ended.at(-1)?.pv_comparison??null,energy=ended.every(point=>point.pv_comparison!==null)?ended.reduce((sum,point)=>sum+point.pv_comparison*(Date.parse(point.end)-Date.parse(point.start))/3600000,0):null;
  receipt.weather={...weather};receipt.replay={source_id:ctx.source_id,session_id:selected.session_id,cutoff:ctx.cutoff,power_mw:power,estimated_energy_mwh:energy};
  await page.goto('/?page=sites');
  const fields=page.getByRole('region',{name:'所选电厂信息',exact:true}),marker=page.getByRole('button',{name:site.name+'：查看信息',exact:true}),card=page.getByRole('article',{name:'地图电厂卡片',exact:true}),map=page.locator('.energy-site-map');
  async function value(label,number){if(number===null)return;await page.waitForFunction(({label,number})=>[...document.querySelectorAll('.energy-site-key-metrics > div,.energy-replay-summary dl > div')].some(e=>e.querySelector('dt')?.textContent?.startsWith(label)&&e.querySelector('dd')?.textContent?.includes(new Intl.NumberFormat('zh-CN',{minimumFractionDigits:2,maximumFractionDigits:2}).format(number))),{label,number});}
  await value('气温',weather.temperature_c);await value('风速',weather.wind_speed_ms);await value('出力参考',power);await value('累计估算电量',energy);assert.equal(await fields.getByText('未接入',{exact:true}).count(),0);
  receipt.checks.push('地图气温风速与登记坐标真实天气API一致；出力与累计估算电量与工作台同一当前轮次、来源和揭示截止一致，未启动模型');
  const regional=page.getByRole('region',{name:'当前业务摘要',exact:true});
  assert.match(await fields.locator('.energy-site-project-capacity').innerText(),new RegExp('项目装机.*'+site.capacity_mw+' MW'));
  assert.equal(await regional.getByText('项目装机',{exact:true}).count(),0);assert.doesNotMatch(await regional.innerText(),/CAISO|NP15|模拟|已揭示至/);
  const mapSummary={text:await regional.innerText(),power:await regional.locator('[data-replay-metric="power"] dd').innerText(),energy:await regional.locator('[data-replay-metric="energy"] dd').innerText()};
  const hour=ended.at(-1)?.start.slice(11,13)||'00';
  await page.goto('/?'+new URLSearchParams({page:'home',task:'pv_day',source:catalog.default_source,day:ctx.day,hour}));await regional.waitFor();await value('出力参考',power);await value('累计估算电量',energy);
  assert.equal(await regional.locator('[data-replay-metric="power"] dd').innerText(),mapSummary.power);assert.equal(await regional.locator('[data-replay-metric="energy"] dd').innerText(),mapSummary.energy);assert.equal(await page.locator('.energy-home-flow > .energy-replay-summary').count(),0);assert.equal(await page.locator('.energy-detail .energy-replay-summary[data-layout=detail]').count(),1);
  if(power!==null){const actual=page.locator('.energy-slot-metric').filter({has:page.getByRole('heading',{name:'光伏出力',exact:true})}).locator('.energy-slot-actual strong');await actual.waitFor();assert.equal(await actual.innerText(),new Intl.NumberFormat('zh-CN',{minimumFractionDigits:2,maximumFractionDigits:2}).format(power));}
  await page.screenshot({path:out+'/overview-data-1440.png',fullPage:true});
  receipt.sharedSummary={map:mapSummary,overview:await regional.innerText(),capacity_context:'selected project archive only; excluded from regional metrics'};
  await page.goto('/?page=sites');await fields.waitFor();await value('出力参考',power);await value('累计估算电量',energy);
  receipt.checks.push('项目装机112MW与NP15区域模拟分属独立字段；地图与总览同一来源、截止的摘要逐字一致，并与总览所选小时实际出力一致');
  for(const[width,height]of[[1440,810],[375,812]]){
   await page.setViewportSize({width,height});await page.waitForTimeout(400);const panel=await fields.boundingBox(),m=await map.boundingBox();assert.ok(panel.y>=m.y&&panel.y+panel.height<=m.y+m.height-25);assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+2));
   await marker.click();await card.waitFor();await page.waitForTimeout(350);const r=await card.boundingBox();assert.ok(r.x>=m.x-2&&r.x+r.width<=m.x+m.width+2&&r.y>=m.y-2&&r.y+r.height<=m.y+m.height+2,JSON.stringify({r,m}));assert.ok(r.x+r.width<=panel.x||r.x>=panel.x+panel.width||r.y+r.height<=panel.y||r.y>=panel.y+panel.height,JSON.stringify({r,panel}));
   await page.screenshot({path:out+'/site-data-'+width+'.png',fullPage:true});await card.getByRole('button',{name:'关闭地图卡片'}).click();await card.waitFor({state:'hidden'});
  }
  receipt.checks.push('桌面和375窄屏真实数值字段可读，常驻浮层与点击卡片不重叠、不推动地图');
  await page.setViewportSize({width:1440,height:810});
  const search=page.getByRole('searchbox',{name:'搜索电厂名称',exact:true});
  receipt.hypotheticalSites=[];
  for(const assumed of directory.sites.filter(item=>item.source_mode==='synthetic')){
   await search.fill(assumed.name);await page.getByRole('button',{name:'选中并定位'+assumed.name,exact:true}).click();await fields.getByRole('heading',{name:assumed.name,exact:true}).waitFor();
   assert.match(await fields.locator('.energy-site-project-capacity').innerText(),new RegExp(assumed.capacity_mw+' MW'));assert.ok((await fields.innerText()).includes(assumed.region));
   const point=page.getByRole('button',{name:assumed.name+'：查看信息',exact:true});await point.click();await card.waitFor();await card.getByRole('tab',{name:'数据',exact:true}).click();
   await card.getByText('可查看',{exact:true}).first().waitFor();assert.doesNotMatch(await card.innerText(),/待接入|未接入|模拟|CAISO|NP15/);
   const w=await(await context.request.get('/api/v1/energy/sites/'+assumed.id+'/weather')).json();assert.equal(w.site_id,assumed.id);assert.equal(w.requested_location.latitude,assumed.location.latitude);assert.equal(w.requested_location.longitude,assumed.location.longitude);
   receipt.hypotheticalSites.push({name:assumed.name,source_mode:assumed.source_mode,capacity_mw:assumed.capacity_mw,weather_status:w.status});
   await page.screenshot({path:out+'/site-'+assumed.id+'.png'});await card.getByRole('button',{name:'关闭地图卡片'}).click();await card.waitFor({state:'hidden'});
  }
  await search.fill(site.name);await page.getByRole('button',{name:'选中并定位'+site.name,exact:true}).click();
  assert.doesNotMatch(await fields.innerText(),/模拟|CAISO|NP15|MET Norway|CC BY|已揭示至|待接入|未接入/);assert.equal(await fields.locator('.energy-site-weather-source,.energy-site-live-scope').count(),0);
  assert.ok(await fields.getByRole('link',{name:'天气',exact:true}).getAttribute('href'));
  receipt.checks.push('新增三座明确假设的电厂可搜索切换定位，容量地点与天气请求逐站绑定；数据标签根据实际响应显示，不保留待接入；来源名与重复时间不占首屏，天气授权可点开');
  let fixture={...weather,valid_at:new Date().toISOString(),condition:'阴',temperature_c:0,wind_speed_ms:0};
  await page.route('**'+weatherPath,route=>route.fulfill({status:200,contentType:'application/json',body:JSON.stringify(fixture)}));await page.reload();await value('气温',0);await value('风速',0);
  fixture={...fixture,valid_at:new Date(Date.now()-2*3600000).toISOString(),condition:'过期天气软件夹具',temperature_c:99,wind_speed_ms:99};await page.reload();await fields.getByRole('alert').filter({hasText:'当地天气暂不可用'}).waitFor();assert.ok(!(await fields.innerText()).includes('过期天气软件夹具'));
  fixture={...fixture,site_id:'explicit-other-plant-fixture',valid_at:new Date().toISOString(),condition:'另一电厂天气软件夹具'};await page.reload();await page.waitForTimeout(500);assert.ok(!(await fields.innerText()).includes('另一电厂天气软件夹具'));
  receipt.checks.push('明确软件夹具：0°C和0m/s保留，过期天气不当作当前，错电厂响应不显示');
  assert.deepEqual(receipt.pageErrors,[]);receipt.status='passed_data_integration';
 }catch(error){receipt.status='failed';receipt.error=String(error);throw error;}
 finally{fs.writeFileSync(out+'/receipt.json',JSON.stringify(receipt,null,2));await browser.close();}
 console.log(JSON.stringify(receipt));
})().catch(error=>{console.error(error);process.exitCode=1});
