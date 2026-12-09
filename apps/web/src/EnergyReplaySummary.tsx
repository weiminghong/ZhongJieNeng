import {fmt} from './api';
import type {EContext} from './energyTypes';
import {siteLiveSummary} from './energySiteLiveSummary';
import './styles/energy-replay-summary.css';

export default function EnergyReplaySummary({ctx,layout='map',displayValues}:{ctx:EContext|null;layout?:'map'|'detail';displayValues?:{power:number|null;energy:number|null}|null}){
 const summary=displayValues?{...siteLiveSummary(null),...displayValues}:siteLiveSummary(ctx);
 const powerPeriod=summary.powerStart&&summary.powerEnd?summary.powerStart.slice(11,16)+'—'+summary.powerEnd.slice(11,16):'';
 return <section className="energy-replay-summary" data-layout={layout} aria-label="当前业务摘要">
  <dl>
   <div data-replay-metric="power"><dt>出力参考{layout==='detail'&&powerPeriod&&<time>{powerPeriod} UTC</time>}</dt><dd>{summary.power===null?summary.pending:<>{fmt(summary.power)} <span>MW</span></>}</dd></div>
   <div data-replay-metric="energy"><dt>累计估算电量{layout==='detail'&&summary.asOf&&<time>截至 {summary.asOf.slice(11,16)} UTC</time>}</dt><dd>{summary.energy===null?summary.pending:<>{fmt(summary.energy)} <span>MWh</span></>}</dd></div>
  </dl>
 </section>;
}
