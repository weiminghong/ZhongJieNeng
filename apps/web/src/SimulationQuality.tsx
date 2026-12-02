import {useState,type CSSProperties} from 'react';
type Row={slot:number;visible:boolean;values:Record<string,string|null>};
type Group={id:string;name:string;fields:{key:string;name:string}[]};
const uses:Record<string,string>={renewable:'历史光伏参与两类出力模型，风电历史参与光伏日前模型。',load:'负荷历史参与光伏日前模型；联络线保留为背景。',other:'目前仅作供需背景，不自动进入现有权重。',pump:'仅作供需背景；原文件没有抽蓄预测列。',price:'历史价格参与价格、价差及部分光伏日前特征。',calendar:'用于同日历历史对照；模型周期项由日期时刻计算。'};

export function validSourceValue(key:string,value:string|null){
 const normalized=String(value??'').trim().toLowerCase();
 if(key==='holiday_flag'||key==='weekend_rest_flag')return ['1','0','true','false','是','否'].includes(normalized);
 return !['','nan','null','n/a','--'].includes(normalized)&&Number.isFinite(Number(normalized));
}
export function qualityHour(fields:Group['fields'],rows:Row[],hour:number,alignment?:{method:string;visible:boolean}){
 const interval=rows.filter(r=>(r.slot>>2)===hour),available=interval.filter(r=>r.visible);
 const bad=(r:Row,f:Group['fields'][number])=>!validSourceValue(f.key,r.values[f.key])&&!(f.key==='da_price'&&(!alignment?.visible||alignment?.method==='原生小时末单值'));
 const broken=available.find(r=>fields.some(f=>bad(r,f)));
 return {state:!available.length?'pending':broken?'missing':available.length<4?'partial':'valid',slot:broken?.slot??hour*4,missing:available.reduce((n,r)=>n+fields.filter(f=>bad(r,f)).length,0)};
}
export default function SimulationQuality({groups,rows,hours,choose}:{groups:Group[];rows:Row[];hours:{hour:number;method:string;visible:boolean}[];choose:(group:string,slot:number)=>void}){
 const [picked,setPicked]=useState('renewable');
 const visible=rows.filter(r=>r.visible),missing=groups.reduce((count,g)=>count+Array.from({length:24},(_,h)=>qualityHour(g.fields,rows,h,hours[h]).missing).reduce((a,b)=>a+b,0),0);
 return <section className="simulation-quality-map" aria-label="字段质量与时段定位"><header><h3>输入完整性</h3><span>{missing?'可见范围有 '+missing+' 个问题值待核对':'可见范围无未解释问题值'} · {visible.length}/96时段可见</span></header><div className="simulation-quality-grid" role="group" aria-label="字段组与小时质量分布"><span/>{Array.from({length:24},(_,hour)=><span key={hour}>{String(hour).padStart(2,'0')}</span>)}{groups.map(g=><div className="simulation-quality-line" key={g.id}><strong>{g.name}</strong>{Array.from({length:24},(_,hour)=>{
  const {state,slot}=qualityHour(g.fields,rows,hour,hours[hour]);
  const text={pending:'未到可见时刻',missing:'存在问题值',partial:'小时尚未完整',valid:'可用'}[state];
  const sparse=g.id==='price'&&hours[hour]?.method==='原生小时末单值';
  return <button key={hour} title={g.name+' '+String(hour).padStart(2,'0')+'时 · '+text+(sparse?' · 日前原生小时单值':'')} aria-label={g.name+' '+String(hour).padStart(2,'0')+'时 · '+text} className={'quality-cell quality-'+state} style={{'--quality-column':hour+2} as CSSProperties} onClick={()=>{setPicked(g.id);choose(g.id,slot);}}><span>{state==='missing'?'缺':state==='pending'?'待':state==='partial'?'部':'✓'}</span></button>;
 })}</div>)}</div><p><strong>{groups.find(g=>g.id===picked)?.name}</strong> · {uses[picked]} <span>缺：空值或无效原值 · 待：未可见 · 部：部分季度。合法零值、负值均保留。</span></p></section>;
}
