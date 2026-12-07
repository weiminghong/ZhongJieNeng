export type ErrorInput={predicted:number|null;actual:number|null;baseline?:number|null};
const finite=(value:unknown):value is number=>typeof value==='number'&&Number.isFinite(value);
export function errorMetrics(rows:ErrorInput[]){
 const paired=rows.filter(row=>finite(row.predicted)&&finite(row.actual));
 const errors=paired.map(row=>row.predicted!-row.actual!);
 const n=errors.length,mae=n?errors.reduce((s,e)=>s+Math.abs(e),0)/n:null;
 const common=paired.filter(row=>finite(row.baseline));
 const baselineMae=common.length?common.reduce((s,r)=>s+Math.abs(r.baseline!-r.actual!),0)/common.length:null;
 const commonMae=common.length?common.reduce((s,r)=>s+Math.abs(r.predicted!-r.actual!),0)/common.length:null;
 return {count:n,total:rows.length,missingPrediction:rows.filter(r=>!finite(r.predicted)).length,
  missingActual:rows.filter(r=>finite(r.predicted)&&!finite(r.actual)).length,mae,
  rmse:n?Math.sqrt(errors.reduce((s,e)=>s+e*e,0)/n):null,bias:n?errors.reduce((s,e)=>s+e,0)/n:null,
  commonCount:common.length,baselineMae,commonMae,
  improvementPercent:baselineMae!==null&&baselineMae>0&&commonMae!==null?(baselineMae-commonMae)/baselineMae*100:null,
  errors:rows.map(row=>finite(row.predicted)&&finite(row.actual)?row.predicted-row.actual:null)};
}
