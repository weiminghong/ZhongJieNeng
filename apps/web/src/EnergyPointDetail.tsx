import type {ComponentProps} from 'react';
import EnergyDetail from './EnergyDetail';
import EnergyHistoricalDetail from './EnergyHistoricalDetail';
import {isHistoricalRecord} from './energyRecordScope';

/** 历史只读详情与当前仿真操作分开，防止旧风险重新变成当前提醒。 */
export default function EnergyPointDetail(props:ComponentProps<typeof EnergyDetail>){
 return isHistoricalRecord(props.ctx)?<EnergyHistoricalDetail ctx={props.ctx} start={props.start} module={props.module} measure={props.measure} initialTab={props.initialTab}/>:<EnergyDetail {...props}/>;
}
