import {useRef,useState} from 'react';
import EnergyOfferSearch from './EnergyOfferSearch';
import {request,useResource,operationKey} from './api';
import BusinessSelect from './BusinessSelect';
import type {PlanBusinessState} from './EnergyPlanBusinessFields';
import {Pages} from './EnergyDetail';
const businessNumber=(v?:number|null)=>v==null||!Number.isFinite(v)?'—':v!==0&&Math.abs(v)<.005?v.toPrecision(2):v.toLocaleString('zh-CN',{maximumFractionDigits:2});
const order=['baseline','power_only','coupled'];
type Terms={tolerance:number;multiplier:number;fees_exclude_penalty:boolean};
type Strategy={same_round?:boolean;parameters:{deviation_terms?:Terms};id:string;created_at:string;scope:string;rows:{start:string;end:string;baseline:number;power_only:number;coupled:number}[]};
type Evaluation={replay_protocol?:string;observed_until:string;created_at:string;excluded:{reason:string;raw_power?:number}[];deviation_terms?:Terms;breakdown?:Record<string,{gross:number;cost:number;deviation_cost:number|null}>;actual_quantity:number;per_mwh:Record<string,number|null>;per_mwh_change?:{difference:number|null;relative_signed:number|null;relative_absolute:number|null};strategy_id:string;id:string;count:number;currency:string;totals:Record<string,number>;differences:Record<string,number>;qualification:string;reason:string};
export default function EnergyStrategyComparison({planId,state,changed}:{planId:string;state:PlanBusinessState|null;changed:()=>void}){
 const [revision,setRevision]=useState(0),[baseline,setBaseline]=useState(''),[ratio,setRatio]=useState(''),[adjust,setAdjust]=useState(''),[cap,setCap]=useState(''),[fee,setFee]=useState(''),[fill,setFill]=useState(''),[reason,setReason]=useState(''),[observed,setObserved]=useState(''),[busy,setBusy]=useState(false),[error,setError]=useState(''),[chosen,setChosen]=useState(''),[page,setPage]=useState(0);
 const [tolerance,setTolerance]=useState(''),[multiplier,setMultiplier]=useState(''),[separate,setSeparate]=useState(false),[chosenReplay,setChosenReplay]=useState('');
 const [objective,rank]=useState('feasible'),[termsInput,changeLimits]=useState<Record<string,string>>({}),[confirmed,confirm]=useState(false);
 const constraints=[['min_cash','最差情景底线 · 美元'],['max_total','时段总量上限 · MWh'],['max_change','相邻报量变化上限 · MWh'],['price_step','报价步长 · 美元/MWh']];
 const limits=Object.fromEntries(Object.entries(termsInput).filter(([,x])=>x.trim()).map(([k,v])=>[k,Number(v)]));
 const custom=objective!=='feasible'||Object.keys(limits).length>0;
 const wantsTerms=!!(tolerance||multiplier||separate),incomplete=wantsTerms&&(!tolerance||!multiplier||!separate);
 const terms=wantsTerms?{tolerance:Number(tolerance),multiplier:Number(multiplier),fees_exclude_penalty:separate}:undefined;
 const root='/api/v1/energy/plans/'+planId+'/business/strategies',data=useResource<{plans:{id:string;name:string}[];sets:Strategy[];evaluations:Evaluation[];eligible:boolean;can_write:boolean}>(root,revision),strategy=data.data?.sets.find(r=>r.id===chosen)||data.data?.sets[0],evaluations=data.data?.evaluations.filter(r=>r.strategy_id===strategy?.id)||[],evaluation=evaluations.find(r=>r.id===chosenReplay)||evaluations[0],attempt=useRef<{signature:string;key:string}|null>(null);
 async function send(evaluate=false){if(busy)return;const currency=state?.draft?.body.quote_currency||'';const path=evaluate?root+'/evaluate':root;
 const payload=evaluate?{strategy_id:strategy?.id,observed_until:observed+'Z',reason,...(terms&&!strategy?.parameters.deviation_terms?{sensitivity_terms:terms}:{})}:{...(terms?{deviation_terms:terms}:{}),...(custom?{selection:{objective,confirmed,...limits}}:{}),baseline_plan_id:baseline,business_draft_id:state?.draft?.id,base_ratio:Number(ratio),adjustment_ratio:Number(adjust),quantity_cap:Number(cap),fee_items:[{name:'明确单位费用',basis:'per_mwh',rate:Number(fee),allocation:'by_energy',currency,evidence:reason}],fill_assumption:fill,basis:reason};
 const signature=JSON.stringify([path,payload]);if(attempt.current?.signature!==signature)attempt.current={signature,key:operationKey()};setBusy(true);setError('');
 try{const result=await request<{id:string}>(path,{key:attempt.current.key,payload});if(!evaluate){setChosen(result.id);setChosenReplay('');setPage(0);}else setChosenReplay(result.id);setRevision(v=>v+1);attempt.current=null;}catch(e){setError((e as Error).message);}finally{setBusy(false);}}
 return <section className="plan-business-editor" aria-label="申报前策略比较">
 <EnergyOfferSearch pid={planId} revision={[revision,state?.draft?.id].join(':')} changed={changed}/>
 {data.data?.eligible&&data.data.can_write&&(state?.editable||strategy&&!strategy.parameters.deviation_terms)&&<div className="plan-business-grid">
 <label>偏差容忍比例<input type="number" step="any" min="0" max="1" value={tolerance} onChange={e=>setTolerance(e.target.value)}/></label>
 <label>偏差扣款乘数<input type="number" step="any" min="0" value={multiplier} onChange={e=>setMultiplier(e.target.value)}/></label>
 <label><input type="checkbox" checked={separate} onChange={e=>setSeparate(e.target.checked)}/>费用未含偏差扣款</label>
 <p>{incomplete?'请填齐两项条件并确认费用范围。':'留空不计扣款。旧策略补算只作敏感性分析。'}</p></div>}
 {data.data?.eligible&&data.data.can_write&&state?.editable&&<><div className="plan-business-grid">
 <label>现行基准方案<BusinessSelect aria-label="策略基准方案" value={baseline} onChange={e=>setBaseline(e.target.value)}><option value="">请选择同截止日前方案</option>{data.data.plans.map(r=><option key={r.id} value={r.id}>{r.name}</option>)}</BusinessSelect></label>
 <label>基准报量比例<input type="number" min="0" max="1" step="any" aria-label="基准报量比例" value={ratio} onChange={e=>setRatio(e.target.value)}/></label>
 <label>价差调整比例<input type="number" min="0" max="1" step="any" aria-label="价差调整比例" value={adjust} onChange={e=>setAdjust(e.target.value)}/></label>
 <label>每段电量上限 · MWh<input type="number" min="0" step="any" aria-label="策略电量上限" value={cap} onChange={e=>setCap(e.target.value)}/></label>
 <label>单位费用 · 本币种/MWh<input type="number" min="0" step="any" aria-label="策略明确费用" value={fee} onChange={e=>setFee(e.target.value)}/></label>
 <label>成交假设<select aria-label="策略成交假设" value={fill} onChange={e=>setFill(e.target.value)}><option value="">请选择</option><option value="all_accepted">固定报量全部接受</option><option value="price_taker">按已保存分段报价与实际日前价匹配</option></select></label>
 <label>候选排序<BusinessSelect aria-label="候选排序" value={objective} onChange={e=>{rank(e.target.value);confirm(false);}}><option value="feasible">只列可行方案</option><option value="worst_then_mean">优先保障最差情景</option><option value="mean_then_worst">优先提高情景均值</option></BusinessSelect></label>
 </div>
 <details><summary>报量与报价约束（选填）</summary><div className="plan-business-grid">{constraints.map(([k,title])=><label key={k}>{title}<input type="number" step="any" min={k==='min_cash'?undefined:0} value={termsInput[k]??''} onChange={e=>{changeLimits({...termsInput,[k]:e.target.value});confirm(false);}}/></label>)}</div></details>
 {custom&&<label><input type="checkbox" checked={confirmed} onChange={e=>confirm(e.target.checked)}/>确认本版排序和约束，随策略保存</label>}
 <button type="button" disabled={busy||custom&&!confirmed||incomplete||!baseline||!ratio.trim()||!adjust.trim()||!cap.trim()||!fee.trim()||!fill||reason.trim().length<3} onClick={()=>void send()}>冻结三组策略</button></>}
 {data.data&&!data.data.eligible&&<p>已成交持仓保持固定，申报前报量策略在日前方案中生成。</p>}
 {strategy&&<><label>冻结策略<BusinessSelect aria-label="冻结策略版本" value={strategy.id} onChange={e=>{setChosen(e.target.value);setChosenReplay('');setPage(0);setTolerance('');setMultiplier('');setSeparate(false);}}>{data.data?.sets.map(r=><option key={r.id} value={r.id}>{r.created_at.slice(0,19).replace('T',' ')} UTC</option>)}</BusinessSelect></label><table className="plan-business-table"><thead><tr><th>时段 · UTC</th><th>现行报量</th><th>更换功率后</th><th>电价协同后</th></tr></thead><tbody>{strategy.rows.slice(page*5,page*5+5).map(r=><tr key={r.start}><th>{r.start.slice(11,16)}</th>{['baseline','power_only','coupled'].map(k=><td key={k}>{businessNumber(r[k as 'baseline'])} MWh</td>)}</tr>)}</tbody></table><Pages page={page} pages={Math.max(1,Math.ceil(strategy.rows.length/5))} total={strategy.rows.length} set={setPage}/>
 {strategy.same_round===false?<p role="status">基准来自其他轮次，原回执保留。请按本轮基准重新冻结策略。</p>:data.data?.can_write&&<><label>回放观察截止 · UTC<input type="datetime-local" step="1" aria-label="策略回放观察截止" value={observed} onChange={e=>setObserved(e.target.value)}/></label><button type="button" disabled={busy||(incomplete&&!strategy.parameters.deviation_terms)||!observed||reason.trim().length<3} onClick={()=>void send(true)}>按已结束共同样本回放</button></>}</>}
 <label>策略或评价依据<input aria-label="策略比较依据" maxLength={1200} value={reason} onChange={e=>setReason(e.target.value)}/></label>
 {evaluations.length>1&&<label>已保存回放<BusinessSelect aria-label="回放版本" value={evaluation?.id||''} onChange={e=>setChosenReplay(e.target.value)}>{evaluations.map((v,i)=><option key={v.id} value={v.id}>第{evaluations.length-i}次 · {v.observed_until.slice(0,16).replace('T',' ')} UTC · {v.deviation_terms?'计偏差扣款':v.replay_protocol?'未计偏差扣款':'历史口径'}</option>)}</BusinessSelect></label>}
 {evaluation&&<><h3>共同样本 {evaluation.count} 个区间</h3><dl className="plan-business-contract">{order.map(k=><div key={k}><dt>{{baseline:'现行基准',power_only:'仅更换功率',coupled:'电价协同'}[k]}</dt><dd>{businessNumber(evaluation.totals[k])} {evaluation.currency==='CNY'?'人民币':'美元'}</dd></div>)}{Object.entries(evaluation.differences).map(([k,v])=><div key={k}><dt>{{power:'功率分步增量',price_strategy:'电价策略增量',total:'总差额'}[k]}</dt><dd>{businessNumber(v)}</dd></div>)}</dl>{!evaluation.replay_protocol?<p>旧版曾将负功率按零计量，金额需用原策略重新回放。</p>:<>
 <p>可比电量 {businessNumber(evaluation.actual_quantity)} MWh · 排除负功率 {evaluation.excluded.filter(x=>x.raw_power!=null).length} 段 · 其他缺项 {evaluation.excluded.filter(x=>x.raw_power==null).length} 段</p>
 {evaluation.deviation_terms&&<p>容忍比例 {businessNumber(evaluation.deviation_terms.tolerance*100)}% · 扣款乘数 {businessNumber(evaluation.deviation_terms.multiplier)}</p>}
 <table className="plan-business-table"><thead><tr><th>策略</th><th>研究毛额</th><th>明确费用</th><th>偏差扣款</th><th>参考额 · 美元/MWh</th></tr></thead>
 <tbody>{Object.entries(evaluation.breakdown||{}).sort(([a],[b])=>order.indexOf(a)-order.indexOf(b)).map(([k,v])=><tr key={k}><th>{{baseline:'现行基准',power_only:'仅更换功率',coupled:'电价协同'}[k]}</th><td data-label="毛额">{businessNumber(v.gross)}</td><td data-label="费用">{businessNumber(v.cost)}</td><td data-label="偏差扣款">{v.deviation_cost==null?'未计':businessNumber(v.deviation_cost)}</td><td data-label="每兆瓦时">{businessNumber(evaluation.per_mwh[k])}</td></tr>)}</tbody></table>
 {evaluation.per_mwh_change&&<p>每兆瓦时增量 {businessNumber(evaluation.per_mwh_change.difference)} 美元 · {evaluation.per_mwh_change.relative_signed==null||evaluation.per_mwh_change.relative_absolute==null?'基准或电量为零，未算相对变化':<>以基准原值为分母 {businessNumber(evaluation.per_mwh_change.relative_signed*100)}% · 以基准绝对值为分母 {businessNumber(evaluation.per_mwh_change.relative_absolute*100)}%</>}</p>}</>}<p>{evaluation.qualification}</p></>}
 {(error||data.error)&&<p role="alert" className="energy-error">{error||data.error}</p>}
 </section>;
}

