import {fmt} from './api';
import type {EContext} from './energyTypes';
import {siteLiveSummary} from './energySiteLiveSummary';
import './styles/energy-replay-summary.css';

export default function EnergyReplaySummary({ctx,layout='map'}:{ctx:EContext|null;layout?:'map'|'overview'}){
 const summary=siteLiveSummary(ctx);
 const powerPeriod=summary.powerStart&&summary.powerEnd?summary.powerStart.slice(11,16)+'—'+summary.powerEnd.slice(11,16):'';
 return <section className="energy-replay-summary" data-layout={layout} aria-label="当前业务摘要">
  <dl>
   <div data-replay-metric="power"><dt title={'与业务总览同口径的小时出力参考；'+powerPeriod+'，不是所选电厂实发'}>出力参考</dt><dd>{summary.power===null?summary.pending:<>{fmt(summary.power)} <span>MW</span></>}</dd></div>
   <div data-replay-metric="energy"><dt title="与业务总览相同：负功率按0比较，对完整已揭示小时的比较出力积分估算；不是原始有符号功率合计，也不是电表计量">累计估算电量</dt><dd>{summary.energy===null?summary.pending:<>{fmt(summary.energy)} <span>MWh</span></>}</dd></div>
  </dl>
 </section>;
}
