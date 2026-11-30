import {useState} from 'react';
import {fmt,stamp,time,useResource} from './api';
import {Panel,Status} from './components';
import {businessText} from './presentation';
type Task={task:string;name:string;unit:string;expected_points:number;predicted_points:number;actual_points:number;record_id:string|null;model_id:string|null;model_name:string|null;created_at:string|null;minimum:number|null;maximum:number|null;state:string;reason:string;points:{start:string;predicted:number|null;actual:number|null}[]};
export default function DailyForecasts({source,date,mode,until,revision,open}:{source:string;date:string;mode:string;until:string;revision:string;open:(task:Task)=>void}){
 const [at,setAt]=useState('12:00');const q=new URLSearchParams({source_key:source,trading_date:date,mode,until});
 const r=useResource<{date:string;tasks:Task[];notice:string}>(date?'/api/v1/workspace/daily-forecasts?'+q:null,revision,15000);
 return <Panel title="同一业务日 · 功率、电价与价差结果" subtitle="六项任务在同一日期核对；选择某项后查看其保存版本及逐时段明细。"><Status loading={r.loading} error={r.error}/>{r.data&&<><p className="research-help">{r.data.notice}</p><div className="research-filters"><label>对照时段<input aria-label="同日预测对照时段" type="time" step={900} value={at} onChange={e=>setAt(e.target.value)}/></label><span>小时任务显示所在小时；功率为MW，价格和价差为元/MWh。</span></div><div className="daily-task-results">{r.data.tasks.map(t=>{const match=t.points.find(p=>t.expected_points===24?time(p.start).slice(0,2)===at.slice(0,2):time(p.start)===at);return <article key={t.task}><h3>{t.name}</h3><p>{t.model_name?businessText(t.model_name):'尚无保存结果'} · {t.predicted_points}/{t.expected_points} 个预测时段</p><p><strong>{at}：{fmt(match?.predicted,3)} {t.unit}</strong><br/>实际值：{fmt(match?.actual,3)} {t.unit}</p><p>预测范围：{fmt(t.minimum,3)} 至 {fmt(t.maximum,3)} {t.unit}</p>{t.created_at&&<p>保存时间：{stamp(t.created_at)}</p>}{t.reason&&<p>{businessText(t.reason)}</p>}<button onClick={()=>open(t)}>{t.record_id?'查看这份预测':'进入任务核对输入'}</button></article>;})}</div></>}</Panel>;
}
