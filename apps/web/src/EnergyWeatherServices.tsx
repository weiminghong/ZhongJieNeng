import {useEffect,useRef,useState} from 'react';
import {fmt,operationKey,request,useResource} from './api';
import {businessError} from './presentation';
import BusinessSelect from './BusinessSelect';
import EnergyDialog from './EnergyDialog';
import {EnergyLine} from './EnergyCharts';
import {Pages} from './EnergyDetail';
import type {EContext} from './energyTypes';
import './styles/energy-weather-services.css';

export type EnergyWeatherServicesProps={ctx:EContext;selected:string;openRaw?:(field:string,start:string)=>void;changed?:()=>void};
type Task='short_term'|'nowcast';
type Product={id:string;source_id:string;kind:string;name?:string;quantity:string;unit:string;field_key:string;object_id:string;spatial_key:string;issued_at?:string;available_at:string;valid_start:string;valid_end:string;interval_minutes:number;source_mode:string;historical_reconstruction?:boolean};
type Qualified={product:Product;qualification:{eligible:boolean;reasons:string[];name:string}};
type Adapter={key:string;version:string;name?:string;task:Task;interval_minutes:number;unit:string};
type Catalog={source_id:string;products:Qualified[];historical_background:{key:string;name:string;unit:string;role:string}[];adapters:Adapter[];capabilities:Record<string,{state:string;reasons?:string[];reason?:string}>};
type Row={start:string;end:string;value:number|null;state:string};
type Sample={start:string;end:string;state:string;states:string[];background:number|null;corrected:number|null;observed:number|null};
type Receipt={receipt_id:string;operation:'prepare'|'execute'|'evaluate';state:string;source_ids:string[];source_mode:string;start?:string;end?:string;cutoff?:string;observed_until?:string;task?:Task;preparation_id?:string;blockers:string[];rows?:Row[];product?:Product;series?:{product:Product;rows:Row[]}[];samples?:Sample[];metrics?:{count:number;expected_count:number;unit:string;background_rmse:number;corrected_rmse:number;relative_reduction:number|null;relative_reduction_reason?:string|null}|null};
type Session={authenticated:boolean;user:{username:string;role_name:string;enterprise_verified:boolean}|null};
type NativeReport={source_id:string;unit:string;field:string;target_grid:{day:string;timezone:string;count:number;elapsed_hours:number;interval_minutes:number};data:{expected_count:number;received_count:number;matched_count:number;complete:boolean;issues:{code:string}[]};model:{eligible:boolean;native_interval_minutes:number|null;problems:string[]}|null;native_96_data_ready:boolean;native_96_model_ready:boolean};
const API='/api/v1/energy/weather-services';
const taskName:Record<Task,string>={short_term:'短期气象订正',nowcast:'短临气象预测'};
const productNames:Record<string,string>={nwp_background:'原始数值预报',corrected_forecast:'订正预报',nowcast:'短临预报',station_observation:'场站实测',reanalysis:'历史再分析',cloud_image:'云图资料'};
const quantityNames:Record<string,string>={global_horizontal_irradiance:'水平总辐照度',shortwave_radiation:'水平总辐射',temperature:'气温',temperature_2m:'两米气温',cloud_cover:'总云量',wind_speed:'风速',wind_speed_10m:'十米风速',relative_humidity:'相对湿度'};
const stateNames:Record<string,string>={ready:'条件已核对，等待执行',blocked:'条件未满足',succeeded:'结果已保存',failed:'执行未完成'};
const sampleNames:Record<string,string>={ready:'可用',matched:'已配对',unmatched:'未配齐',missing:'缺测',invalid_number:'数值无效',quality_rejected:'质量未通过',not_available:'截止时尚未到达',forecast_late:'预报晚于目标到达',issue_mismatch:'起报时次不符',issue_unproven:'起报依据缺失',arrival_unproven:'到达记录缺失',native_interval_mismatch:'原生粒度不符',invalid_availability:'时间依据无效'};
const when=(v?:string)=>v&&Number.isFinite(Date.parse(v))?new Date(v).toISOString().slice(0,16).replace('T',' ')+' UTC':'未登记';
const same=(a:string,b:string)=>Number.isFinite(Date.parse(a))&&Date.parse(a)===Date.parse(b);
const label=(p:Product)=>p.name||`${quantityNames[p.quantity]||'气象要素'} · ${productNames[p.kind]||'待核验产品'} · 起报 ${when(p.issued_at)}`;
function load(key:string){try{return sessionStorage.getItem(key)||'';}catch{return '';}}
function save(key:string,value:string){try{if(value)sessionStorage.setItem(key,value);else sessionStorage.removeItem(key);}catch{/* The server receipt remains authoritative. */}}

/** Authentication and source scope partition all requests and saved pointers. */
export default function EnergyWeatherServices(props:EnergyWeatherServicesProps){
 const session=useResource<Session>('/api/v1/auth/session',0,15000);
 const [expired,setExpired]=useState(false);
 useEffect(()=>{const stop=()=>setExpired(true);window.addEventListener('cecep-session-expired',stop);return()=>window.removeEventListener('cecep-session-expired',stop);},[]);
 if(expired||!session.data?.authenticated||!session.data.user)return <section className="energy-weather-services" aria-label="气象业务服务"><h2>气象背景与专业服务</h2><p role={session.error?'alert':'status'}>{session.error||(!session.loading?'请登录后核对本来源气象资料与执行权限。':'正在核对登录状态…')}</p></section>;
 const identity=JSON.stringify([session.data.user.username,session.data.user.role_name,session.data.user.enterprise_verified]);
 const scope=JSON.stringify([identity,props.ctx.source_id,props.ctx.day,props.ctx.cutoff,props.ctx.mode,props.ctx.context_key,props.selected]);
 return <WeatherPanel key={scope} {...props} identity={identity}/>;
}

function WeatherPanel({ctx,selected,openRaw,changed,identity}:EnergyWeatherServicesProps&{identity:string}){
 const read=useResource<Catalog>(API+'?'+new URLSearchParams({source_id:ctx.source_id}),0,15000);
 const data=read.data?.source_id===ctx.source_id?read.data:null;
 const point=ctx.points.find(p=>same(p.start,selected));
 const pointer='cecep-weather-result:'+JSON.stringify([identity,ctx.source_id,ctx.day,ctx.mode,selected]);
 const [task,setTask]=useState<Task>('short_term'),[background,setBackground]=useState(''),[adapter,setAdapter]=useState(''),[inputObservation,setInputObservation]=useState(''),[correction,setCorrection]=useState(''),[truth,setTruth]=useState('');
 const [tab,setTab]=useState<'service'|'evaluation'>('service'),[preparation,setPreparation]=useState<Receipt|null>(null),[result,setResult]=useState<Receipt|null>(null),[evaluation,setEvaluation]=useState<Receipt|null>(null),[resultId,setResultId]=useState(()=>load(pointer));
 const [detail,setDetail]=useState<Qualified|Receipt|NativeReport|null>(null),[busy,setBusy]=useState(false),[error,setError]=useState(''),[message,setMessage]=useState('');
 const alive=useRef(true),working=useRef(false),keys=useRef(new Map<string,string>());
 useEffect(()=>{alive.current=true;return()=>{alive.current=false;};},[]);
 const saved=useResource<Receipt>(resultId?API+'/receipts/'+encodeURIComponent(resultId):null);
 const restored=saved.data?.operation==='execute'&&saved.data.state==='succeeded'&&saved.data.product?.source_id===ctx.source_id&&point&&same(saved.data.product.valid_start,point.start)&&same(saved.data.product.valid_end,point.end)?saved.data:null;
 const output=result?.state==='succeeded'?result:restored;
 const products=data?.products||[],backgrounds=products.filter(p=>p.product.kind==='nwp_background'),observations=products.filter(p=>p.product.kind==='station_observation'),corrections=products.filter(p=>p.product.kind===(task==='nowcast'?'nowcast':'corrected_forecast'));
 const adapters=data?.adapters.filter(a=>a.task===task)||[];
 const bg=backgrounds.find(x=>x.product.id===background),obs=observations.find(x=>x.product.id===inputObservation),pickedAdapter=adapters.find(x=>x.key===adapter),pickedTruth=observations.find(x=>x.product.id===truth);
 const corrected=correction==='saved-output'?output:corrections.find(x=>x.product.id===correction);
 const resultKind=output?.product?.kind;
 const correctOutput=!!output?.product&&resultKind===(task==='nowcast'?'nowcast':'corrected_forecast');
 const fieldNames=new Map(data?.historical_background.map(f=>[f.key,f.name])||[]);
 const radiation=data?.historical_background.find(f=>f.key==='shortwave_radiation');
 const invalidate=()=>{setPreparation(null);setEvaluation(null);setError('');setMessage('');};
 async function command(path:string,payload:unknown,done:(r:Receipt)=>void){
  if(working.current)return;working.current=true;setBusy(true);setError('');setMessage('');
  const slot='cecep-weather-operation:'+JSON.stringify([identity,ctx.source_id,ctx.day,ctx.cutoff,ctx.mode,selected,path,payload]);
  try{
   const key=keys.current.get(slot)||load(slot)||operationKey();keys.current.set(slot,key);save(slot,key);
   const value=await request<Receipt>(path,{key,payload});
   if(alive.current){done(value);setMessage(stateNames[value.state]||'本次核对已保存');keys.current.delete(slot);save(slot,'');changed?.();}
  }catch(e){if(alive.current)setError(businessError(e)+' 本次未认定成功；相同内容再次提交会沿用原操作标记。');}
  finally{working.current=false;if(alive.current)setBusy(false);}
 }
 const ref=(p:Product)=>({source_id:p.source_id,product_id:p.id});
 async function nativePreflight(){
  if(!radiation||working.current)return;working.current=true;setBusy(true);setError('');
  try{const report=await request<NativeReport>('/api/v1/energy/native-grid/preflight',{source_id:ctx.source_id,day:ctx.day,timezone:'UTC',interval_minutes:15,field:radiation.key,expected_unit:radiation.unit,cutoff:ctx.cutoff});if(alive.current&&report.source_id===ctx.source_id)setDetail(report);}
  catch(e){if(alive.current)setError(businessError(e)+' 本次未生成任何新资料或预测。');}
  finally{working.current=false;if(alive.current)setBusy(false);}
 }
 const prepare=()=>{if(!point||!bg||!pickedAdapter)return;void command(API+'/prepare',{task,adapter_key:pickedAdapter.key,products:[ref(bg.product),...(obs?[ref(obs.product)]:[])],cutoff:ctx.cutoff,start:point.start,end:point.end},r=>setPreparation(r));};
 const execute=()=>{if(!preparation)return;void command(API+'/execute',{preparation_id:preparation.receipt_id},r=>{setResult(r);setEvaluation(null);if(r.state==='succeeded'){setResultId(r.receipt_id);save(pointer,r.receipt_id);}});};
 const evaluate=()=>{if(!point||!bg||!pickedTruth||!corrected)return;const correctedRef=correction==='saved-output'?{receipt_id:output!.receipt_id}:ref((corrected as Qualified).product);void command(API+'/evaluate',{task,background:ref(bg.product),corrected:correctedRef,observation:ref(pickedTruth.product),start:point.start,end:point.end,observed_until:ctx.cutoff},r=>setEvaluation(r));};
 const canPrepare=!!point&&!!bg?.qualification.eligible&&!!pickedAdapter&&(!inputObservation||!!obs?.qualification.eligible)&&!busy;
 const canEvaluate=!!point&&!!bg?.qualification.eligible&&!!pickedTruth?.qualification.eligible&&!!corrected&&!busy&&(correction==='saved-output'?correctOutput:(corrected as Qualified).qualification.eligible);
 const showRaw=(field:string,start:string)=>{setDetail(null);openRaw?.(field,start);};
 return <section className="energy-weather-services" aria-label="气象业务服务">
  <header className="weather-heading"><div><h2>气象背景与专业服务</h2><p>{ctx.source_name} · {ctx.day} · {point?`${point.start.slice(11,16)}—${point.end.slice(11,16)} UTC`:'尚未选择有效时段'} · 信息截止 {when(ctx.cutoff)}</p></div><span className="weather-scope">{ctx.mode==='strict'?'按截止核验':'历史研究'}</span></header>
  {(read.error||saved.error||error)&&<p className="weather-error" role="alert">{error||read.error||saved.error}</p>}
  {message&&<p className="weather-message" role="status">{message}</p>}
  {read.loading&&!data?<p role="status">正在核对当前来源的天气角色和专业服务…</p>:data&&<>
   <section className="weather-background" aria-label="已有历史气象背景"><header><h3>已有历史天气</h3><span>{data.historical_background.length}项背景字段</span></header>
    {data.historical_background.length?<><p>历史再分析用于回看和原型输入说明，不能作为当时发布的预报或场站实测。</p><dl>{data.historical_background.map(f=>{const v=point?.values[f.key];return <div key={f.key}><dt>{f.name}</dt><dd>{typeof v==='number'?<>{fmt(v)} <small>{f.unit}</small></>:<span className="weather-muted">当前范围无可见值</span>}</dd>{openRaw&&<button type="button" className="weather-link" disabled={!point||busy} onClick={()=>point&&showRaw(f.key,point.start)} aria-label={'核对'+f.name+'原值'}>核对原值</button>}</div>;})}</dl>{radiation&&<div className="weather-native-entry"><span>原生粒度单独核验；小时资料不会扩成季度预测。</span><button type="button" className="weather-link" disabled={busy} onClick={()=>void nativePreflight()}>核对总辐射的15分钟资料资格</button></div>}</>:<p>此来源没有登记历史再分析字段；不从其他版本补入。</p>}
   </section>
   <nav className="energy-tabs" aria-label="气象操作"><button type="button" disabled={busy} aria-current={tab==='service'?'page':undefined} onClick={()=>setTab('service')}>准备与执行</button><button type="button" disabled={busy} aria-current={tab==='evaluation'?'page':undefined} onClick={()=>setTab('evaluation')}>同样本评价</button></nav>
   <div className="weather-task-choice" role="group" aria-label="气象业务任务">{(['short_term','nowcast'] as Task[]).map(t=><button type="button" key={t} disabled={busy} aria-pressed={task===t} onClick={()=>{setTask(t);setAdapter('');setCorrection('');invalidate();}}><b>{taskName[t]}</b><span>{t==='short_term'?'0—72小时':'15分钟—4小时'}</span></button>)}</div>
   {!point&&<p className="weather-error" role="alert">请先在当前业务日选择一个实际存在的区间；不会自动改选其他日期或复制小时资料。</p>}
   {tab==='service'?<>
    <h3>在当前区间核验可执行条件</h3>
    <div className="weather-readiness"><div><span>原始数值预报</span><strong>{backgrounds.length?`${backgrounds.filter(p=>p.qualification.eligible).length}个产品通过合同核验`:'尚无真实产品登记'}</strong></div><div><span>冻结气象适配器</span><strong>{adapters.length?`${adapters.length}个登记版本，仍须核验固定输入`:'尚未配置本任务适配器'}</strong></div><div><span>场站实测</span><strong>{observations.length?`${observations.length}个登记产品，资格分别核验`:'尚无合格场站实测产品登记'}</strong></div></div>
    {!backgrounds.length||!adapters.length?<p className="weather-empty">{!backgrounds.length?'当前来源缺带起报、发布到达和空间依据的原始数值预报。':''}{!adapters.length?'没有已登记的冻结适配器，暂不提供执行操作。':''}已有历史天气保留，不会代替缺项。</p>:<>
     <div className="weather-form"><label>原始背景预报<ProductSelect items={backgrounds} value={background} disabled={busy} change={v=>{setBackground(v);invalidate();}} title="选择原始背景预报"/></label><label>已登记适配版本<BusinessSelect aria-label="选择气象适配版本" value={adapter} disabled={busy} onChange={e=>{setAdapter(e.target.value);invalidate();}}><option value="">选择一个明确版本</option>{adapters.map((a,i)=><option key={a.key} value={a.key}>{a.name||`${taskName[a.task]} · 版本${i+1}`} · 原生{a.interval_minutes}分钟 · {a.unit}</option>)}</BusinessSelect></label><label>补充观测输入（按适配器需要）<ProductSelect items={observations} value={inputObservation} disabled={busy} change={v=>{setInputObservation(v);invalidate();}} title="选择补充观测输入" optional/></label></div>
     <ProductStatus item={bg} show={()=>bg&&setDetail(bg)}/>{obs&&<ProductStatus item={obs} show={()=>setDetail(obs)}/>}<p className="weather-muted">目标窗口固定为主页面选中的原生区间。补充观测仅使用其登记历史窗口，并逐项核验信息截止；不会插值或补齐未来观测。</p>
     <div className="weather-actions"><button type="button" className="primary-button" disabled={!canPrepare} onClick={prepare}>{busy?'正在处理…':'核验并保存固定输入'}</button>{preparation?.state==='ready'&&<button type="button" className="primary-button" disabled={busy} onClick={execute}>执行本次固定气象任务</button>}</div>
    </>}
    {preparation&&<ReceiptStatus receipt={preparation} detail={()=>setDetail(preparation)}/>}
    {result&&result.state!=='succeeded'&&<ReceiptStatus receipt={result} detail={()=>setDetail(result)}/>}
    {output&&<><ReceiptStatus receipt={output} detail={()=>setDetail(output)}/>{output.state==='succeeded'&&<div className="weather-result-next"><span>{output.product?.historical_reconstruction?'此结果为事后复算，真实生成时间晚于目标；不能作为事前效果。':'已保存真实调用结果；评价还需同批次背景和合格实测。'}</span><button type="button" disabled={busy||!correctOutput} onClick={()=>{setCorrection('saved-output');setTab('evaluation');setEvaluation(null);}}>用此结果核对同样本</button></div>}</>}
   </>:<>
    <h3>固定背景、订正与实测，使用同一批样本</h3><p className="weather-muted">检验期为当前选中区间，实绩截至 {when(ctx.cutoff)}。必须同起报、同空间、同要素、同单位与原生粒度；缺样本不计算提升。</p>
    {!backgrounds.length||(!corrections.length&&!correctOutput)||!observations.length?<p className="weather-empty">{!backgrounds.length?'缺原始数值预报。':''}{!corrections.length&&!correctOutput?'缺当前任务已保存的订正或短临结果。':''}{!observations.length?'缺A级辐射站实测及校准依据。':''}暂不能计算同样本效果，项目目标不作为已有效果。</p>:null}
    <div className="weather-form"><label>评价背景<ProductSelect items={backgrounds} value={background} disabled={busy} change={v=>{setBackground(v);setEvaluation(null);}} title="选择评价背景"/></label><label>订正或短临结果<BusinessSelect aria-label="选择订正或短临结果" value={correction} disabled={busy} onChange={e=>{setCorrection(e.target.value);setEvaluation(null);}}><option value="">选择已保存的具体结果</option>{correctOutput&&<option value="saved-output">本区间最近保存的调用结果{output?.product?.historical_reconstruction?'（事后复算）':''}</option>}{corrections.map(p=><option key={p.product.id} value={p.product.id}>{label(p.product)}</option>)}</BusinessSelect></label><label>实测真值<ProductSelect items={observations} value={truth} disabled={busy} change={v=>{setTruth(v);setEvaluation(null);}} title="选择实测真值"/></label></div>
    <ProductStatus item={bg} show={()=>bg&&setDetail(bg)}/><ProductStatus item={pickedTruth} show={()=>pickedTruth&&setDetail(pickedTruth)}/>
    <div className="weather-actions"><button type="button" className="primary-button" disabled={!canEvaluate} onClick={evaluate}>{busy?'正在配对…':'配对并保存评价回执'}</button></div>
    {evaluation&&<><ReceiptStatus receipt={evaluation} detail={()=>setDetail(evaluation)}/>{evaluation.metrics&&<div className="weather-metrics"><div><span>原背景RMSE</span><strong>{fmt(evaluation.metrics.background_rmse)} <small>{evaluation.metrics.unit}</small></strong></div><div><span>订正后RMSE</span><strong>{fmt(evaluation.metrics.corrected_rmse)} <small>{evaluation.metrics.unit}</small></strong></div><div><span>相对下降</span><strong>{evaluation.metrics.relative_reduction===null?'无定义':fmt(evaluation.metrics.relative_reduction*100)+'%'}</strong><small>{evaluation.metrics.relative_reduction_reason||`同样本 ${evaluation.metrics.count} / ${evaluation.metrics.expected_count}点；负数表示退化`}</small></div></div>}</>}
   </>}
   <footer className="weather-footnote">项目书中的短期3%、短临5%及空间0.6为待验证目标或约定。本区间软件回执不代表现场考核达标。</footer>
  </>}
  {detail&&<EnergyDialog title={'target_grid' in detail?'原生15分钟资料资格':'qualification' in detail?'气象产品与使用条件':'气象任务固定回执'} close={()=>setDetail(null)} wide>{'target_grid' in detail?<NativeDetail report={detail}/>:<WeatherDetail detail={detail} selected={selected} names={fieldNames} openRaw={openRaw?showRaw:undefined}/>}</EnergyDialog>}
 </section>;
}

function ProductSelect({items,value,disabled,change,title,optional=false}:{items:Qualified[];value:string;disabled:boolean;change:(value:string)=>void;title:string;optional?:boolean}){
 return <BusinessSelect aria-label={title} value={value} disabled={disabled||!items.length} onChange={e=>change(e.target.value)}><option value="">{optional?'本次不添加':items.length?'选择具体起报版本':'尚无已登记产品'}</option>{items.map(p=><option key={p.product.id} value={p.product.id}>{label(p.product)}{p.qualification.eligible?'':' · 待核验'}</option>)}</BusinessSelect>;
}
function ProductStatus({item,show}:{item:Qualified|undefined;show:()=>void}){
 if(!item)return null;return <div className="weather-product-status"><span>{productNames[item.product.kind]} · {item.qualification.eligible?'合同已核对，逐点可用性待检查':item.qualification.reasons.join('；')}</span><button type="button" className="weather-link" onClick={show}>查看产品条件</button></div>;
}
function NativeDetail({report:r}:{report:NativeReport}){
 const issues:Record<string,string>={unit_mismatch:'字段单位不一致',native_width_mismatch:'实际区间不是15分钟',not_target_interval:'原始区间边界与季度目标不符',missing_or_nonfinite_value:'原值缺失或无效',duplicate:'原始区间重复',out_of_order:'原始区间时序异常',cross_source:'存在跨来源区间',invalid_time:'原始时间无效',source_native_interval_mismatch:'来源登记粒度不是15分钟'};
 const messages=[...new Set(r.data.issues.map(i=>issues[i.code]||'存在需要核对的原始区间问题'))];
 return <div className="weather-detail"><p>{r.target_grid.day} · UTC业务日 · {r.target_grid.elapsed_hours}小时。下列目标区间只是检查标尺，不是新生成的观测或预测。</p><dl><div><dt>目标资料网格</dt><dd>{r.target_grid.count}个15分钟区间</dd></div><div><dt>收到的原生区间</dt><dd>{r.data.received_count}个；精确匹配 {r.data.matched_count}个</dd></div><div><dt>原生季度资料</dt><dd>{r.native_96_data_ready?'本字段的原生季度资料完整':'尚不具备完整的原生季度资料'}</dd></div><div><dt>原生季度模型</dt><dd>{r.model?(r.native_96_model_ready?'已登记模型的粒度与窗口通过预检，执行仍须另行准入':'所选模型未通过原生季度资格'):'本次只核对背景资料，未选择或验证季度气象模型'}</dd></div></dl>{messages.length>0&&<ul>{messages.map(m=><li key={m}>{m}</li>)}</ul>}<p className="weather-muted">本次只读检查原生区间与原值完整性，不证明信息截止可用性，不执行模型、不插值、不复制小时值，也不表示已有96点预测。</p></div>;
}
function ReceiptStatus({receipt,detail}:{receipt:Receipt;detail:()=>void}){
 return <section className="weather-receipt" aria-label="气象任务回执"><header><div><h4>{receipt.operation==='prepare'?'固定输入核验':receipt.operation==='execute'?'气象调用结果':'共同样本评价'}</h4><span>{stateNames[receipt.state]||'状态待核对'}{receipt.source_mode==='synthetic'?' · 软件夹具资料':''}</span></div><button type="button" className="weather-link" onClick={detail}>查看固定明细</button></header>{receipt.blockers.length>0&&<ul>{receipt.blockers.map((b,i)=><li key={i}>{b}</li>)}</ul>}</section>;
}
function WeatherDetail({detail,selected,names,openRaw}:{detail:Qualified|Receipt;selected:string;names:Map<string,string>;openRaw?:((field:string,start:string)=>void)}){
 const [page,setPage]=useState(0);
 if('qualification' in detail){const p=detail.product;return <div className="weather-detail"><h3>{quantityNames[p.quantity]||'气象要素'} · {productNames[p.kind]||'气象产品'}</h3><dl><div><dt>起报时间</dt><dd>{when(p.issued_at)}</dd></div><div><dt>产品到达</dt><dd>{when(p.available_at)}</dd></div><div><dt>有效窗口</dt><dd>{when(p.valid_start)}—{when(p.valid_end)}</dd></div><div><dt>原生时间粒度</dt><dd>{p.interval_minutes}分钟 · {p.unit}</dd></div><div><dt>对象与空间</dt><dd>已绑定来源登记的场站或对象及固定空间范围；不会跨站配对。</dd></div><div><dt>资料性质</dt><dd>{p.source_mode==='synthetic'?'显式软件测试资料':'已登记资料版本，仍须逐点核验'}</dd></div></dl>{detail.qualification.reasons.length>0&&<ul>{detail.qualification.reasons.map((r,i)=><li key={i}>{r}</li>)}</ul>}{openRaw&&<button type="button" onClick={()=>openRaw(p.field_key,selected)}>定位所选区间的{names.get(p.field_key)||'对应字段'}原值</button>}</div>;}
 const samples=detail.samples||[],rows=detail.rows||[];const plotted=samples.length?samples:rows.map(r=>({...r,background:null,corrected:r.value,observed:null,states:[r.state]}));
 const hasValues=plotted.some(p=>[p.background,p.corrected,p.observed].some(v=>typeof v==='number'&&Number.isFinite(v)));
 const sourceRows=detail.series?.flatMap(s=>s.rows.map(r=>({product:s.product,row:r})))||[];
 const count=plotted.length||sourceRows.length,pages=Math.max(1,Math.ceil(count/5)),current=Math.min(page,pages-1);
 return <div className="weather-detail"><p>{detail.source_mode==='synthetic'?'软件夹具回执；不是生产气象效果。':'固定版本回执，原输入与旧结果保留。'}{detail.cutoff?' 信息截止 '+when(detail.cutoff):''}{detail.observed_until?' 实绩截止 '+when(detail.observed_until):''}</p>
  {hasValues&&plotted.length>1&&<EnergyLine labels={plotted.map(r=>when(r.start))} lines={[{name:'原背景',values:plotted.map(r=>r.background),style:'reference'},{name:'订正 / 短临',values:plotted.map(r=>r.corrected),style:'model'},{name:'场站实测',values:plotted.map(r=>r.observed),style:'actual'}]} unit={detail.metrics?.unit||detail.product?.unit||''} selected={when(selected)} onPoint={i=>setPage(Math.floor(i/5))} height={250} label="固定同样本气象值对照"/>}
  {count?<><table><thead><tr><th>原生区间（UTC）</th>{samples.length?<><th>原背景</th><th>订正 / 短临</th><th>实测</th></>:<th>{sourceRows.length?'输入与原值':'保存结果'}</th>}<th>核验状态</th></tr></thead><tbody>{plotted.length?plotted.slice(current*5,current*5+5).map(r=><tr key={r.start}><td data-label="原生区间（UTC）">{r.start.slice(11,16)}—{r.end.slice(11,16)}</td>{samples.length?<><td data-label="原背景">{fmt(r.background)}</td><td data-label="订正 / 短临">{fmt(r.corrected)}</td><td data-label="实测">{fmt(r.observed)}</td></>:<td data-label="保存结果">{fmt(r.corrected)} {detail.product?.unit}</td>}<td data-label="核验状态">{r.states.map(s=>sampleNames[s]||'待核验').join(' / ')}</td></tr>):sourceRows.slice(current*5,current*5+5).map(({product:p,row:r},i)=><tr key={p.id+r.start+i}><td data-label="原生区间（UTC）">{when(r.start)}</td><td data-label="输入与原值">{quantityNames[p.quantity]||'气象输入'} · {fmt(r.value)} {p.unit}{openRaw&&<button type="button" className="weather-link" onClick={()=>openRaw(p.field_key,r.start)}>核对原值</button>}</td><td data-label="核验状态">{sampleNames[r.state]||'待核验'}</td></tr>)}</tbody></table><Pages page={current} pages={pages} total={count} set={setPage}/></>:<p>本回执没有合格数值结果；未补齐曲线。</p>}
  {!!detail.blockers.length&&<ul>{detail.blockers.map((b,i)=><li key={i}>{b}</li>)}</ul>}
 </div>;
}
