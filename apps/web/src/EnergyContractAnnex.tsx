import {useState} from 'react';
import {Pages} from './EnergyDetail';

const fields={buyer:'购电方',seller:'售电方',grid:'输配电方',account:'用户户号',trading_unit:'交易单元',meter:'关口计量点',node:'结算节点',confirmation:'成交确认单号',clause:'交付条款位置'} as const;
type Row={start:string;end:string;quantity:number;price?:number};
export type Annex={mode:string;curve:Row[];bid_floor?:number;bid_cap?:number}&Record<keyof typeof fields,string>;
export type AnnexInput=Record<string,string>;
export function initialAnnex(a?:Annex):AnnexInput{
 if(!a)return {};
 const {curve,...values}=a;
 return {...Object.fromEntries(Object.entries(values).map(([k,v])=>[k,String(v)])),csv:curve.map(x=>[x.start,x.end,x.quantity,...(x.price==null?[]:[x.price])].join(',')).join('\n')};
}
export function packAnnex(input:AnnexInput){
 if(!input.mode)return undefined;
 const {csv,bid_floor,bid_cap,...values}=input;
 if(!csv?.trim())throw Error('请提供原件的完整分时曲线');
 const curve=csv.trim().split(/\r?\n/).map((raw,i)=>{
  const parts=raw.split(/[,，\t]/).map(s=>s.trim());
  if(![3,4].includes(parts.length)||parts.some(s=>!s)||parts.slice(2).some(s=>!Number.isFinite(Number(s))))throw Error('请核对曲线第 '+(i+1)+' 行的时间、电量和电价');
  const [start,end,q,price]=parts;
  return {start,end,quantity:Number(q),...(price!=null?{price:Number(price)}:{})};
 });
 return {...values,curve,...(bid_floor?.trim()?{bid_floor:Number(bid_floor)}:{}),...(bid_cap?.trim()?{bid_cap:Number(bid_cap)}:{})};
}
export function AnnexEntry({value,change,locked}:{value:AnnexInput;change:(v:AnnexInput)=>void;locked:boolean}){
 const put=(k:string,v:string)=>change({...value,[k]:v});
 return <section className="review-business-form"><h3>交付曲线与报价边界</h3>
 <label>合同交付方式<select value={value.mode||''} disabled={locked} onChange={e=>put('mode',e.target.value)}>
 <option value="">待补交付依据</option><option value="financial">差价合约，单独结算差额</option><option value="physical">实物另计，从可报电量扣除</option></select></label>
 {value.mode&&<><div className="review-business-fields">
 {Object.entries(fields).map(([key,name])=><label key={key}>{name}<input maxLength={180} value={value[key]||''} disabled={locked} onChange={e=>put(key,e.target.value)}/></label>)}
 {['bid_floor','bid_cap'].map((k,i)=><label key={k}>{i?'合同报价上限':'合同报价下限'}（可空，每 MWh）<input type="number" step="any" disabled={locked} value={value[k]||''} onChange={e=>put(k,e.target.value)}/></label>)}
 </div>
 <label>分时曲线 · 起止时间含时区，电量 MWh，选填单价 / MWh<textarea rows={5} aria-label="合同原件曲线" value={value.csv||''} disabled={locked} onChange={e=>put('csv',e.target.value)} placeholder="开始时间,结束时间,分时电量,分时固定价"/></label>
 </>}</section>;
}
export function AnnexDetails({data}:{data:Annex}){
 const [page,setPage]=useState(0);
 return <section className="plan-business-editor"><h3>{data.mode==='financial'?'差价合约':'实物交付另计'}</h3>
 <dl className="plan-business-contract">{Object.entries(fields).map(([k,n])=><div key={k}><dt>{n}</dt><dd>{data[k as keyof typeof fields]}</dd></div>)}<div><dt>报价范围</dt><dd>{data.bid_floor??'未约定'} 至 {data.bid_cap??'未约定'}</dd></div></dl>
 <table className="plan-business-table"><thead><tr><th>时段 · UTC</th><th>电量 MWh</th><th>分时单价</th></tr></thead><tbody>{data.curve.slice(page*5,page*5+5).map(r=><tr key={r.start}><th>{r.start.slice(0,16).replace('T',' ')} 至 {r.end.slice(11,16)}</th><td data-label="电量">{r.quantity}</td><td data-label="单价">{r.price??'按计价条款'}</td></tr>)}</tbody></table>
 <Pages page={page} pages={Math.ceil(data.curve.length/5)} total={data.curve.length} set={setPage}/></section>;
}
