// Existing-data input replay with actual weights, against an isolated server only.
const {chromium}=require('../runtime/ui-qa/node_modules/playwright-core');
const crypto=require('crypto'),fs=require('fs'),assert=require('assert/strict');
const base='http://127.0.0.1:18503',dir='runtime/replay-ui';
(async()=>{
 fs.mkdirSync(dir,{recursive:true});const browser=await chromium.launch({headless:true,executablePath:'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'});
 const ctx=await browser.newContext({viewport:{width:1440,height:1000}}),page=await ctx.newPage(),errors=[],checks=[];page.setDefaultTimeout(30000);page.on('pageerror',e=>errors.push(e.message));
 async function api(path,body){const r=body?await ctx.request.post(base+path,{data:body,timeout:180000}):await ctx.request.get(base+path,{timeout:180000});assert.equal(r.status(),200,(await r.text()).slice(0,600));return r.json();}
 let sid;
 const view=()=>api('/api/v1/replay/sessions/'+sid);
 const act=(action,extra={})=>api('/api/v1/replay/sessions/'+sid+'/commands',{action,key:crypto.randomBytes(16).toString('hex'),reason:'已有数据全链隔离回放验收',...extra});
 try{
  const pw=crypto.randomBytes(24).toString('base64url');await api('/api/v1/auth/register',{username:'replay_qa_'+crypto.randomBytes(6).toString('hex'),display_name:'实时回放隔离验收',password:pw,confirm_password:pw});
  await page.goto(base+'/replay');await page.getByRole('heading',{name:'实时接入模拟',exact:true}).waitFor();
  const catalog=await api('/api/v1/replay/catalog');assert(catalog.dates.includes('2025-11-29'));
  await page.getByLabel('目标业务日',{exact:true}).fill('2025-11-29');await page.getByLabel('随机种子',{exact:true}).fill('17');
  const creation=page.waitForResponse(r=>r.url().endsWith('/api/v1/replay/sessions')&&r.request().method()==='POST',{timeout:180000});await page.getByRole('button',{name:'按选定日期创建',exact:true}).click();const created=await creation;assert.equal(created.status(),200,(await created.text()).slice(0,400));sid=(await created.json()).id;assert(sid);await page.getByText('模拟时钟',{exact:true}).waitFor();
  let d=await view();assert.equal(d.clock.clock_at,'2025-11-28T09:00:00+08:00');assert.equal(d.tasks.filter(t=>!t.intraday&&t.points.length===t.expected).length,4);assert(d.tasks.every(t=>t.points.every(p=>p.actual===null)));checks.push('actual_existing_day_ahead_weights_no_target_actuals');await page.screenshot({path:dir+'/日前准备.png',fullPage:true});
  // Zero is a real test value in the isolated input layer, not a missing value.
  await act('inject',{day:'2025-11-29',slot:40,field:'pv_actual',value:0,arrival:'2025-11-29T12:00:00+08:00'});
  await act('advance',{minutes:1440});await act('advance',{minutes:180});d=await view();assert.equal(d.clock.clock_at,'2025-11-29T12:00:00+08:00');
  const pv=d.tasks.find(t=>t.id==='pv_intraday_reference');assert.equal(pv.points.length,96);assert.equal(pv.new_points,1);assert.equal(pv.points.find(p=>p.slot===40).actual,0);assert(pv.points.filter(p=>p.slot>=44).every(p=>p.actual===null));checks.push('arrived_override_preserved_zero_and_limited_intraday_window');
  const snapshot=await api('/api/v1/replay/sessions/'+sid+'/inputs?task=pv_intraday_reference&slot=48');assert.equal(snapshot.features.length,16);assert(snapshot.features.every(f=>typeof f.name==='string'));checks.push('saved_actual_input_features_are_accessible');
  await page.reload();await page.getByText('日内跟踪 · 目标日 2025-11-29',{exact:false}).waitFor();await page.screenshot({path:dir+'/日内输入更新.png',fullPage:true});
  await page.getByRole('button',{name:'核对本点模型输入',exact:true}).click();await page.getByRole('dialog',{name:'本会话实际模型输入',exact:true}).waitFor();await page.getByRole('button',{name:'关闭弹窗',exact:true}).click();
  await page.getByRole('button',{name:'到达与注入记录',exact:true}).click();await page.screenshot({path:dir+'/到达事件.png',fullPage:true});
  const plan=await act('plan');assert(plan.version_id);const detail=await api('/api/v1/replay/sessions/'+sid+'/plans/'+plan.version_id);const point=detail.candidates[0].advice.find(a=>a.task_id==='pv_day_ahead_reference');
  const changed=await act('revise',{version_id:plan.version_id,changes:[{point_id:point.point_id,reference_value:point.prediction+1,reason:'隔离回放核对人工参考，不覆盖模型'}]});const archive=await act('archive',{version_id:changed.version_id,candidate_id:changed.candidate_id});
  await act('advance',{minutes:1440});d=await view();assert.equal(d.clock.state,'finished');const review=await act('review',{archive_id:archive.archive_id});await act('confirm_review',{review_id:review.review_id,case_kind:'uncertain',text:'本次回放只证明共同样本比较，不能推断普遍收益。',conditions:'同来源同任务与明确模拟输入范围'});
  const reviewed=await api('/api/v1/replay/sessions/'+sid+'/plans/'+changed.version_id);assert(reviewed.reviews[0].points.some(p=>p.actual!==null));assert.equal(reviewed.reviews[0].cases.length,1);checks.push('real_model_plan_edit_archive_released_actual_review_confirm');
  const child=await act('next_day');assert(child.session_id);const parent=sid;sid=child.session_id;await act('run');const next=await view();assert.equal(next.session.target_day,'2025-11-30');const retro=await act('plan',{knowledge_mode:'retrospective_learning'});const nextPlan=await api('/api/v1/replay/sessions/'+sid+'/plans/'+retro.version_id);assert(nextPlan.experience_retrievals.some(x=>x.disposition==='used'||x.disposition==='excluded'));checks.push('next_target_is_new_session_confirmed_case_retained_with_selection_status');
  await page.evaluate(id=>sessionStorage.setItem('cecep-replay-session',id),sid);await page.reload();await page.getByRole('button',{name:'方案与复盘',exact:true}).click();await page.getByRole('heading',{name:'本会话方案与复盘',exact:true}).waitFor();await page.screenshot({path:dir+'/方案与复盘.png',fullPage:true});
  // Playback is server-owned and continues when the page is not sending steps.
  await act('play',{speed:15});const before=(await view()).clock.clock_at;await new Promise(r=>setTimeout(r,2200));await act('pause');const after=(await view()).clock.clock_at;assert(after>before);checks.push('persistent_playback_advances_without_client_step_requests');
  for(const width of [1920,375]){await page.setViewportSize({width,height:width===375?844:1080});await page.getByRole('button',{name:'输入与预测',exact:true}).click();assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false,'overflow '+width);await page.screenshot({path:dir+'/输入预测-'+width+'.png',fullPage:true});}
  const futureDate=catalog.dates.at(-1);assert.equal(futureDate,'2026-01-15');const future=await api('/api/v1/replay/sessions',{day:futureDate,seed:17,key:crypto.randomBytes(16).toString('hex')});const futureState=await api('/api/v1/replay/sessions/'+future.id);assert.equal(futureState.tasks.filter(t=>!t.intraday&&t.points.length===t.expected).length,4);assert(futureState.tasks.every(t=>t.points.every(p=>p.actual===null)));checks.push('future_target_without_source_actuals_has_real_day_ahead_grid');
  assert.deepEqual(errors,[]);fs.writeFileSync(dir+'/receipt.json',JSON.stringify({status:'passed',checks,errors,sessions:[parent,sid],environment:'isolated_server_product',productionActions:false},null,2));console.log(JSON.stringify({status:'passed',checks}));
 }catch(e){await page.screenshot({path:dir+'/失败.png',fullPage:true});fs.writeFileSync(dir+'/failure.json',JSON.stringify({message:e.message,checks,errors},null,2));throw e;}finally{await ctx.close();await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
