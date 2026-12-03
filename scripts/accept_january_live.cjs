// Actual existing-weight simulation in an isolated product copy; no production confirmations.
const {chromium}=require('../runtime/ui-qa/node_modules/playwright-core');
const fs=require('fs'),crypto=require('crypto'),assert=require('assert/strict');
const base=process.env.CECEP_LIVE_UI_BASE||'http://127.0.0.1:18871',dir='runtime/january-live-ui';
(async()=>{
 fs.mkdirSync(dir,{recursive:true});const browser=await chromium.launch({headless:true,executablePath:'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'});
 const ctx=await browser.newContext({viewport:{width:1440,height:1000}}),p=await ctx.newPage(),errors=[],failures=[],checks=[];p.setDefaultTimeout(30000);
 p.on('pageerror',e=>errors.push(e.message));p.on('response',r=>{if(r.status()>=500)failures.push(r.url());});
 const capture=async name=>p.screenshot({path:dir+'/'+name+'.png',fullPage:true});
 const api=async path=>{const r=await ctx.request.get(base+path);assert.equal(r.status(),200,(await r.text()).slice(0,500));return r.json();};
 try{
  assert.equal((await ctx.request.get(base+'/api/v1/replay/live/context')).status(),401);
  const pw=crypto.randomBytes(24).toString('base64url');const r=await ctx.request.post(base+'/api/v1/auth/register',{data:{username:'january_review_'+crypto.randomBytes(5).toString('hex'),display_name:'连续预测隔离验收',password:pw,confirm_password:pw}});assert.equal(r.status(),200);
  await p.goto(base+'/replay');await p.getByRole('heading',{name:'一月连续预测',exact:true}).waitFor();await p.locator('.january-live-task-tabs button').nth(5).waitFor();
  const initial=await api('/api/v1/replay/live/context');assert.equal(initial.tasks.length,6);assert.equal(initial.period_seconds,900);assert.equal(initial.history.length,2);
  assert.equal(initial.tasks.filter(t=>t.called).length,5);assert.equal(initial.tasks.find(t=>t.key==='intraday_spread_reference').new_points,0);
  assert(initial.tasks.every(t=>t.points.every(v=>v.end<=initial.observed_until||v.actual===null)));
  const chart=p.getByRole('img',{name:'当前和历史保存预测与已揭示实际',exact:true});await chart.locator('canvas').waitFor();await chart.click({position:{x:240,y:180}});await p.getByLabel('连续预测所选时段',{exact:true}).waitFor();await capture('01-当前预测与同点联动');checks.push('six_native_tasks_and_point_link');
  await p.getByRole('button',{name:'查看本次实际输入',exact:true}).click();const dialog=p.getByRole('dialog',{name:'本轮模型实际输入',exact:true});await dialog.getByRole('table').waitFor();assert(await dialog.getByText('输入截止',{exact:false}).count());await capture('02-同点实际输入');await dialog.getByRole('button',{name:'关闭弹窗',exact:true}).click();checks.push('saved_input_follows_adopted_prediction');
  const labels=['实时电价','光伏日前','光伏日内','日前小时电价','申报前价差','日内价差'];
  for(let i=0;i<labels.length;i++){await p.locator('.january-live-task-tabs button').nth(i).click();await p.waitForFunction(i=>document.querySelectorAll('.january-live-task-tabs button')[i]?.getAttribute('aria-pressed')==='true',i);assert.equal(await chart.count(),1);}
  await p.getByText('当前缺少完整近期参考，未调用日内权重；保留原预测或日前基线',{exact:true}).waitFor();await p.getByText('已到可见时点但源文件缺值：11点。保留缺失，不能用于误差评价。',{exact:true}).waitFor();await capture('03-源文件缺值与沿用基线');checks.push('real_january_missing_prices_are_visible');
  await p.getByRole('button',{name:'历史预测与实绩',exact:true}).click();const select=p.getByLabel('连续预测历史版本',{exact:true});await select.selectOption(initial.history[1].id);await p.waitForResponse(r=>r.url().includes('tick_id='+initial.history[1].id));await chart.waitFor();assert.equal((await api('/api/v1/replay/live/context?tick_id='+initial.history[1].id)).selected_tick.id,initial.history[1].id);await capture('04-历史预测与逐步实绩');checks.push('historical_version_selection');
  await p.getByRole('button',{name:'当前六项预测',exact:true}).click();await p.getByRole('button',{name:'暂停推进',exact:true}).click();await p.getByRole('button',{name:'继续运行',exact:true}).waitFor();assert.equal((await api('/api/v1/replay/live/context')).state,'paused');await p.getByRole('button',{name:'继续运行',exact:true}).click();await p.getByRole('button',{name:'暂停推进',exact:true}).waitFor();checks.push('authenticated_pause_resume');
  for(const width of [1280,375]){await p.setViewportSize({width,height:width===375?844:1000});await p.waitForTimeout(250);assert.equal(await p.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false,'page overflow '+width);await capture('05-界面-'+width);}
  const nested=await p.evaluate(()=>[...document.querySelectorAll('table,table *')].filter(e=>{const c=getComputedStyle(e);return ['auto','scroll'].includes(c.overflowY)&&e.scrollHeight>e.clientHeight+2;}).length);assert.equal(nested,0);
  await p.getByRole('button',{name:'单日历史场景',exact:true}).click();await p.getByRole('heading',{name:'模拟数据接入',exact:true}).waitFor();await p.getByRole('button',{name:'一月连续预测',exact:true}).click();await p.getByRole('heading',{name:'一月连续预测',exact:true}).waitFor();checks.push('old_historical_entry_and_mobile');
  assert.deepEqual(errors,[]);assert.deepEqual(failures,[]);
  fs.writeFileSync(dir+'/receipt.json',JSON.stringify({status:'passed',environment:'isolated_product_copy',checks,errors,failures,production_actions:false},null,2));console.log(JSON.stringify({status:'passed',checks}));
 }catch(e){await capture('失败');fs.writeFileSync(dir+'/failure.json',JSON.stringify({message:e.message,errors,failures,checks},null,2));throw e;}finally{await ctx.close();await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
