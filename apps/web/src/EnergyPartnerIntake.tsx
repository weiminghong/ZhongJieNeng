import {useResource} from './api';
import EnergyPanel from './EnergyPanel';
import './styles/energy-meeting-requirements.css';
type Status={streams:{name:string;purpose:string;model_input:boolean;state:string;missing:string[]}[];model:{model:string|null;state:string;ready:boolean};boundary:string;existing_weather:string;rsi:string};
export default function EnergyPartnerIntake(){
 const status=useResource<Status>('/api/v1/energy/data/integration-status',0,30000);
 return <section className="energy-partner-intake" aria-label="合作方接入预留"><header><h3>合作方数据接入</h3><p>分别预留媒体管理和预测产品接入，真实接口确认后联调。</p></header>
  {status.error?<p role="alert" className="energy-error">{status.error}</p>:!status.data?<p role="status">正在读取接入安排…</p>:<>
   <div className="energy-partner-streams">{status.data.streams.map(stream=><EnergyPanel key={stream.name} title={stream.name} actions={<span className="energy-status">{stream.state}</span>}><p>{stream.purpose}</p><p className="energy-partner-role">{stream.model_input?'模型使用链路：合作方输出日照产品，经对齐及质量核验后供我方预测模型使用。':'媒体管理链路：相机视频与图像由合作方处理，后续由统一系统保存和基础展示。'}</p><h5>对接时需确认</h5><ul>{stream.missing.map(item=><li key={item}>{item}</li>)}</ul></EnergyPanel>)}</div>
   <p className="energy-inventory-scope">{status.data.existing_weather} “日照”产品的实际物理量和单位待确认。</p>
   <EnergyPanel className="energy-agent-readiness" title="智能体运行条件"><dl><div><dt>服务器已配置模型</dt><dd>{status.data.model.model||'待核对'}</dd></div><div><dt>外部调用状态</dt><dd>{status.data.model.state}</dd></div></dl><p>读取配置不会调用模型服务。会议所述目标型号待核实后再安排升级。</p><h4>后续 RSI</h4><p>{status.data.rsi}</p></EnergyPanel>
  </>}
 </section>;
}
