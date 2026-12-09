const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
if(process.platform!=='linux')throw Error('只在服务器候选执行。');
const base=process.env.CECEP_PLAN_QA_URL;
if(!base||new URL(base).hostname!=='127.0.0.1'||new URL(base).port==='8503')throw Error('只验证隔离方案夹具。');
const {chromium}=require(process.env.CECEP_PLAYWRIGHT_MODULE||'playwright'),out=path.resolve('runtime/audit-alignment-qa');fs.mkdirSync(out,{recursive:true});
(async()=>{
 const browser=await chromium.launch({headless:true,executablePath:process.env.CECEP_BROWSER_EXECUTABLE,args:['--no-sandbox']});
 const receipt={commit:require('node:child_process').execFileSync('git',['rev-parse','HEAD'],{encoding:'utf8'}).trim(),production:false,source_mode:'synthetic',geometry:[],pageErrors:[],businessWrites:[]};
 try{
  const c=await browser.newContext({baseURL:base,viewport:{width:1440,height:810},locale:'zh-CN'}),p=await c.newPage();
  p.on('pageerror',e=>receipt.pageErrors.push(e.message));
  const password=require('node:crypto').randomBytes(24).toString('base64url');
  assert.ok((await c.request.post('/api/v1/auth/register',{data:{username:'audit_align_'+Date.now(),display_name:'审核布局核对',password,confirm_password:password}})).ok());
  const fixture=await(await c.request.get('/__plan_fixture')).json();assert.equal(fixture.source_mode,'synthetic');assert.equal(fixture.new_model_calls,0);assert.equal(fixture.llm_calls,0);
  await p.route('**/api/v1/energy/**',route=>{
   if(route.request().method()==='GET')return route.continue();
   receipt.businessWrites.push(new URL(route.request().url()).pathname);
   return route.fulfill({status:403,contentType:'application/json',body:JSON.stringify({detail:'隔离布局核验不提交业务。'})});
  });
  await p.goto('/?'+new URLSearchParams({page:'plan',plan:fixture.plans.intraday_latest,task:'pv_update',hour:'14'}));
  const opener=p.getByRole('button',{name:'查看完整审核',exact:true});await opener.click();
  const dialog=p.getByRole('dialog',{name:'本版方案审核',exact:true});await dialog.waitFor();await dialog.locator('.plan-office-check-table tbody tr').first().waitFor();
  const note=dialog.getByLabel('整版审核意见',{exact:true}),confirm=dialog.getByRole('button',{name:'确认采用并归档',exact:true});await note.waitFor();assert.ok(await confirm.isDisabled());
  for(const [width,height] of [[1440,810],[1280,720],[1720,720],[1920,1080],[3288,1430],[375,812]]){
   await p.setViewportSize({width,height});await p.waitForTimeout(100);
   const layout=await dialog.evaluate(d=>{
    const rect=e=>{const r=e.getBoundingClientRect();return {x:r.x,y:r.y,width:r.width,height:r.height,right:r.right,bottom:r.bottom,cx:r.x+r.width/2,cy:r.y+r.height/2};};
    const table=d.querySelector('.plan-office-check-table'),input=d.querySelector('[aria-label="整版审核意见"]'),button=d.querySelector('.energy-dialog-footer .primary-button');
    return {viewport:innerWidth,scroll:document.documentElement.scrollWidth,dialog:rect(d),table:rect(table),input:rect(input),button:rect(button),headers:[...table.querySelectorAll('thead th')].map(rect),rows:[...table.querySelectorAll('tbody tr')].map(row=>({cells:[...row.children].map(rect),state:rect(row.querySelector('.plan-office-conclusion')),action:rect(row.querySelector('button'))})),body:d.querySelector('.energy-dialog-content').getBoundingClientRect().width};
   });
   assert.ok(layout.scroll<=width+2);assert.ok(Math.abs(layout.dialog.cx-width/2)<=1.1,JSON.stringify(layout));
   assert.ok(layout.table.right<=layout.dialog.right+1);
   if(width>760){
    assert.ok(Math.abs(layout.input.cy-layout.button.cy)<=1,'底部输入与按钮中心线');assert.ok(Math.abs(layout.input.height-layout.button.height)<=1,'底部控件同高');
    for(const row of layout.rows){
     for(let col=0;col<6;col++){assert.ok(Math.abs(row.cells[col].x-layout.headers[col].x)<=1);assert.ok(Math.abs(row.cells[col].width-layout.headers[col].width)<=1);}
     assert.ok(Math.abs(row.state.cy-row.action.cy)<=1,'行内状态与按钮中心线');
     assert.ok(Math.abs(row.action.cx-layout.headers[5].cx)<=1,'操作按钮与表头列中心');
    }
   }else{
    assert.ok(Math.abs(layout.input.x-layout.button.x)<=1);assert.ok(Math.abs(layout.input.width-layout.button.width)<=1);assert.ok(layout.input.bottom<=layout.button.y+1);
   }
   receipt.geometry.push(layout);await p.screenshot({path:path.join(out,'audit-'+width+'.png'),fullPage:false});
  }
  await p.setViewportSize({width:1440,height:810});await note.fill('仅核对布局，不提交审核');assert.ok(await confirm.isDisabled());
  await p.keyboard.press('Escape');await dialog.waitFor({state:'hidden'});assert.ok(await opener.evaluate(e=>e===document.activeElement));
  assert.deepEqual(receipt.pageErrors,[]);assert.deepEqual(receipt.businessWrites,[]);receipt.status='passed_isolated_only';
 }catch(error){receipt.status='failed';receipt.error=String(error);throw error;}
 finally{fs.writeFileSync(path.join(out,'receipt.json'),JSON.stringify(receipt,null,2));await browser.close();}
 console.log(JSON.stringify({status:receipt.status,viewports:receipt.geometry.length,pageErrors:receipt.pageErrors,businessWrites:receipt.businessWrites}));
})().catch(error=>{console.error(error);process.exitCode=1;});
