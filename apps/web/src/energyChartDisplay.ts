import type {Line} from './EnergyCharts';

export const chartViews = [
 ['band','差异带'], ['step','分时阶梯'], ['night','深色行情'],
 ['tracks','分行走势'], ['heat','时段热力图'], ['distance','逐时哑铃图'],
] as const;
export type ChartView=typeof chartViews[number][0];
export const chartViewKey='cecep-energy-chart-view';
export function savedChartView():ChartView {
 try{
  const stored=sessionStorage.getItem(chartViewKey);
  return chartViews.find(([key])=>stored===key)?.[0]??'band';
 }catch{return 'band';}
}
export const finite=(v:unknown):v is number=>typeof v==='number'&&Number.isFinite(v);
export type SeriesRow=Pick<Line,'name'|'values'> & {role:string;symbol?:'ring'|'dot'|'diamond'|'square'};
export function lineColor(l:Line){
 return l.tone?'chart-'+l.tone:({actual:'chart-actual',reference:'chart-baseline',model:'chart-model',human:'chart-human',residual:'chart-residual'}[l.style||'model']);
}
export function plotColor(l:Line,view?:ChartView){
 if(!view)return lineColor(l);
 if(view==='night'){
  if(l.style==='actual')return 'chart-observed';
  if(l.style==='reference')return l.tone==='price'?'chart-fall':'chart-night-text';
  return 'chart-rise';
 }
 if(l.style==='actual')return view==='step'?'chart-step-point':'chart-actual';
 if(l.style==='model')return view==='step'?'chart-step':'chart-model';
 return lineColor(l);
}
export function profileRows(lines:Line[]):SeriesRow[]{
 return lines.map(l=>({name:l.name,values:l.values,role:plotColor(l,'band'),symbol:l.style==='actual'?'diamond':l.style==='reference'?l.tone==='price'?'square':'ring':'dot'}));
}
export function axisRange(rows:SeriesRow[]){
 let lo=Infinity,hi=-Infinity;
 for(const row of rows)for(const v of row.values)if(finite(v)){lo=Math.min(lo,v);hi=Math.max(hi,v);}
 if(!finite(lo)||!finite(hi))return null;
 const pad=lo===hi?(Math.abs(lo)*.1||1):(hi-lo)*.04;
 return {lo,hi,start:lo-pad,end:hi+pad,position:(value:number)=>100*(value-lo+pad)/(hi-lo+2*pad)};
}

export function timelineRuns(values:(number|null)[]){
 const runs:number[][]=[];
 values.forEach((v,i)=>{
  if(!finite(v))return;
  if(!finite(values[i-1]))runs.push([]);
  runs[runs.length-1].push(i);
 });
 return runs;
}

// Only use a designated baseline and model. A clearing price or an earlier run is a different series.
export function comparisonPair(lines:Line[],intraday:boolean,spread:boolean){
 if(spread)return null;
 const model=lines.find(row=>row.style==='model');
 const baseline=intraday?lines.find(row=>row.style==='reference'&&row.name==='日前基线'):model;
 const revised=intraday?model:lines.find(row=>row.style==='actual');
 if(!baseline||!revised||!baseline.values.some((v,i)=>finite(v)&&finite(revised.values[i])))return null;
 return {before:baseline.values,after:revised.values};
}
export type SeriesPair=NonNullable<ReturnType<typeof comparisonPair>>;

export function bandSegments(pair:SeriesPair){
 const segments:number[][]=[];
 for(let i=1;i<pair.before.length;i++){
  const values=[pair.before[i-1],pair.before[i],pair.after[i],pair.after[i-1]];
  if(values.every(finite))segments.push([i-1,...values]);
 }
 return segments;
}
export function priceSteps(parts:{quantity:string;price:string}[]){
 let total=0;
 const values:[number,number][]=[];
 for(const part of parts){
  const width=Number(part.quantity),price=Number(part.price);
  if(!part.quantity.trim()||!part.price.trim()||!finite(width)||!finite(price)||width<0||!finite(total+width))return null;
  if(!width)continue;
  values.push([total,price],[total+=width,price]);
 }
 return total?{total,values}:null;
}
