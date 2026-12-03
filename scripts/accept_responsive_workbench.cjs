// Responsive checks against the named isolated service; production auth stays intact.
const {chromium}=require('../runtime/ui-qa/node_modules/playwright');
const fs=require('fs'),crypto=require('crypto'),assert=require('assert/strict');
const base='http://127.0.0.1:18517',out='runtime/responsive-workbench';
fs.mkdirSync(out,{recursive:true});
(async()=>{
 const browser=await chromium.launch({headless:true,executablePath:'C:/Users/wmh/AppData/Local/ms-playwright/chromium-1208/chrome-win64/chrome.exe'});
 const context=await browser.newContext({viewport:{width:691,height:620},deviceScaleFactor:2});
 const p=await context.newPage(),errors=[],checks=[];p.on('pageerror',e=>errors.push(e.message));p.setDefaultTimeout(20000);
 try{
  const password=crypto.randomBytes(32).toString('base64url');
  const a=await context.request.post(base+'/api/v1/auth/register',{data:{username:'responsive_'+crypto.randomBytes(6).toString('hex'),display_name:'布局隔离验收',password,confirm_password:password}});
  assert(a.ok(),'Isolated authentication failed');
  const url=tab=>base+'/?'+new URLSearchParams({source:'market:shandong',tab,date:'2025-11-29',cutoff_at:'2025-11-29T12:00:00+08:00'});
  const navigate=async(name)=>{const menu=p.getByRole('button',{name:'打开页面导航',exact:true});if(await menu.isVisible())await menu.click();await p.getByRole('button',{name,exact:true}).click();};
  for(const width of [691,375,900,1024,1440,1920]){
   await p.setViewportSize({width,height:width>900?810:620});await p.goto(url('overview'));await p.getByRole('heading',{name:'业务总览',exact:true}).waitFor();await p.locator('.overview-hour-distribution').waitFor();
   const dimensions=await p.evaluate(()=>{const box=s=>{const r=document.querySelector(s).getBoundingClientRect();return {y:r.y,height:r.height,bottom:r.bottom}};return {sidebar:box('.energy-sidebar'),heading:box('.energy-heading'),filters:box('.energy-filters'),body:box('.energy-scroll'),overflow:document.documentElement.scrollWidth>innerWidth,dates:[...document.querySelector('.date-navigator-controls').children].map(e=>e.getBoundingClientRect().top),navOverflow:document.querySelector('.workspace-desktop-navigation').scrollWidth>document.querySelector('.workspace-desktop-navigation').clientWidth+1};});
   assert(!dimensions.overflow,'Page overflow '+width);assert(new Set(dimensions.dates).size===1,'Date controls wrapped '+width);
   if(width<=900){assert(dimensions.sidebar.height<=60,'Navigation too tall '+width);assert(dimensions.body.y<260,'Working content below first screen '+width);}
   if(width===691){
    await p.screenshot({path:out+'/01-窄窗口总览.png'});const trigger=p.getByRole('button',{name:'打开页面导航',exact:true});await trigger.click();const dialog=p.getByRole('dialog',{name:'页面导航',exact:true});await dialog.waitFor();assert.equal(await dialog.getByRole('button',{name:'日前预测核对',exact:true}).count(),1);await p.screenshot({path:out+'/02-标准页面导航.png'});await p.keyboard.press('Escape');await dialog.waitFor({state:'hidden'});await trigger.focus();await trigger.click();await dialog.getByRole('button',{name:'日前预测核对',exact:true}).click();await p.getByRole('heading',{name:'日前预测核对',exact:true}).waitFor();assert.equal(await p.getByRole('dialog').count(),0);assert(await trigger.evaluate(e=>e===document.activeElement),'Focus did not return after menu choice');await p.screenshot({path:out+'/03-窄窗口预测.png'});
    await navigate('量价方案');await p.getByRole('heading',{name:'量价方案',exact:true}).waitFor();await p.screenshot({path:out+'/04-窄窗口方案.png'});await navigate('复盘与证据');await p.getByRole('heading',{name:'复盘与证据',exact:true}).waitFor();await p.screenshot({path:out+'/05-窄窗口复盘.png'});
   }
   if(width===375||width===1440)await p.screenshot({path:out+'/总览-'+width+'.png'});
   checks.push({width,...dimensions});
  }
  assert.deepEqual(errors,[]);fs.writeFileSync(out+'/receipt.json',JSON.stringify({status:'passed_isolated_responsive_navigation',production_browser:false,checks,errors},null,2));console.log(JSON.stringify(checks));
 }catch(e){await p.screenshot({path:out+'/failure.png'});throw e;}finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
