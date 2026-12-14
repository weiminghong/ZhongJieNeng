import {fmt} from './api';
import {businessText} from './presentation';
import {hour,isNumber,type WorkbenchPlan,type WorkbenchPoint} from './energyPlanWorkbenchState';
import type {Evidence} from './energyTypes';

export function factName(f:Evidence){
 return businessText(f.name).replace(/^\d{2}:\d{2} UTC\s*·\s*/,'');
}
export function factValue(f:Evidence){
 return isNumber(f.value)?fmt(f.value,f.unit==='份'?0:2)+' '+f.unit:businessText(f.text||'');
}

// Only compare points identified by this item's own references.
export function reading(plan:WorkbenchPlan,refs:Evidence[]){
 const stamps=new Set(refs.flatMap(f=>f.start?[Date.parse(f.start)]:[]));
 const bound=plan.points.filter(x=>stamps.has(Date.parse(x.start)));
 const p:WorkbenchPoint|undefined=bound.length===1?bound[0]:undefined;
 const has=(part:string)=>refs.some(f=>f.name.includes(part));
 if(p&&stamps.size===1){
  const at=hour(p.start)+' UTC　';
  if(isNumber(p.pv)&&isNumber(p.baseline_pv)&&refs.some(f=>f.unit==='MW')&&has('日前功率')){
   const d=p.pv-p.baseline_pv;
   return at+'日前 '+fmt(p.baseline_pv)+' → 方案 '+fmt(p.pv)+' MW，'+(d===0?'持平':(d>0?'上调 ':'下调 ')+fmt(Math.abs(d))+' MW');
  }
  if(has('两种价格加回参考不同')&&isNumber(p.model_price)&&isNumber(p.price_anchor?.business_value)){
   const price=p.price_anchor.business_value;
   return at+'按日前预测价计算 '+fmt(p.model_price)+'，按'+(p.price_anchor.kind==='cleared_day_ahead'?'日前出清价':'业务基准价')+'计算 '+fmt(price)+'，相差 '+fmt(Math.abs(price-p.model_price))+' 美元/MWh';
  }
  if(has('正出力对应负向价差')&&isNumber(p.pv)&&p.pv>0&&isNumber(p.spread)&&p.spread<0)
   return at+'方案功率 '+fmt(p.pv)+' MW，预计实时价低于日前价 '+fmt(-p.spread)+' 美元/MWh';
 }
 return refs.filter(f=>isNumber(f.value)).map(f=>(f.start?hour(f.start)+' ':'')+factName(f)+' '+factValue(f)).join('　');
}

// The checks below are questions about saved inputs, never approval decisions.
export function checkFocus(plan:WorkbenchPlan,refs:Evidence[]){
 const points=plan.points.filter(p=>refs.some(f=>f.start&&Date.parse(f.start)===Date.parse(p.start)));
 const p:WorkbenchPoint|undefined=points.length===1?points[0]:undefined;
 const has=(part:string)=>refs.some(f=>f.name.includes(part));
 if(p&&plan.purpose==='intraday'){
  if(has('日前功率')&&has('原始功率残差')&&isNumber(p.baseline_pv)&&isNumber(p.pv)&&p.pv!==p.baseline_pv){
   const action=p.pv<p.baseline_pv?'下调':'上调';
   return '本次'+action+'是否有最新出力和辐射观测支持？若走势不一致，先补查设备与调度记录。';
  }
  if(has('两种价格加回参考不同')&&p.price_anchor?.kind==='cleared_day_ahead'&&isNumber(p.price_anchor.value)&&isNumber(p.spread)){
   return '日前出清价 '+fmt(p.price_anchor.value)+' 美元/MWh。核实本时段应按出清价还是预测价计算实时参考。';
  }
  if(has('正出力对应负向价差')&&isNumber(p.pv)&&p.pv>0&&isNumber(p.spread)&&p.spread<0)
   return (refs.some(f=>f.start&&Date.parse(f.start)!==Date.parse(p.start))?hour(p.start)+' UTC 预测价差 '+fmt(p.spread)+' 美元/MWh。':'')+'若有日前成交，先对照成交量与预计上网电量，判断偏差方向。';
 }
 if(refs.some(f=>f.kind==='gap'&&f.text.includes('主体权益、适用核算规则与费用未齐')))return '待补主体权益、适用核算规则和费用明细，补齐后再核算金额。';
 return '';
}
