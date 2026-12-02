import BusinessTable from "./BusinessTable";
import BusinessSelect from "./BusinessSelect";
import {useEffect,useRef,useState} from 'react';
import {fmt,useResource} from './api';
import {Panel,Status} from './components';
import Chart,{color,baseOption} from './Chart';
import type {EChartsOption} from 'echarts';
import type {Theme} from './types';

export type DataEvidenceScope={group:string;lookback:number;calendar_filter:string};
type Field={key:string;name:string;unit:string;role:string;use:string;cadence:string;present:boolean;valid?:number;missing?:number;negative?:number;zero?:number;invalid?:number};
type Row={slot:number;start:string;end:string;visible:boolean;values:Record<string,number|string|boolean|null>;quality:Record<string,string>};
type Hour={hour:number;time:string;visible:boolean;da_price:number|null;rt_price:number|null;spread:number|null;da_method:string;rt_quarters:number|null};
type Group={key:string;name:string;forecast:string|null;actual:string;unit:string;n:number;mae:number|null;rmse:number|null;bias:number|null};
type View={schema:Field[];rows:Row[];analysis:{groups:Group[];hours:Hour[];visible_rows:number;calendar_name:string;complete_price_hours:number;mean_spread:number|null;calendar:{key:string;name:string;days:number;complete_price_days:number;mean_rt:number|null;paired_pv_days:number;source_pv_mae:number|null}[];history:{date:string;calendar_name:string;mean_rt:number|null;mean_spread:number|null;price_hours:number;spread_hours:number}[];notice:string;physical_balance:{reason:string}};metadata:{row_count:number;day_count:number;date_start:string;date_end:string};scope:{source_hash:string}};
function plot(option:EChartsOption):EChartsOption{const base=baseOption();return {...base,...option,xAxis:{...(base.xAxis as object),...(option.xAxis as object)},yAxis:{...(base.yAxis as object),...(option.yAxis as object)},dataZoom:[{type:'inside'},{type:'slider',height:14,bottom:8,borderColor:color('outline'),fillerColor:color('primary-container'),textStyle:{color:color('on-surface-variant')}}]};}
const show=(v:unknown)=>v===null||v===undefined?'—':typeof v==='boolean'?(v?'是':'否'):typeof v==='number'?fmt(v,2):String(v);
const chartValue=(v:unknown):number|null=>typeof v==='number'&&Number.isFinite(v)?v:null;
const time=(s:string)=>new Date(s).toLocaleTimeString('zh-CN',{timeZone:'Asia/Shanghai',hour:'2-digit',minute:'2-digit',hour12:false});
const slices:Record<string,string[]>={calendar:['date','time','holiday_flag','weekend_rest_flag'],load:['date','time','load_forecast_mw','load_actual_mw','import_forecast','import_actual'],renewable:['date','time','pv_forecast_mw','pv_actual_mw','wind_forecast_mw','wind_actual_mw'],other:['date','time','nuclear_forecast','nuclear_actual','self_forecast','self_actual','local_forecast','local_actual'],pump:['date','time','pump_actual'],price:['date','time','da_price','rt_price']};
const sliceNames:Record<string,string>={calendar:'时间与日历',load:'负荷与联络线',renewable:'光伏与风电',other:'核电、自备及地方电厂',pump:'抽蓄源值',price:'日前与实时价格'};

export default function FullDataWorkspace({date,sourceHash,mode,until,theme,stage,navigate,selectSlot,selectedSlot,initialSlice,focusRecords=false,ask}:{date:string;sourceHash?:string;mode:string;until:string;theme:Theme;stage:'data'|'analysis';selectedSlot?:number|null;initialSlice?:string;focusRecords?:boolean;navigate:(tab:string)=>void;selectSlot:(slot:number,fieldGroup?:string)=>void;ask:(scope:DataEvidenceScope,label:string)=>void}){
 const [group,setGroup]=useState('pv'),[slice,setSlice]=useState(initialSlice||'renewable'),[page,setPage]=useState(0),[qualityPage,setQualityPage]=useState(0),[selected,setSelected]=useState<number|null>(null),[lookback,setLookback]=useState('28'),[calendarFilter,setCalendarFilter]=useState('all'),[linked,setLinked]=useState(false);
 const cursor=mode==='replay'?Math.min(96,Math.floor((Number(until.slice(0,2))*60+Number(until.slice(3,5)))/15)):96;
 const params=new URLSearchParams({trading_date:date,cursor:String(cursor),lookback,...(sourceHash?{source_hash:sourceHash}:{})});
 const view=useResource<View>(date?'/api/v1/workspace/data21?'+params:null,0,10000);
 const quality=useResource<{fields:Field[];days:number;records:number;day_ahead_hour_methods:{name:string;count:number}[];notice:string}>(stage==='data'?'/api/v1/workspace/data21-quality?'+new URLSearchParams(sourceHash?{source_hash:sourceHash}:{}):null);
 useEffect(()=>{const slot=selectedSlot!==null&&selectedSlot!==undefined&&selectedSlot<cursor?selectedSlot:null;setSelected(slot);setPage(slot===null?0:Math.floor(slot/12));},[date,sourceHash,cursor,selectedSlot]);
 const focusedSource=useRef(''),selectedSourceRow=useRef<HTMLTableRowElement>(null),sourceTable=useRef<HTMLDivElement>(null);
 useEffect(()=>{if(initialSlice&&slices[initialSlice])setSlice(initialSlice);},[initialSlice]);
 const v=view.data,a=v?.analysis,g=a?.groups.find(x=>x.key===group);const visible=v?.rows.filter(r=>r.visible)||[];
 useEffect(()=>{
  if(stage!=='data'||!v)return;
  const targetSlot=selectedSlot!==null&&selectedSlot!==undefined&&selectedSlot<cursor?selectedSlot:null;
  if(targetSlot===null&&!focusRecords)return;
  // Wait for the selected page and row to commit before measuring its position.
  if(targetSlot!==null&&(selected!==targetSlot||page!==Math.floor(targetSlot/12)))return;
  const key=date+':'+sourceHash+':'+targetSlot+':'+initialSlice;
  if(focusedSource.current===key)return;
  const frame=requestAnimationFrame(()=>{
   const target=targetSlot===null?sourceTable.current:selectedSourceRow.current;
   if(!target)return;
   target.scrollIntoView({block:targetSlot===null?'start':'center',inline:'nearest'});
   if(targetSlot!==null)target.focus({preventScroll:true});
   focusedSource.current=key;
  });
  return()=>cancelAnimationFrame(frame);
 },[stage,selectedSlot,selected,page,date,sourceHash,cursor,!!v,focusRecords,initialSlice]);
 const calendarData=a?.calendar.filter(c=>calendarFilter==='all'||c.key===calendarFilter)||[];
 const historyData=a?.history.filter(h=>calendarFilter==='all'||h.calendar_name===calendarData[0]?.name)||[];
 const selectedRow=visible.find(r=>r.slot===selected);const selectedFields=v?.schema.filter(f=>slices[slice].includes(f.key))||[];
 function point(index:number){const row=v?.rows[index];if(row?.visible){setSelected(row.slot);selectSlot(row.slot);}}
 return <div className="full-data-workspace">
 <Status loading={view.loading} error={view.error}/>
 {v&&<>
 <Panel title={stage==='data'?`${date} · 已有数据概况`:'供需与价格 · 同范围证据'} subtitle="数值来自已有公开历史文件；源文件预测、本模型预测和实际值分别保存。">
 <p className="data-readiness-conclusion">{a!.visible_rows===96?"当天96个时段已展示，可继续核对各任务输入。":"当前按回放位置显示已有时段，未到达实际值保持隐藏。"}{a!.complete_price_hours<24?` 仅${a!.complete_price_hours}个小时具备完整价格配对，不能当作完整日金额。`:" 24个小时具备完整价格配对。"}</p><div className="source-measures"><div><span>已有原始列</span><strong>{v.schema.filter(f=>f.present).length}<small> / 21</small></strong></div><div><span>当前已揭示时段</span><strong>{a!.visible_rows}<small> / 96</small></strong></div><div><span>完整小时价差</span><strong>{a!.complete_price_hours}<small> / 24</small></strong></div><div><span>完整小时平均价差 / 元每MWh</span><strong>{fmt(a!.mean_spread,2)}</strong></div></div>
 <p className="research-help">数据覆盖 {v.metadata.date_start} 至 {v.metadata.date_end} · {v.metadata.day_count}天 · {v.metadata.row_count.toLocaleString('zh-CN')}条。当前源日历：{a!.calendar_name}。</p>
 <p className="research-help">{a!.notice}</p><p className="research-help">{a!.physical_balance.reason}</p>
 <div className="research-filters">{stage==='analysis'&&<button onClick={()=>navigate('plan')}>继续方案研究</button>}<button onClick={()=>ask({group,lookback:Number(lookback),calendar_filter:calendarFilter},(g?.name||"当前指标")+" · 前"+lookback+"天 · "+(calendarFilter==="all"?"全部源日历组合":calendarData[0]?.name||"源日历待核"))}>请智能体核对当前证据</button><a className="button" href={'/api/v1/workspace/data21-export?'+params}>导出当前可见原始记录</a></div>
 </Panel>
 {stage==='analysis'&&<>
 <Panel title="源预测与实际对照" subtitle="每组独立检查共同有效样本；抽蓄只有实际列，不补预测。单位待核的源值不参与物理合计。">
 <div className="research-filters"><label>分析指标组<BusinessSelect aria-label="分析指标组" value={group} onChange={e=>setGroup(e.target.value)}>{a!.groups.map(g=><option key={g.key} value={g.key}>{g.name}</option>)}</BusinessSelect></label><label>时段详情<BusinessSelect aria-label="源值时段详情" value={selected??''} onChange={e=>{const slot=Number(e.target.value);setSelected(slot);selectSlot(slot);}}><option value="" disabled>选择已揭示时段</option>{visible.map(row=><option key={row.slot} value={row.slot}>{time(row.start)} 至 {time(row.end)}</option>)}</BusinessSelect></label><label className="unified-confirm"><input type="checkbox" checked={linked} onChange={e=>setLinked(e.target.checked)}/>同步源值与偏差图（默认独立）</label></div>
 {g&&<><div className="research-metrics"><div><span>源预测配对时段</span><strong>{g.n}</strong></div><div><span>源预测平均绝对误差</span><strong>{fmt(g.mae,2)}</strong></div><div><span>实际减源预测的均值</span><strong>{fmt(g.bias,2)}</strong></div></div><Chart theme={theme} label={g.name+'源预测与实际对照'} group="existing21-time" linked={linked} onPoint={point} option={()=>plot({xAxis:{data:v.rows.map(r=>time(r.start))},yAxis:{type:'value',name:g.unit,scale:true},series:[...(g.forecast?[{name:'源文件预测',type:'line' as const,symbol:'none',connectNulls:false,lineStyle:{color:color('primary')},data:v.rows.map(r=>chartValue(r.values[g.forecast!]))}]:[]),{name:'源实际值',type:'line',symbol:'none',connectNulls:false,lineStyle:{color:color('success')},data:v.rows.map(r=>chartValue(r.values[g.actual]))}]})}/>{g.forecast&&<Chart theme={theme} compact group="existing21-time" linked={linked} label={g.name+'实际减源预测'} onPoint={point} option={()=>plot({xAxis:{data:v.rows.map(r=>time(r.start))},yAxis:{type:'value',name:'源值差',scale:true},series:[{name:'实际减源预测',type:'bar',data:v.rows.map(r=>{const f=chartValue(r.values[g.forecast!]),actual=chartValue(r.values[g.actual]);return f===null||actual===null?null:actual-f;}),itemStyle:{color:color('primary')}}]})}/>}<p className="research-help">这些误差属于源文件预测列，不是本系统模型精度。{g.forecast?'点击时段查看实际原值和质量。':'没有源预测列，因此不计算预测误差；源值正负含义尚待核验。'}</p></>}
 {selectedRow&&<div className="full-data-detail"><h3>所选时段 {time(selectedRow.start)} 至 {time(selectedRow.end)}</h3><dl className="unified-source-facts">{v.schema.filter(f=>[g?.forecast,g?.actual,'holiday_flag','weekend_rest_flag'].includes(f.key)).map(f=><div key={f.key}><dt>{f.name}</dt><dd>{show(selectedRow.values[f.key])} · {selectedRow.quality[f.key]}</dd></div>)}</dl></div>}
 </Panel>
 <Panel title="小时价格与价差" subtitle="日前价按原生小时读取；实时价必须四季度齐备。小时参考线不增加原始观测条数。">
 <Chart theme={theme} label="完整小时日前与实时均价" option={()=>plot({xAxis:{data:a!.hours.map(h=>h.time)},yAxis:{type:'value',name:'元/MWh',scale:true},series:[{name:'日前小时价',type:'line',step:'end',symbol:'none',connectNulls:false,data:a!.hours.map(h=>h.da_price)},{name:'完整小时实时均价',type:'line',symbol:'none',connectNulls:false,data:a!.hours.map(h=>h.rt_price)}]})}/>
 <Chart theme={theme} compact label="完整小时实时均价减日前价" option={()=>plot({xAxis:{data:a!.hours.map(h=>h.time)},yAxis:{type:'value',name:'价差 / 元每MWh',scale:true},series:[{name:'小时价差',type:'bar',data:a!.hours.map(h=>h.spread),itemStyle:{color:color('primary')}}]})}/>
 <div className="table-wrap"><BusinessTable><thead><tr><th>小时</th><th>日前价</th><th>实时均价</th><th>价差</th><th>日前来源</th><th>实时季度覆盖</th></tr></thead><tbody>{a!.hours.filter(h=>h.visible).map(h=><tr key={h.hour}><td>{h.time}</td><td>{fmt(h.da_price,2)}</td><td>{fmt(h.rt_price,2)}</td><td>{fmt(h.spread,2)}</td><td>{h.da_method}</td><td>{h.rt_quarters} / 4</td></tr>)}</tbody></BusinessTable></div>
 </Panel>
 </>}
 {stage==='analysis'&&<Panel title="原始日历与历史对照" subtitle="只取目标日之前的已有数据；使用两个源标记，不用星期函数覆盖调休标记。分组差异只是描述。">
 <label>历史对照窗口<select aria-label="历史对照窗口" value={lookback} onChange={e=>setLookback(e.target.value)}><option value="7">前7天</option><option value="28">前28天</option><option value="90">前90天</option></select></label>
 <label>源日历筛选<BusinessSelect aria-label="源日历筛选" value={calendarFilter} onChange={e=>setCalendarFilter(e.target.value)}><option value="all">全部源日历组合</option>{a!.calendar.map(c=><option value={c.key} key={c.key}>{c.name}</option>)}</BusinessSelect></label>
 <Chart theme={theme} label="源日历分组的完整日实时均价" option={()=>plot({xAxis:{data:calendarData.map(c=>c.name),axisLabel:{interval:0,rotate:15}},yAxis:{type:'value',name:'完整日均价 / 元每MWh',scale:true},series:[{name:'日历分组均价',type:'bar',data:calendarData.map(c=>c.mean_rt),itemStyle:{color:color('primary')}}]})}/>
 <div className="table-wrap"><BusinessTable><thead><tr><th>源日历组合</th><th>日期数</th><th>完整价格日数</th><th>实时均价 / 元每MWh</th><th>源光伏配对日数</th><th>源光伏平均绝对误差 / MW</th></tr></thead><tbody>{calendarData.map(c=><tr key={c.key}><td>{c.name}</td><td>{c.days}</td><td>{c.complete_price_days}</td><td>{fmt(c.mean_rt,2)}</td><td>{c.paired_pv_days}</td><td>{fmt(c.source_pv_mae,2)}</td></tr>)}</tbody></BusinessTable></div>
 <h3>历史日期与覆盖</h3><div className="table-wrap"><BusinessTable><thead><tr><th>历史日期</th><th>源日历</th><th>完整实时价格小时</th><th>完整价差小时</th></tr></thead><tbody>{historyData.slice(0,14).map(h=><tr key={h.date}><td>{h.date}</td><td>{h.calendar_name}</td><td>{h.price_hours} / 24</td><td>{h.spread_hours} / 24</td></tr>)}</tbody></BusinessTable></div><p className="research-help">此处列出最近14个已有日期；分组统计使用所选完整窗口。源光伏误差不代表本站模型误差，分组不修正已保存预测。</p>
 </Panel>}
 {stage==='data'&&selectedRow&&<p className="source-selection-note" role="status">已定位 {time(selectedRow.start)} 至 {time(selectedRow.end)} 的原始记录；切换字段分组保留本时段。</p>}
 <p className="research-help">原始时间列记录区间结束时刻，预测曲线按区间开始时刻显示。例如预测12:00—12:15对应源行12:15，两者指向同一时段。</p><Panel title="21列原始记录" subtitle="选择字段分组后查看，筛选放在表外；未揭示、原生小时未填和真实缺失分别提示。">
 <div className="research-filters"><label>原始字段分组<BusinessSelect aria-label="原始字段分组" value={slice} onChange={e=>setSlice(e.target.value)}>{Object.entries(sliceNames).map(([key,name])=><option key={key} value={key}>{name}</option>)}</BusinessSelect></label><button disabled={!page} onClick={()=>setPage(p=>p-1)}>上一页原始行</button><span>第{page+1}页 / 共{Math.max(1,Math.ceil(visible.length/12))}页</span><button disabled={(page+1)*12>=visible.length} onClick={()=>setPage(p=>p+1)}>下一页原始行</button></div>
 <div className="table-wrap" id="source-records" ref={sourceTable}><BusinessTable><thead><tr>{selectedFields.map(f=><th key={f.key}>{f.name}</th>)}</tr></thead><tbody>{visible.slice(page*12,page*12+12).map(r=><tr key={r.slot} data-evidence-slot={r.slot} ref={selected===r.slot?selectedSourceRow:undefined} tabIndex={selected===r.slot?-1:undefined} className={selected===r.slot?"is-current-source-row":""} aria-selected={selected===r.slot}>{selectedFields.map(f=><td key={f.key}>{show(r.values[f.key])}{r.values[f.key]===null&&<small> {r.quality[f.key]}</small>}</td>)}</tr>)}</tbody></BusinessTable></div>{!visible.length&&<p className="research-empty">当前回放尚未揭示原始行。</p>}
 </Panel>
 {stage==='data'&&<Panel title="全文件字段质量与用途" subtitle="全文件统计与回放可见范围分别显示。新增9个数值列和2个日历标记纳入分析，不改变已有模型合同。"><Status loading={quality.loading} error={quality.error}/>{quality.data&&<><div className="research-filters"><button disabled={!qualityPage} onClick={()=>setQualityPage(p=>p-1)}>上一页字段</button><span>第{qualityPage+1}页 / 共{Math.ceil(quality.data.fields.length/7)}页</span><button disabled={(qualityPage+1)*7>=quality.data.fields.length} onClick={()=>setQualityPage(p=>p+1)}>下一页字段</button></div><div className="table-wrap"><BusinessTable><thead><tr><th>已有字段</th><th>角色与原生粒度</th><th>单位</th><th>缺少 / 异常 / 原始零 / 负值</th><th>本期用途</th></tr></thead><tbody>{quality.data.fields.slice(qualityPage*7,qualityPage*7+7).map(f=><tr key={f.key}><td>{f.name}{!f.present&&'（原文件无此列）'}</td><td>{f.role} · {f.cadence}</td><td>{f.unit}</td><td>{fmt(f.missing,0)} / {fmt(f.invalid,0)} / {fmt(f.zero,0)} / {fmt(f.negative,0)}</td><td>{f.use}</td></tr>)}</tbody></BusinessTable></div><p className="research-help">{quality.data.notice}</p><p className="research-help">日前原生小时：{quality.data.day_ahead_hour_methods.map(m=>m.name+' '+m.count+'小时').join('；')}。季度原始空格与整小时缺测分开核验。</p></>}</Panel>}
 </>}
 </div>;
}

export function FullModelContract({model,date,sourceHash,slot=0,record}:{model:string;date:string;sourceHash?:string;slot?:number;record?:string}){
 const [page,setPage]=useState(0);const params=new URLSearchParams({model_id:model,trading_date:date,slot:String(slot),...(record?{record_id:record}:{}),...(sourceHash?{source_hash:sourceHash}:{})});
 const r=useResource<{name:string;task_name:string;unit:string;point_count:number;feature_count:number;information_budget:string;cutoff:string;can_predict:boolean;validation_only:boolean;reasons:string[];missing_values:number;features:{position:number;name:string;value:number|null}[];notice:string}>(model&&date?'/api/v1/workspace/model-input-contract?'+params:null);
 useEffect(()=>setPage(0),[model,date,slot]);
 return <Panel title="本次模型的输入与输出" subtitle="展示模型实际读取的历史信息、本次输出的时段与单位；分析可见字段不代表本模型都会使用。"><Status loading={r.loading} error={r.error}/>{r.data&&<><div className="research-metrics"><div><span>模型实际读取的输入项数</span><strong>{r.data.feature_count}</strong></div><div><span>输出时段数</span><strong>{r.data.point_count}</strong></div><div><span>输入中的缺失数</span><strong>{r.data.missing_values}</strong></div></div><p>{r.data.name} · {r.data.task_name} · 输出单位 {r.data.unit}</p><p className="research-help">{r.data.information_budget}。{r.data.notice}</p>{r.data.validation_only&&<p className="knowledge-warning">所选日期属于原调参验证窗口，只作验证查看，不能作为事前研究方案输入。</p>}{r.data.reasons.map((m,i)=><p className="knowledge-warning" key={i}>{m}</p>)}<div className="research-filters"><button disabled={!page} onClick={()=>setPage(p=>p-1)}>上一页输入</button><span>第{page+1}页 / 共{Math.ceil(r.data.features.length/10)}页</span><button disabled={(page+1)*10>=r.data.features.length} onClick={()=>setPage(p=>p+1)}>下一页输入</button></div><div className="table-wrap"><BusinessTable><thead><tr><th>顺序</th><th>模型读取的信息</th><th>所选时段输入值</th></tr></thead><tbody>{r.data.features.slice(page*10,page*10+10).map(f=><tr key={f.position}><td>{f.position}</td><td>{f.name}</td><td>{f.value===null?'缺失，沿用原模型处理':fmt(f.value,3)}</td></tr>)}</tbody></BusinessTable></div></>}</Panel>;
}

export function FullForecastReference({date,sourceHash,mode,until,points,theme,embedded=false}:{embedded?:boolean;date:string;sourceHash?:string;mode:string;until:string;points:{slot:number;predicted:number|null;actual:number|null}[];theme:Theme}){
 const cursor=mode==='replay'?Math.floor((Number(until.slice(0,2))*60+Number(until.slice(3,5)))/15):96;
 const params=new URLSearchParams({trading_date:date,cursor:String(cursor),...(sourceHash?{source_hash:sourceHash}:{})});
 const r=useResource<View>(date?'/api/v1/workspace/data21?'+params:null);
 const content=<><p className="research-help">源文件预测、本模型保存预测和实际值分别显示；没有本模型结果时不借用源预测补线。</p><Status loading={r.loading} error={r.error}/>{r.data&&<Chart theme={theme} label="源光伏预测、本模型保存预测与实际值" option={()=>plot({xAxis:{data:r.data!.rows.map(row=>time(row.start))},yAxis:{type:'value',name:'MW',scale:true},series:[{name:'源文件光伏预测',type:'line',symbol:'none',connectNulls:false,lineStyle:{type:'dashed',color:color('data')},itemStyle:{color:color('data')},data:r.data!.rows.map(row=>chartValue(row.values.pv_forecast_mw))},{name:'所选模型保存预测',type:'line',symbol:'none',connectNulls:false,lineStyle:{color:color('primary'),width:3},itemStyle:{color:color('primary')},z:4,data:r.data!.rows.map(row=>points.find(p=>p.slot===row.slot)?.predicted??null)},{name:'源实际值',type:'line',symbol:'none',connectNulls:false,lineStyle:{color:color('warning'),type:'dashed',width:2},itemStyle:{color:color('warning')},data:r.data!.rows.map(row=>points.find(p=>p.slot===row.slot)?.actual??null)}]})}/>}</>;return embedded?content:<Panel title="三种曲线分别核对" subtitle="源文件自带预测、所选模型的保存预测和实际值分别展示；本模型无记录时保持为空。">{content}</Panel>;
}
