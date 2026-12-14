import {fmt} from './api';
import {businessText} from './presentation';
import {hour,isNumber,type WorkbenchPlan,type WorkbenchPoint} from './energyPlanWorkbenchState';
import type {Evidence} from './energyTypes';

export function factName(f:Evidence){
 return businessText(f.name).replace(/^\d{2}:\d{2} UTC\s*·\s*/,'');
}
export function factValue(f:Evidence){
 if(isNumber(f.value))return fmt(f.value,f.unit==='份'?0:2)+' '+f.unit;
 const values=Object.entries(f.condition_values??{}).flatMap(([label,v])=>
  /[\u4e00-\u9fff]/.test(label)&&isNumber(v?.value)?[businessText(label)+' '+fmt(v.value)+' '+businessText(v.unit||'')]:[]);
 return values.join('　')||businessText(f.text||'');
}

// Only compare points identified by this item's own references.
export function reading(plan:WorkbenchPlan,refs:Evidence[]){
 if(refs.some(f=>f.background_only))return '';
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
