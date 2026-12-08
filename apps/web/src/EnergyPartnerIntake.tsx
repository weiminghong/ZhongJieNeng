import {useResource} from './api';
import EnergyPanel from './EnergyPanel';
import './styles/energy-meeting-requirements.css';

type Status={streams:{name:string;purpose:string;model_input:boolean;state:string;missing:string[]}[];model:{model:string|null;state:string;ready:boolean};boundary:string;existing_weather:string;rsi:string};
export default function EnergyPartnerIntake(){
 const status=useResource<Status>('/api/v1/energy/data/integration-status',0,30000);
 return <section className="energy-partner-intake" aria-label="合作方接入预留"><header><h2>合作方接入</h2></header>
  {status.error?<p role="alert" className="energy-error">{status.error}</p>:!status.data?<p role="status">正在读取接入状态…</p>:<>
   <div className="energy-partner-streams">{status.data.streams.map(stream=><EnergyPanel key={stream.name} title={stream.name} actions={<span className="energy-status">{stream.state}</span>}><dl><div><dt>用途</dt><dd>{stream.model_input?'预测输入':'媒体管理'}</dd></div></dl><h4>缺项</h4><ul>{stream.missing.map(item=><li key={item}>{item}</li>)}</ul></EnergyPanel>)}</div>
   <EnergyPanel className="energy-agent-readiness" title="模型服务"><dl><div><dt>模型</dt><dd>{status.data.model.model||'未配置'}</dd></div><div><dt>状态</dt><dd>{status.data.model.state}</dd></div></dl></EnergyPanel>
  </>}
 </section>;
}