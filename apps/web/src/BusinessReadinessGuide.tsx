import {useResource} from './api';
import {Status} from './components';
import {CircleCheck,Clock3} from 'lucide-react';
import {businessText} from './presentation';
type Ready={prediction_inputs:{can_predict:boolean;summary:string;notice:string};observations:{summary:string};settlement:{can_settle:boolean;summary:string;notice:string};notice:string};
export default function BusinessReadinessGuide({params,revision,hasPrediction,navigate}:{params:URLSearchParams;revision:string;hasPrediction:boolean;navigate:(tab:string)=>void}){
 const r=useResource<Ready>('/api/v1/workspace/data-readiness?'+params,revision);
 return <section className="workspace-readiness" aria-label="当前资料能做哪一步"><Status loading={r.loading} error={r.error}/>{r.data&&<div className="workspace-readiness-items">
  <div>{r.data.prediction_inputs.can_predict?<CircleCheck size={17}/>:<Clock3 size={17}/>}<div><strong>预测输入 · {r.data.prediction_inputs.can_predict?'可运行':'需核对'}</strong><span title={businessText(r.data.prediction_inputs.summary)}>{businessText(r.data.prediction_inputs.summary)}</span></div><button onClick={()=>navigate('forecast')}>核对</button></div>
  <div>{hasPrediction?<CircleCheck size={17}/>:<Clock3 size={17}/>}<div><strong>研究方案 · {hasPrediction?'已选功率预测':'先选光伏日前预测'}</strong><span>{hasPrediction?'继续绑定同口径价格与方案参数':'从同日总览选择保存版本'}</span></div><button onClick={()=>navigate(hasPrediction?'plan':'forecast')}>继续</button></div>
  <div>{r.data.settlement.can_settle?<CircleCheck size={17}/>:<Clock3 size={17}/>}<div><strong>历史核算 · {r.data.settlement.can_settle?'有可对齐小时':'等待完整输入'}</strong><span title={r.data.settlement.summary}>{r.data.settlement.summary}</span></div><button disabled={!r.data.settlement.can_settle} onClick={()=>navigate('settlement')}>查看</button></div>
 </div>}</section>;
}
