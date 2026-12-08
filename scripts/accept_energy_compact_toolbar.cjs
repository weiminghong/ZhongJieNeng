const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
if(process.platform!=='linux')throw Error('请在服务器候选执行。');
const base=process.env.CECEP_UI_BASE_URL;
if(!base||new URL(base).hostname!=='127.0.0.1'||new URL(base).port==='8503'||process.env.CECEP_UI_ISOLATED!=='1')throw Error('仅验证隔离服务。');
const {chromium}=require(process.env.CECEP_PLAYWRIGHT_MODULE||'playwright');
const out=path.resolve('runtime/compact-toolbar-qa');fs.mkdirSync(out,{recursive:true});
(async()=>{
 const browser=await chromium.launch({headless:true,executablePath:process.env.CECEP_BROWSER_EXECUTABLE,args:['--no-sandbox']});
 const receipt={commit:require('node:child_process').execFileSync('git',['rev-parse','HEAD'],{encoding:'utf8'}).trim(),production:false,data:'isolated real-data snapshot',checks:[],pageErrors:[],blockedBusinessWrites:[]};
 try{
  const c=await browser.newContext({baseURL:base,viewport:{width:1440,height:810},locale:'zh-CN'}),p=await c.newPage();
  p.on('pageerror',error=>receipt.pageErrors.push(error.message));
  const password=require('node:crypto').randomBytes(24).toString('base64url');
  assert.ok((await c.request.post('/api/v1/auth/register',{data:{username:'toolbar_'+Date.now(),display_name:'工具栏核对',password,confirm_password:password}})).ok());
  await p.route('**/api/**',route=>{
   const r=route.request();if(['GET','HEAD','OPTIONS'].includes(r.method()))return route.continue();
   receipt.blockedBusinessWrites.push(new URL(r.url()).pathname);
   return route.fulfill({status:403,contentType:'application/json',body:JSON.stringify({detail:'隔离验证仅查看已有记录。'})});
  });
  const catalog=await(await c.request.get('/api/v1/energy/catalog')).json(),source=catalog.sources.find(s=>s.id===catalog.default_source);
  assert.ok(source);
  const routes=[['home','home','pv_day'],['power-day','day','pv_day'],['price-day','day','price_day'],['power-update','intraday','pv_update'],['spread','intraday','price_update']];
  for(const [name,page,task] of routes)for(const day of ['2025-12-18',source.end]){
   await p.setViewportSize({width:1440,height:810});
   await p.goto('/?'+new URLSearchParams({page,task,day}));await p.locator('.energy-app').waitFor();
   await p.locator('.energy-chart canvas').first().waitFor();
   assert.equal(await p.getByRole('button',{name:'历史回看',exact:true}).count(),0);
   assert.equal(await p.getByRole('button',{name:'本轮运行',exact:true}).count(),0);
   assert.equal(await p.locator('.energy-time-scope').count(),0);
   assert.equal(await p.locator('.energy-content .energy-analysis-toolbar').count(),0);
   if(page!=='home')assert.equal(await p.locator('.energy-time-navigation nav[aria-label="预测分析内容"]').count(),1);
   for(const [width,height] of [[1440,810],[1280,720],[1720,720],[375,812]]){
    await p.setViewportSize({width,height});await p.waitForTimeout(100);
    const geometry=await p.evaluate(()=>{
     const row=document.querySelector('.energy-time-context'),date=row?.querySelector('label'),clock=row?.querySelector('.energy-time-cutoff'),nav=row?.querySelector('.energy-time-navigation');
     const rect=e=>e?{top:e.getBoundingClientRect().top,bottom:e.getBoundingClientRect().bottom}:null;
     return {viewport:innerWidth,scroll:document.documentElement.scrollWidth,date:rect(date),clock:rect(clock),nav:rect(nav)};
    });
    assert.ok(geometry.scroll<=width+2,JSON.stringify({name,day,...geometry}));
    if(width>760&&geometry.nav){assert.ok(Math.abs(geometry.date.top+geometry.date.bottom-geometry.nav.top-geometry.nav.bottom)<10,JSON.stringify({name,day,...geometry}));}
    receipt.checks.push({name,day,width,singleRow:width>760?true:'responsive wrap'});
    if(day===source.end&&(width===1440||width===375))await p.screenshot({path:path.join(out,name+'-'+width+'.png'),fullPage:true});
   }
   if(page!=='home'){
    await p.getByRole('button',{name:'关联数据',exact:true}).click();assert.equal(await p.getByRole('button',{name:'关联数据',exact:true}).getAttribute('aria-current'),'page');
    await p.getByRole('button',{name:'历史结果',exact:true}).click();await p.getByRole('heading',{name:'历史保存结果',exact:true}).waitFor();
    assert.equal(await p.locator('.energy-time-navigation nav[aria-label="预测分析内容"]').count(),1);
    await p.getByRole('button',{name:'量价联动',exact:true}).click();await p.locator('.energy-chart canvas').first().waitFor();
   }
  }
  for(const page of ['plan','review','evidence','data','sites','proposals','corrections']){
   await p.goto('/?'+new URLSearchParams({page,day:'2025-12-18'}));await p.locator('.energy-app').waitFor();
   assert.equal(await p.locator('.energy-time-scope').count(),0);
   assert.equal(await p.getByRole('navigation',{name:'结果查看方式'}).count(),0);
  }
  assert.deepEqual(receipt.pageErrors,[]);assert.deepEqual(receipt.blockedBusinessWrites,[]);
  receipt.status='passed_isolated_only';
 }catch(error){receipt.status='failed';receipt.error=String(error);throw error;}
 finally{fs.writeFileSync(path.join(out,'receipt.json'),JSON.stringify(receipt,null,2));await browser.close();}
 console.log(JSON.stringify({status:receipt.status,checks:receipt.checks.length,pageErrors:receipt.pageErrors}));
})().catch(error=>{console.error(error);process.exitCode=1;});
