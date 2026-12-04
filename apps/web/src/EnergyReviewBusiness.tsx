import {useMemo,useState,type ReactNode} from 'react';
import type {EChartsOption} from 'echarts';
import Chart,{baseOption,color} from './Chart';
import {Pages,marketTime} from './EnergyDetail';
import type {EPlan,EReview} from './energyTypes';
import {buildEnergyReviewBusiness,reviewBusinessTargets,type ReviewBusinessPair,type ReviewBusinessReport,type ReviewBusinessRequirement,type ReviewBusinessRow,type ReviewBusinessTarget,type ReviewBusinessTargetReport} from './energyReviewBusiness.ts';
import './styles/energy-review-business.css';

export type EnergyReviewBusinessProps={
 plan:EPlan;review:EReview|null;selected:string;choose:(start:string)=>void;
 diagnosis?:ReactNode;valuation?:ReactNode;onChooseSnapshot?:(id:string)=>void;view?:'review'|'settlement';
};
const value=(v:number|null|undefined)=>v===null||v===undefined||!Number.isFinite(v)?'—':v!==0&&Math.abs(v)<.005?'≈0':v.toLocaleString('zh-CN',{maximumFractionDigits:2});
const signed=(v:number|null|undefined)=>v===null||v===undefined?'—':(v>0?'+':'')+value(v);
const stamp=(v:string)=>Number.isFinite(Date.parse(v))?new Date(v).toISOString().slice(0,16).replace('T',' '):'时间待核对';
const clock=(v:string)=>Number.isFinite(Date.parse(v))?new Date(v).toISOString().slice(11,16):'—';
const stateName=(state:ReviewBusinessRequirement['state'])=>state==='ready'?'已具备':state==='reference'?'研究参考':'缺资料';

export default function EnergyReviewBusiness({plan,review,selected,choose,diagnosis,valuation,onChooseSnapshot,view}:EnergyReviewBusinessProps){
 const report=useMemo(()=>buildEnergyReviewBusiness(plan,review),[plan,review]);
 const [innerView,setInnerView]=useState<'review'|'settlement'>('review'),[targetKey,setTarget]=useState<ReviewBusinessTarget>('power'),[pairs,setPairs]=useState<Partial<Record<ReviewBusinessTarget,string>>>({});
 const currentView=view||innerView,target=report.targets[targetKey],pair=target.pairs.find(p=>p.key===pairs[targetKey])||target.pairs.find(p=>p.key===target.defaultPair)||target.pairs[0];
 return <section className="energy-review-business" aria-label="复盘与结算业务">
  <header className="erb-heading"><div><h3>{currentView==='review'?'效果复盘':'结算核对'}</h3><p>{plan.archive?'所选归档':'所选草稿'}第{plan.version}版 · {plan.day} UTC{review?' · 观察至 '+stamp(review.observed_until)+' UTC':''}</p></div><span className="erb-research-state">固定版本研究</span></header>
  {!view&&<nav className="erb-primary-tabs" aria-label="复盘业务分区"><button aria-current={currentView==='review'?'page':undefined} onClick={()=>setInnerView('review')}>效果复盘</button><button aria-current={currentView==='settlement'?'page':undefined} onClick={()=>setInnerView('settlement')}>结算核对</button></nav>}
  {report.stages.length>0&&<div className="erb-stages"><span>已有阶段</span>{report.stages.map(stage=>stage.id&&onChooseSnapshot?<button key={stage.observedUntil} aria-pressed={stage.selected} onClick={()=>onChooseSnapshot(stage.id!)}>{stage.name}<small>{stage.count}个实际区间</small></button>:<span className={stage.selected?'erb-stage-current':''} key={stage.observedUntil} title={stage.snapshotCount>1?'此观察时点有多份快照，请在原记录选择中明确选定。':undefined}>{stage.name}<small>{stage.snapshotCount>1?stage.snapshotCount+'份保存记录':stage.count+'个实际区间'}</small></span>)}</div>}
  {currentView==='settlement'?<SettlementBusiness report={report} plan={plan} valuation={valuation}/>:<>
   {report.state!=='ready'?<div className="erb-empty" role="status"><h4>{report.state==='no_review'?'尚未选择观察快照':report.state==='unarchived'?'本版尚未归档':'复盘与所选版本不一致'}</h4><InputChecklist rows={report.inputs}/></div>:<>
    <div className="erb-target-controls"><nav aria-label="复盘评价目标">{reviewBusinessTargets.map(t=><button key={t.key} aria-current={t.key===targetKey?'page':undefined} onClick={()=>setTarget(t.key)}>{t.name}</button>)}</nav><details><summary>输入范围</summary><InputChecklist rows={report.inputs}/></details></div>
    <div className="erb-comparison-controls"><div role="group" aria-label="同目标比较方式">{target.pairs.map(p=><button key={p.key} aria-pressed={pair.key===p.key} onClick={()=>setPairs(old=>({...old,[targetKey]:p.key}))}>{p.name}</button>)}</div><span>{target.actualName}</span></div>
    <PairMetrics pair={pair} expected={report.expected} unit={target.unit}/>
    <ReviewPlots key={plan.id+':'+review!.id+':'+targetKey+':'+pair.key} target={target} pair={pair} selected={selected} choose={choose}/>
    {target.direction&&<div className="erb-direction-summary"><span>方向命中 <b>{target.direction.correct} / {target.direction.count}</b></span><span>命中率 <b>{value(target.direction.accuracy)}{target.direction.accuracy!==null?'%':''}</b></span><span>中性样本 <b>{target.direction.neutral}</b></span><details><summary>方向口径</summary><p>{target.direction.basis}方向统计不代替价差数值误差。</p></details></div>}
    {diagnosis&&<div className="erb-diagnosis" key={review!.id}>{diagnosis}</div>}
    <ExperienceSummary plan={plan} review={review!}/>
   </>}
  </>}
 </section>;
}

function InputChecklist({rows}:{rows:ReviewBusinessRequirement[]}){
 return <dl className="erb-input-list">{rows.map(r=><div key={r.name}><dt>{r.name}</dt><dd><span className={'erb-input-'+r.state}>{stateName(r.state)}</span><p>{r.detail}</p></dd></div>)}</dl>;
}

function PairMetrics({pair,expected,unit}:{pair:ReviewBusinessPair;expected:number;unit:string}){
 return <div className="erb-metrics"><div className="erb-common-count"><span>共同完整样本</span><strong>{pair.left.count}<small> / {expected}区间</small></strong>{pair.right&&<p>改善{pair.improved} · 退化{pair.degraded} · 持平{pair.unchanged}</p>}</div><table aria-label="共同样本误差指标"><thead><tr><th>参考角色</th><th title="预测与实际之差的绝对值平均">平均绝对误差</th><th title="对较大偏差更敏感的误差指标">均方根误差</th><th title="预测减实际的有符号平均">平均偏差</th></tr></thead><tbody><tr><th scope="row">{pair.leftName}</th><td>{value(pair.left.mae)}</td><td>{value(pair.left.rmse)}</td><td>{signed(pair.left.bias)}</td></tr>{pair.right&&<tr><th scope="row">{pair.rightName}</th><td>{value(pair.right.mae)}</td><td>{value(pair.right.rmse)}</td><td>{signed(pair.right.bias)}</td></tr>}</tbody></table><div className="erb-error-change"><span>{pair.right?'平均绝对误差变化':'当前指标单位'}</span><strong className={pair.maeChange!==null&&pair.maeChange<0?'erb-better':pair.maeChange!==null&&pair.maeChange>0?'erb-worse':''}>{pair.right?signed(pair.maeChange):unit}<small>{pair.right?unit:''}</small></strong>{pair.right&&pair.maeChange!==null&&<p>{pair.maeChange<0?'该共同样本误差减少':pair.maeChange>0?'该共同样本误差增加':'该共同样本误差相同'}</p>}</div></div>;
}

function ReviewPlots({target,pair,selected,choose}:{target:ReviewBusinessTargetReport;pair:ReviewBusinessPair;selected:string;choose:(start:string)=>void}){
 const [page,setPage]=useState(0),[smallChart,setSmallChart]=useState<'scatter'|'error'>('scatter');
 const pages=Math.max(1,Math.ceil(target.rows.length/5)),current=Math.min(page,pages-1),matches=new Map(pair.rows.map(r=>[r.start,r])),point=target.rows.find(r=>r.start===selected),matched=matches.get(selected);
 return <div className="erb-results-layout"><div className="erb-charts"><nav className="erb-small-chart-choice" aria-label="手机图表选择"><button aria-pressed={smallChart==='scatter'} onClick={()=>setSmallChart('scatter')}>预测与实际</button><button aria-pressed={smallChart==='error'} onClick={()=>setSmallChart('error')}>逐时偏差</button></nav>
  {pair.rows.length?<><div className="erb-chart-block" data-small-active={smallChart==='scatter'}><h4>同目标预测与实际</h4><div className="erb-chart"><Chart label={target.name+'共同样本预测与实际散点'} theme="standard-light" onDatum={(index,series)=>{if(series<2&&pair.rows[index])choose(pair.rows[index].start);}} option={()=>scatterOption(pair,target.unit,selected)}/></div></div><div className="erb-chart-block" data-small-active={smallChart==='error'}><h4>逐时偏差</h4><div className="erb-chart"><Chart label={target.name+'共同样本逐时偏差'} theme="standard-light" onPoint={index=>target.rows[index]&&choose(target.rows[index].start)} option={()=>errorOption(target,pair,selected)}/></div></div></>:<p className="erb-chart-empty" role="status">{pair.missing}</p>}
 </div><aside className="erb-point" aria-label="复盘同点详情"><header><span>所选完整区间 · UTC</span><h4>{clock(selected)}{point?'—'+clock(point.end):''}</h4><small>市场当地 {Number.isFinite(Date.parse(selected))?marketTime(selected):'时段待核对'}</small></header>{point?<><dl><div><dt>{pair.leftName}</dt><dd>{value(point[pair.leftRole])}<small>{target.unit}</small></dd></div>{pair.rightRole&&<div><dt>{pair.rightName}</dt><dd>{value(point[pair.rightRole])}<small>{target.unit}</small></dd></div>}<div><dt>{target.actualName}</dt><dd>{value(point.actual)}<small>{target.unit}</small></dd></div>{pair.right&&<div><dt>绝对误差变化</dt><dd>{signed(matched?.absoluteErrorChange)}<small>{target.unit}</small></dd></div>}</dl>{point.reason&&<p className="erb-point-missing">{point.reason}</p>}{target.key==='power'&&<dl className="erb-point-secondary"><div><dt>原始功率残差</dt><dd>{value(point.residual)}<small>MW</small></dd></div><div><dt>人工采用差量</dt><dd>{signed(point.manualDelta)}<small>MW</small></dd></div></dl>}{target.key==='rt_price'&&<PriceParts point={point}/>}{point.manualReason&&target.key!=='spread'&&<p className="erb-manual-reason">人工依据：{point.manualReason}</p>}</>:<p>请从图点或明细选择本版的原区间。</p>}</aside>
 <section className="erb-hour-table"><div className="erb-hour-heading"><h4>同点明细</h4><span>{target.unit} · UTC · 每页5条</span></div><table><thead><tr><th>区间</th><th>{pair.leftName}</th>{pair.rightName&&<th>{pair.rightName}</th>}<th>共同实际</th><th>{pair.right?'绝对误差变化':'预测减实际'}</th></tr></thead><tbody>{target.rows.slice(current*5,current*5+5).map(r=>{const common=matches.get(r.start);return <tr key={r.start} aria-selected={r.start===selected}><th scope="row"><button aria-pressed={r.start===selected} onClick={()=>choose(r.start)}>{clock(r.start)}—{clock(r.end)}</button>{!common&&<small>未配对</small>}</th><td>{value(r[pair.leftRole])}</td>{pair.rightRole&&<td>{value(r[pair.rightRole])}</td>}<td>{value(common?.actual)}</td><td>{signed(pair.right?common?.absoluteErrorChange:common?.leftError)}</td></tr>;})}</tbody></table><Pages page={current} pages={pages} total={target.rows.length} set={setPage}/></section>
 </div>;
}

function PriceParts({point}:{point:ReviewBusinessRow}){
 return <section className="erb-price-parts"><h4>量价分解</h4><dl><div><dt>日前价格误差</dt><dd>{signed(point.dayError)}</dd></div><div><dt>直接价差误差</dt><dd>{signed(point.spreadError)}</dd></div><div><dt>加回后实时价误差</dt><dd>{signed(point.updatedError)}</dd></div><div><dt>人工价格差量</dt><dd>{signed(point.manualDelta)}</dd></div></dl><p>{point.decomposition==='available'?'日前误差与价差误差可加回本模型实时价误差。':point.decomposition==='inconsistent'?'当前来源或口径不一致，不能把两项相加当作本模型误差。':'原快照缺分解所需的独立分项，暂不补算。'}<small>单位：美元/MWh；误差不直接换算为收益。</small></p></section>;
}

function ExperienceSummary({plan,review}:{plan:EPlan;review:EReview}){
 const experience=review.experience,name=experience?({supported:'本范围有样本支持',counterexample:'发现反例',uncertain:'仍需观察'} as Record<string,string>)[experience.kind]||'已保存人工意见':'尚未人工确认';
 return <div className="erb-experience"><div><h4>人工结论与经验</h4><span>{name}</span></div>{experience?<><p>{experience.text}</p><small>适用范围：所选归档第{plan.version}版及本次观察样本；引用不等于自动采用策略。</small></>:<p>数值复盘与自动诊断保留；确认结论、适用条件和理由后，再登记为经验。</p>}</div>;
}

function SettlementBusiness({report,plan,valuation}:{report:ReviewBusinessReport;plan:EPlan;valuation?:ReactNode}){
 const [page,setPage]=useState(0),pages=Math.max(1,Math.ceil(report.settlement.length/5)),current=Math.min(page,pages-1);
 return <div className="erb-settlement"><div className="erb-settlement-heading"><h4>正式核对输入</h4><span>正式核对缺项 · 净额未核定</span></div><table><thead><tr><th>核对输入</th><th>状态</th><th>对应范围或缺项</th></tr></thead><tbody>{report.settlement.slice(current*5,current*5+5).map(r=><tr key={r.name}><th scope="row">{r.name}</th><td>{stateName(r.state)}</td><td>{r.detail}</td></tr>)}</tbody></table><Pages page={current} pages={pages} total={report.settlement.length} set={setPage}/><dl className="erb-formal-amounts">{report.formalAmounts.map(r=><div key={r.name}><dt>{r.name}</dt><dd>—<small>{r.unit}</small></dd></div>)}</dl>
 <div className="erb-research-valuation">{!valuation&&<header><h4>本归档版本的研究估算</h4><span>{report.research.ready?'可明确假设后估算':'研究输入缺项'}</span></header>}<p>仅取第{plan.version}版所选原区间；各轮预测与研究回执不重复累计。</p>{valuation&&report.research.ready?valuation:<p className="erb-valuation-empty">{!report.research.ready?'当前归档缺可用功率参考或原区间，暂不计算。':'此位置尚未接入保存方案估算服务，未发起计算。'}</p>}</div></div>;
}

function scatterOption(pair:ReviewBusinessPair,unit:string,selected:string):EChartsOption{
 const values=pair.rows.flatMap(r=>[r.actual,r.left,...(r.right!==null?[r.right]:[])]),min=Math.min(0,...values),max=Math.max(0,...values),padding=(max-min||1)*.06;
 const series=[{name:pair.leftName,type:'scatter',data:pair.rows.map(r=>({value:[r.actual,r.left],symbolSize:r.start===selected?10:6})),symbol:'triangle',itemStyle:{color:color('chart-baseline')}},...(pair.rightName?[{name:pair.rightName,type:'scatter',data:pair.rows.map(r=>({value:[r.actual,r.right],symbolSize:r.start===selected?10:6})),symbol:'circle',itemStyle:{color:color('chart-update')}}]:[]),{name:'预测等于实际',type:'line',data:[[min-padding,min-padding],[max+padding,max+padding]],silent:true,symbol:'none',itemStyle:{color:color('outline')},lineStyle:{color:color('outline'),type:'dashed',width:1}}];
 return {...baseOption(),legend:{type:'scroll',left:3,right:3,top:2,textStyle:{fontSize:10,color:color('on-surface-variant')}},grid:{left:54,right:18,top:43,bottom:42},tooltip:{trigger:'item',renderMode:'richText',confine:true,formatter:(params:unknown)=>{const p=params as {dataIndex:number;seriesIndex:number};const row=pair.rows[p.dataIndex];if(!row||p.seriesIndex>1)return '';return clock(row.start)+' UTC\n实际 '+value(row.actual)+' '+unit+'\n'+pair.leftName+' '+value(row.left)+(pair.rightName?'\n'+pair.rightName+' '+value(row.right):'');}},xAxis:{type:'value',min:min-padding,max:max+padding,name:'实际 / '+unit,nameLocation:'middle',nameGap:26,axisLabel:{hideOverlap:true}},yAxis:{type:'value',min:min-padding,max:max+padding,name:'预测 / '+unit,nameTextStyle:{align:'left'},axisLabel:{hideOverlap:true},splitLine:{lineStyle:{color:color('chart-grid')}}},series} as EChartsOption;
}

function errorOption(target:ReviewBusinessTargetReport,pair:ReviewBusinessPair,selected:string):EChartsOption{
 const matches=new Map(pair.rows.map(r=>[r.start,r]));
 return {...baseOption(),legend:{type:'scroll',left:3,right:3,top:2,textStyle:{fontSize:10,color:color('on-surface-variant')}},grid:{left:54,right:18,top:43,bottom:31},tooltip:{trigger:'axis',renderMode:'richText',confine:true,valueFormatter:(v:unknown)=>typeof v==='number'?value(v)+' '+target.unit:'—'},xAxis:{type:'category',data:target.rows.map(r=>clock(r.start)),boundaryGap:false,axisLabel:{interval:Math.max(0,Math.floor(target.rows.length/6)-1),hideOverlap:true,showMaxLabel:true}},yAxis:{type:'value',name:target.unit,nameTextStyle:{align:'left'},splitLine:{lineStyle:{color:color('chart-grid'),type:'dashed'}}},series:[{name:pair.leftName,type:'line',data:target.rows.map(r=>matches.get(r.start)?.leftError??null),connectNulls:false,showSymbol:true,symbol:'triangle',symbolSize:4,lineStyle:{type:'dotted',width:1.5},itemStyle:{color:color('chart-baseline')},markLine:{silent:true,symbol:'none',label:{show:false},lineStyle:{color:color('data'),type:'dashed'},data:[{yAxis:0},...(target.rows.some(r=>r.start===selected)?[{xAxis:clock(selected)}]:[])]}},...(pair.rightName?[{name:pair.rightName,type:'line',data:target.rows.map(r=>matches.get(r.start)?.rightError??null),connectNulls:false,showSymbol:true,symbol:'circle',symbolSize:4,lineStyle:{width:2},itemStyle:{color:color('chart-update')}}]:[])]} as EChartsOption;
}
