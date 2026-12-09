import {fmt} from './api';
import type {EContext} from './energyTypes';
import {siteLiveSummary} from './energySiteLiveSummary';
import './styles/energy-replay-summary.css';

export default function EnergyReplaySummary({ctx,layout='map'}:{ctx:EContext|null;layout?:'map'|'overview'}){
 const summary=siteLiveSummary(ctx);
 const powerPeriod=summary.powerStart&&summary.powerEnd?summary.powerStart.slice(11,16)+'—'+summary.powerEnd.slice(11,16):'';
 return <section className="energy-replay-summary" data-layout={layout} aria-label="CAISO NP15区域模拟摘要">
  <header><strong>CAISO NP15 区域模拟</strong><span>{summary.asOf?'已揭示至 '+summary.asOf.slice(11,16)+' · 北京时间':'本轮准备中'}</span></header>
  <dl>
   <div data-replay-metric="power"><dt title={'NP15区域已揭示小时的总览比较出力；'+powerPeriod+'，不是所选电厂实发'}>已揭示小时出力</dt><dd>{summary.power===null?summary.pending:<>{fmt(summary.power)} <span>MW</span></>}</dd></div>
   <div data-replay-metric="energy"><dt title="与业务总览相同：负功率按0比较，对完整已揭示小时的比较出力积分估算；不是原始有符号功率合计，也不是电表计量">累计估算电量</dt><dd>{summary.energy===null?summary.pending:<>{fmt(summary.energy)} <span>MWh</span></>}</dd></div>
  </dl>
 </section>;
}
