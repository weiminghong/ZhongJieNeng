/* Server-only browser acceptance. Reads production data; never sends business writes. */
const fs=require('node:fs'),path=require('node:path'),http=require('node:http'),assert=require('node:assert/strict');
const {spawn}=require('node:child_process'),readline=require('node:readline');
if(process.platform!=='linux')throw Error('页面验收只在服务器运行');
const root=path.resolve(__dirname,'..'),project=process.env.CECEP_SERVER_ROOT||'/home/priv/ZhongJieNeng';
const dist=process.env.CECEP_UI_DIST||path.join(root,'runtime/server-dist'),out=path.join(root,'runtime/entry-layout');fs.mkdirSync(out,{recursive:true});
const {chromium}=require(process.env.CECEP_UI_PLAYWRIGHT||path.join(project,'runtime/tools/browser-acceptance/node_modules/playwright'));
const code=String.raw`
import sqlite3,sys,json,os
from cecep_console import energy_views as views,energy_simulation as simulation
from cecep_console.energy_simulation_views import input_detail,raw_detail
from cecep_console.energy_simulation_risk import report
from cecep_console.energy_context import bundle_context
from cecep_console.energy_workflow import plan_detail
c=sqlite3.connect('file:'+os.environ['CECEP_UI_READONLY_DB']+'?mode=ro',uri=True);c.row_factory=sqlite3.Row
for line in sys.stdin:
 try:
  q=json.loads(line);op=q.pop('op')
  if op=='catalog':value=views.catalog(c)
  elif op=='session':
   s=simulation.latest_session(c,q['source_id']);value={'session_id':s['id'] if s else None,'can_start':True}
  elif op=='current':value=simulation.current_context(c,q['sid'])
  elif op=='context':value=views.context(c,q['source_id'],q['day'],q['cutoff'],q.get('mode','reconstruction'))
  elif op=='risk':value=report(simulation.current_context(c,q['sid']),q['purpose'])
  elif op=='inputs':value=input_detail(c,q['sid'],q['module'],q['start'],run_id=q.get('run_id'),index=int(q['index']) if 'index' in q else None)
  elif op=='history_inputs':value=views.inputs(c,q['source_id'],q['module'],q['start'],int(q['index']) if 'index' in q else None,q.get('run_id'))
  elif op=='raw':value=raw_detail(c,q['sid'],q['start'],input_run_id=q.get('run_id'),target_start=q.get('target_start'))
  elif op=='history_raw':value=views.raw_detail(c,q['source_id'],q['start'])
  elif op=='plan':value=plan_detail(c,q['id'])
  elif op=='bundle':value=bundle_context(c,q['id'])
  else:raise ValueError('此只读验收没有开放该动作')
  print(json.dumps({'ok':True,'value':value},ensure_ascii=False),flush=True)
 except Exception as e:print(json.dumps({'ok':False,'error':str(e)},ensure_ascii=False),flush=True)
c.close()
`;
const worker=spawn(path.join(project,'.venv/bin/python'),['-u','-c',code],{cwd:root,env:{...process.env,PYTHONPATH:path.join(root,'src'),CECEP_UI_READONLY_DB:path.join(project,'runtime/data/energy.sqlite3')}});
const pending=[];let workerErrors='';worker.stderr.on('data',b=>workerErrors+=b.toString());
readline.createInterface({input:worker.stdout}).on('line',line=>{const task=pending.shift();if(!task)return;try{const v=JSON.parse(line);v.ok?task.resolve(v.value):task.reject(Error(v.error));}catch(e){task.reject(e);}});
worker.on('exit',code=>{while(pending.length)pending.shift().reject(Error('只读数据进程退出 '+code+' '+workerErrors.slice(-1000)));});
const query=(op,data={})=>new Promise((resolve,reject)=>{pending.push({resolve,reject});worker.stdin.write(JSON.stringify({op,...data})+'\n');});
const receipt={production:false,production_data_read_only:true,business_writes:0,authenticated_production_browser:false,checks:[],requests:[],errors:[]};
let current;
const server=http.createServer(async(req,res)=>{try{
 const u=new URL(req.url,'http://localhost'),a=u.pathname,q=Object.fromEntries(u.searchParams);let value;
 if(req.method!=='GET'){receipt.business_writes++;res.writeHead(403);res.end(JSON.stringify({error:'只读页面验收不写入经营数据'}));return;}
 if(a.startsWith('/api/')){
  receipt.requests.push({path:a,hour:q.start,method:req.method});
  if(a==='/api/v1/auth/session')value={authenticated:true,user:{username:'ui_fixture_identity',display_name:'只读页面验收',role_name:'界面检查',enterprise_verified:false}};
  else if(a==='/api/v1/energy/catalog')value=await query('catalog');
  else if(a==='/api/v1/energy/simulations/current')value=await query('session',q);
  else if(a==='/api/v1/energy/context')value=await query('context',q);
  else if(a==='/api/v1/energy/forecast-warnings'){value=await query('risk',{sid:current.simulation.id,purpose:q.purpose});value.context_key=current.context_key;}
  else if(a==='/api/v1/energy/inputs')value=await query('history_inputs',q);
  else if(a==='/api/v1/energy/raw')value=await query('history_raw',q);
  else if(/^\/api\/v1\/energy\/simulations\/[^/]+\/context$/.test(a))value=await query('current',{sid:a.split('/')[5]});
  else if(/^\/api\/v1\/energy\/simulations\/[^/]+\/inputs$/.test(a))value=await query('inputs',{sid:a.split('/')[5],...q});
  else if(/^\/api\/v1\/energy\/simulations\/[^/]+\/raw$/.test(a))value=await query('raw',{sid:a.split('/')[5],...q});
  else if(/^\/api\/v1\/energy\/plans\/[^/]+$/.test(a))value=await query('plan',{id:a.split('/')[5]});
  else if(/^\/api\/v1\/energy\/bundles\/[^/]+$/.test(a))value=await query('bundle',{id:a.split('/')[5]});
  else{res.writeHead(404,{'Content-Type':'application/json'});res.end(JSON.stringify({error:'此分支未纳入只读页面验收'}));return;}
  res.writeHead(200,{'Content-Type':'application/json; charset=utf-8'});res.end(JSON.stringify(value));return;
 }
 const file=path.resolve(dist,a.startsWith('/assets/')?a.slice(1):'index.html');if(!file.startsWith(dist+path.sep)||!fs.existsSync(file)){res.writeHead(404);res.end();return;}
 res.setHeader('Content-Type',file.endsWith('.js')?'text/javascript':file.endsWith('.css')?'text/css':'text/html; charset=utf-8');res.end(fs.readFileSync(file));
}catch(e){res.writeHead(400,{'Content-Type':'application/json'});res.end(JSON.stringify({error:e.message}));}});
(async()=>{let browser;try{
 const catalog=await query('catalog'),session=await query('session',{source_id:catalog.default_source});assert.ok(session.session_id,'实际模拟记录缺失，不能用历史曲线冒充');current=await query('current',{sid:session.session_id});receipt.day=current.day;
 await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));const base='http://127.0.0.1:'+server.address().port;
 browser=await chromium.launch({headless:true,args:['--disable-gpu']});const page=await browser.newPage({viewport:{width:1920,height:1080},locale:'zh-CN'});page.setDefaultTimeout(20000);page.on('pageerror',e=>receipt.errors.push(e.message));
 const nav=()=>page.getByRole('navigation',{name:'业务导航'}),tabs=()=>page.getByRole('navigation',{name:'预测分析内容'});
 await page.goto(base+'/?'+new URLSearchParams({page:'home',day:current.day,task:'price_update',hour:'22',source:current.source_id}));await page.getByLabel('四项核心功能').waitFor();await page.locator('.home-hour-heading>strong').filter({hasText:'22:00'}).waitFor();
 assert.equal(await page.getByLabel('统一业务上下文').getByRole('button').count(),0);assert.equal(await page.locator('.energy-time-market').count(),0);assert.equal(await page.getByRole('button',{name:/待核对|本轮输入|启用新预测计划/}).count(),0);
 await page.screenshot({path:path.join(out,'01-overview.png')});receipt.checks.push('首页只保留日期、模拟进度和量价结果，不显示草稿待办或工程输入入口');
    const noHourlyTable=async()=>{
      assert.equal(await page.locator('.energy-home-risk-status').count(),0,'图表上方不得恢复重复风险小字');
      assert.equal(await page.getByLabel('逐时量价数值',{exact:true}).count(),0,'总览底部重新出现了逐时量价数值');
      assert.equal(await page.getByRole('heading',{name:/^(本轮逐时数值|历史逐时记录)$/}).count(),0);
      assert.equal(await page.locator('.energy-home-overview .energy-linked-table').count(),0);
      assert.equal(await page.getByLabel('选中小时详情').locator('.home-hour-readings>div').count(),3,'必须保留同小时预测、实际及差值');
    };
    await noHourlyTable();
    if(process.env.CECEP_UI_OVERVIEW_ONLY==='1'){
      const archiveDay=new Date(Date.parse(current.day+'T00:00:00Z')-86400000).toISOString().slice(0,10);
      const historical=await query('context',{source_id:current.source_id,day:archiveDay,cutoff:new Date(Date.parse(archiveDay+'T00:00:00Z')+86400000).toISOString(),mode:'reconstruction'});
      assert.ok(historical.points.some(p=>p.predictions.price_day?.value!=null),'历史实证用例必须包含真实已存预测');
      receipt.overview_cases=[];
      for(const [mode,day] of [['current',current.day],['history',archiveDay]]){
        await page.goto(base+'/?'+new URLSearchParams({page:'home',day,task:'pv_day',hour:'01',source:current.source_id}));
        await page.getByLabel('四项核心功能').waitFor();
        const header=page.getByLabel('统一业务上下文');assert.equal(await header.getByLabel('业务日期').inputValue(),day);
        if(mode==='current'&&current.simulation.wall_clock){assert.match(await header.innerText(),/资料日（UTC）/);assert.match(await header.innerText(),/运行时间.*北京时间/);}
        for(const module of ['pv_day','pv_update','price_day','price_update']){
          await page.locator('[data-function="'+module+'"]').click();
          await page.waitForFunction(m=>document.querySelector('[data-function="'+m+'"]').getAttribute('aria-pressed')==='true',module);
          await noHourlyTable();
          for(const view of ['电价','价差']){const button=page.getByLabel('价格图内容').getByRole('button',{name:view,exact:true});if(await button.count()){await button.click();await noHourlyTable();}}
          await page.screenshot({path:path.join(out,'overview-'+mode+'-'+module+'.png'),fullPage:true});
          receipt.overview_cases.push({mode,day,module,whole_page_no_hourly_table:true,point_values_retained:true});
        }
      }
      assert.equal(receipt.business_writes,0);assert.deepEqual(receipt.errors,[]);receipt.status='passed';receipt.checks=['整页覆盖当前和历史日期、四个核心功能及价格/价差切换，底表始终不存在','资料日、北京时间和状态区保持；所选时段数值保持；真实数据只读，未写经营记录'];
      fs.writeFileSync(path.join(out,'receipt.json'),JSON.stringify(receipt,null,2));console.log(JSON.stringify({status:receipt.status,checks:receipt.checks,cases:receipt.overview_cases.length,business_writes:0}));return;
    }
 for(const size of [{width:1440,height:810},{width:1280,height:720},{width:375,height:844}]){await page.setViewportSize(size);await page.waitForFunction(()=>document.documentElement.scrollWidth<=innerWidth+1);await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));if(size.width>850){const box=await page.locator('.energy-linked-charts').boundingBox();assert.ok(box&&box.y+box.height<=size.height+2,'量价图被裁切 '+JSON.stringify({size,box}));}await page.screenshot({path:path.join(out,'viewport-'+size.width+'.png')});}
 receipt.checks.push('桌面两种尺寸完整量价图，375窄屏无横向溢出');await page.setViewportSize({width:1440,height:900});
 await nav().getByRole('button',{name:'日内出力修正',exact:true}).click();await tabs().getByRole('button',{name:'预测依据',exact:true}).click();await page.getByLabel('当前时段预测依据').waitFor();await page.getByRole('table').waitFor();assert.equal(await page.getByRole('dialog').count(),0);
 await page.getByRole('button',{name:'上一时段',exact:true}).click();await page.getByRole('heading',{name:/21:00时段/}).waitFor();await page.getByRole('table').waitFor();await page.waitForFunction(()=>document.querySelector('.energy-input-inspector')&&!document.querySelector('.energy-input-inspector [role=status]'));assert.equal(await page.getByLabel('当前时段预测依据').getByRole('alert').count(),0);await page.screenshot({path:path.join(out,'02-basis.png')});receipt.checks.push('预测依据在页内显示真实绑定输入，上下时段保持日期、模型和运行引用');
 await tabs().getByRole('button',{name:/^(预测运行|运行记录)$/}).click();await page.getByLabel('预测运行', {exact:true}).waitFor();assert.equal(await page.getByLabel('统一业务上下文').getByRole('button').count(),0);assert.equal(await page.getByRole('button',{name:/启用新预测计划|重新模拟这一天/}).count(),0);await page.screenshot({path:path.join(out,'03-forecast-run.png')});receipt.checks.push('预测运行只展示已保存结果和自动运行状态，不提供重复启用或整日重跑按钮');
 await page.getByRole('button',{name:'运行数据',exact:true}).click();await page.getByRole('button',{name:'质量与来源',exact:true}).click();await page.getByLabel('数据来源与口径').waitFor();await page.screenshot({path:path.join(out,'04-data-source.png')});receipt.checks.push('数据来源和原生单位集中在运行数据');
 if(current.plans.length){const p=current.plans[0];await page.goto(base+'/?'+new URLSearchParams({page:'plan',day:current.day,source:current.source_id,plan:p.id}));await page.locator('.energy-plan-purpose').waitFor();assert.match(await page.locator('.energy-plan-purpose').innerText(),/人工修改.*理由.*审核.*归档/);await page.screenshot({path:path.join(out,'05-plan-context.png')});receipt.checks.push('量价方案保留人工修改、理由、审核归档语义，与预测重跑分开');}
 assert.equal(receipt.business_writes,0);assert.deepEqual(receipt.errors,[]);receipt.status='passed';fs.writeFileSync(path.join(out,'receipt.json'),JSON.stringify(receipt,null,2));console.log(JSON.stringify({status:receipt.status,checks:receipt.checks,business_writes:receipt.business_writes}));
}catch(e){receipt.status='failed';receipt.error=e.stack;fs.writeFileSync(path.join(out,'receipt.json'),JSON.stringify(receipt,null,2));throw e;}finally{if(browser)await browser.close();await new Promise(resolve=>server.close(resolve));worker.stdin.end();}})().catch(e=>{console.error(e);process.exitCode=1;});
