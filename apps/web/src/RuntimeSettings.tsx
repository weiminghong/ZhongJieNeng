import BusinessTable from "./BusinessTable";
import {useResource} from './api';
import {Status} from './components';
import {businessText} from './presentation';
type SavedModel={id:string;name:string;task:string;task_name:string;unit:string;point_count:number;feature_labels:string[]};
export default function RuntimeSettings(){
 const models=useResource<{models:SavedModel[]}>('/api/v1/operations/models');
 return <section className="panel runtime-settings"><h2>已有模型与输入输出规格</h2><p className="muted">与预测分析使用同一批已保存模型。这里查看已保存模型与输入合同，不执行训练或改变主版本；预测需回到统一数据范围运行。</p><Status loading={models.loading} error={models.error}/><div className="table-wrap"><BusinessTable><thead><tr><th>已有模型</th><th>预测任务</th><th>输入规格</th><th>输出规格</th><th>操作</th></tr></thead><tbody>{models.data?.models.map(m=><tr key={m.id}><td>{businessText(m.name)}</td><td>{businessText(m.task_name)}</td><td>{m.feature_labels.length}项冻结特征</td><td>{m.point_count}个时段 · {m.unit}</td><td><a className="button" href={'/?'+new URLSearchParams({tab:'forecast',source:'market:shandong',task:m.task,ml_model:m.id})}>在已有数据中查看</a></td></tr>)}</tbody></BusinessTable></div>{!models.loading&&!models.error&&!models.data?.models.length&&<p className="research-empty">尚无可用的已保存模型。不会借用合成模型代替。</p>}</section>;
}
