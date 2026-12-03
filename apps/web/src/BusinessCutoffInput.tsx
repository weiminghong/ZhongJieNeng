import {useEffect,useId,useState} from 'react';
import {cutoffLocal,validBusinessCutoff} from './simulationTime';

export default function BusinessCutoffInput({value,onChange,day,min,max}:{value:string;onChange:(value:string)=>void;day:string;min?:string;max?:string}){
 const current=cutoffLocal(value),[draft,setDraft]=useState(current),[error,setError]=useState(''),id=useId();
 useEffect(()=>{setDraft(current);setError('');},[current]);
 const initialError=day&&!validBusinessCutoff(current)?'当前查看时间无效，请选择完整日期及00、15、30或45分。':'';
 const problem=error||initialError;
 return <span className="business-cutoff-input"><input aria-label="业务信息截止" aria-invalid={!!problem} aria-describedby={problem?id:undefined} type="datetime-local" step="900" min={min} max={max} value={draft} onChange={e=>{
  const next=e.target.value;setDraft(next);
  if(!validBusinessCutoff(next)){setError('请选择完整日期及00、15、30或45分；当前数据范围保持不变。');return;}
  if(min&&next<min||max&&next>max){setError('该时间超出当前模拟输入范围，请在允许范围内选择；当前数据范围保持不变。');return;}
  setError('');onChange(next);
 }}/>{problem&&<span id={id} className="business-cutoff-error" role="alert">{problem}{!!day&&!min&&!max&&<button type="button" onClick={()=>{const next=day+'T12:00';setDraft(next);setError('');onChange(next);}}>按业务日12:00查看</button>}</span>}</span>;
}
