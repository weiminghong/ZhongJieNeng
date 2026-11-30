import {useResource} from './api';
import {Panel,Status} from './components';
import {businessText} from './presentation';
type Ready={prediction_inputs:{can_predict:boolean;summary:string;notice:string};observations:{summary:string};settlement:{can_settle:boolean;summary:string;notice:string};notice:string};
export default function BusinessReadinessGuide({params,revision,hasPrediction,navigate}:{params:URLSearchParams;revision:string;hasPrediction:boolean;navigate:(tab:string)=>void}){
 const r=useResource<Ready>('/api/v1/workspace/data-readiness?'+params,revision);
 return <Panel title="当前资料能做哪一步" subtitle="预测输入、实际值和价格分别判断；缺实绩不等于不能预测。"><Status loading={r.loading} error={r.error}/>{r.data&&<><div className="daily-task-results"><article><h3>1. 运行预测 · {r.data.prediction_inputs.can_predict?'可继续核验并运行':'输入或日期资格待处理'}</h3><p>{businessText(r.data.prediction_inputs.summary)}</p><button onClick={()=>navigate('forecast')}>查看模型输入与运行条件</button></article><article><h3>2. 保存研究方案 · {hasPrediction?'已有选定预测':'尚未选择保存预测'}</h3><p>{hasPrediction?'继续绑定同口径价格预测，并确认方案参数。':'先运行现有模型或选择一份保存预测。'}</p><button onClick={()=>navigate(hasPrediction?'plan':'forecast')}>{hasPrediction?'继续方案比较':'从同日总览选择光伏日前预测'}</button></article><article><h3>3. 历史核算 · {r.data.settlement.can_settle?'有可对齐小时':'等待预测、实绩或价格'}</h3><p>{r.data.observations.summary}</p><p>{r.data.settlement.summary}</p><button disabled={!r.data.settlement.can_settle} onClick={()=>navigate('settlement')}>查看方案与核算资料</button></article></div><p className="research-help">{r.data.settlement.notice}</p></>}</Panel>;
}
