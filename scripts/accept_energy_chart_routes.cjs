const {chromium}=require(process.env.CECEP_PLAYWRIGHT_MODULE||'playwright'),assert=require('node:assert/strict'),fs=require('node:fs');
const base=process.env.CECEP_UI_BASE_URL;
if(process.platform!=='linux'||process.env.CECEP_UI_ISOLATED!=='1'||!base||new URL(base).hostname!=='127.0.0.1'||new URL(base).port==='8503')throw Error('仅核验服务器隔离服务。');
const out='runtime/chart-route-check';fs.mkdirSync(out,{recursive:true});
(async()=>{const browser=await chromium.launch({headless:true,executablePath:process.env.CECEP_CHROMIUM_PATH,args:['--no-sandbox']});const receipt={commit:require('node:child_process').execFileSync('git',['rev-parse','HEAD'],{encoding:'utf8'}).trim(),production:false,status:'running',routes:[],pageErrors:[],businessWrites:[],boundaries:[]};
try{
 const c=await browser.newContext({baseURL:base,viewport:{width:1440,height:900},locale:'zh-CN',hasTouch:true}),p=await c.newPage(),password=require('node:crypto').randomBytes(24).toString('base64url');
 assert.ok((await c.request.post('/api/v1/auth/register',{data:{username:'chart_route_'+Date.now(),display_name:'图表全页核验',password,confirm_password:password}})).ok());p.on('pageerror',error=>receipt.pageErrors.push(error.message));await p.route('**/api/**',route=>{if(!['GET','HEAD','OPTIONS'].includes(route.request().method())){receipt.businessWrites.push(new URL(route.request().url()).pathname);return route.fulfill({status:403,contentType:'application/json',body:'{"detail":"隔离核验只读"}'});}return route.continue();});
 async function verify(name,minimum=1){
  await p.waitForFunction(minimum=>[...document.querySelectorAll('[data-chart-tooltip-policy="click-exclusive"]')].filter(el=>el.getBoundingClientRect().width>0&&el.getBoundingClientRect().height>0).length>=minimum,minimum);
  const charts=p.locator('[data-chart-tooltip-policy="click-exclusive"]:visible'),n=await charts.count(),labels=[];
  for(let i=0;i<n;i++){
   const chart=charts.nth(i),label=await chart.getAttribute('aria-label');labels.push(label);assert.equal(await chart.getAttribute('data-chart-interaction'),'independent');await chart.scrollIntoViewIfNeeded();const b=await chart.boundingBox();
   await chart.hover({position:{x:b.width*.2,y:b.height*.4}});await p.waitForTimeout(70);assert.ok(await p.locator('[data-chart-tooltip-open="true"]').count()<=1);
   let opened=false;
   for(const[x,y]of[[.2,.35],[.35,.65],[.12,.5]]){const box=await chart.boundingBox();await p.mouse.click(box.x+48+(box.width-70)*x,box.y+14+(box.height-50)*y);await p.waitForTimeout(100);if(await chart.getAttribute('data-chart-tooltip-open')==='true'){opened=true;break;}await p.keyboard.press('Escape');}
   assert.ok(opened,name+' / '+label+'没有可点击提示');assert.equal(await p.locator('[data-chart-tooltip-open="true"]').count(),1);await p.keyboard.press('Escape');assert.equal(await p.locator('[data-chart-tooltip-open="true"]').count(),0);
  }
  receipt.routes.push({name,charts:n,labels,status:'passed_click_and_close'});
 }
 for(const[page,task,name]of[['home','pv_day','业务总览'],['day','pv_day','日前出力'],['intraday','pv_update','日内出力'],['day','price_day','日前电价'],['intraday','price_update','价差']]){
  await p.goto('/?'+new URLSearchParams({page,task}));await verify(name,2);
  await p.getByRole('navigation',{name:'预测曲线与误差分析',exact:true}).getByRole('button',{name:'误差分析',exact:true}).click();await verify(name+'误差分析',1);
 }
 await p.goto('/?page=data');await verify('基础数据天气',4);const topics=p.getByRole('navigation',{name:'数据类别',exact:true});
 for(const name of ['光伏与风电','系统负荷','源预报','价格分项']){await topics.getByRole('button',{name,exact:true}).click();await verify('基础数据'+name,1);}
 await p.setViewportSize({width:375,height:812});await verify('375基础数据',1);await p.screenshot({path:out+'/data-mobile.png',fullPage:true});
 await p.setViewportSize({width:1440,height:900});await p.goto('/?page=review');await p.getByRole('region',{name:'业务复盘工作区',exact:true}).waitFor();const history=p.getByRole('button',{name:'历史报告',exact:true});
 if(await history.count()){await history.click();const dialog=p.getByRole('dialog',{name:'历史复盘报告',exact:true});await dialog.waitFor();await p.waitForTimeout(200);const entries=dialog.locator('.epr-history-item');if(await entries.count()){await entries.first().click();await dialog.waitFor({state:'hidden'});await p.waitForTimeout(500);const n=await p.locator('[data-chart-tooltip-policy="click-exclusive"]:visible').count();if(n)await verify('保存复盘报告',1);else receipt.boundaries.push('当前保存复盘章节为记录表格，无可见图表；复盘图类型另用明确软件夹具验证');}else{receipt.boundaries.push('此来源尚无保存复盘报告；未创建业务报告凑验收');await p.keyboard.press('Escape');}}
 assert.deepEqual(receipt.pageErrors,[]);assert.deepEqual(receipt.businessWrites,[]);receipt.status='passed_actual_chart_routes';console.log(JSON.stringify(receipt));
}catch(error){receipt.status='failed';receipt.error=String(error);throw error;}finally{fs.writeFileSync(out+'/receipt.json',JSON.stringify(receipt,null,2));await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
