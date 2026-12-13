export type AmountPolicy={decimals:string;mode:string;scope:string;basis:string};
export const emptyAmountPolicy:AmountPolicy={decimals:'',mode:'',scope:'',basis:''};
export default function EnergyAmountPolicy({value,set,busy}:{value:AmountPolicy|null;set:(v:AmountPolicy|null)=>void;busy:boolean}){
 return <section className="review-business-form" aria-label="金额舍入口径">
  <label><input type="checkbox" checked={!!value} disabled={busy} onChange={e=>set(e.target.checked?{...emptyAmountPolicy}:null)}/>按明确舍入口径核对账单</label>
  {value&&<div className="review-business-fields">
   <label>小数位数<input type="number" min="0" max="6" step="1" value={value.decimals} disabled={busy} onChange={e=>set({...value,decimals:e.target.value})}/></label>
   <label>舍入方式<select value={value.mode} disabled={busy} onChange={e=>set({...value,mode:e.target.value})}><option value="">请选择</option><option value="half_up">四舍五入</option><option value="half_even">五成双</option></select></label>
   <label>汇总层级<select value={value.scope} disabled={busy} onChange={e=>set({...value,scope:e.target.value})}><option value="">请选择</option><option value="row">每个时段</option><option value="day">按UTC日</option><option value="period">本次整期</option></select></label>
   <label>舍入依据<input value={value.basis} disabled={busy} maxLength={1200} onChange={e=>set({...value,basis:e.target.value})}/></label>
  </div>}
 </section>;
}
