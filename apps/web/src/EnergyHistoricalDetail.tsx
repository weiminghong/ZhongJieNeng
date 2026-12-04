import {useState} from 'react';
import {fmt} from './api';
import EnergyInputDialog,{type InputSelection} from './EnergyInputDialog';
import {forecastReading,forecastUnit} from './energyForecastPresentation';
import {marketLocalLabel,utcRange} from './energyTimePresentation';
import type {EContext,Module} from './energyTypes';

export default function EnergyHistoricalDetail({ctx,start,module,measure,initialTab='point'}:{ctx:EContext;start:string;module:Module;measure?:'level'|'spread';initialTab?:'point'|'inputs'}){
 const point=ctx.points.find(item=>item.start===start),power=module.startsWith('pv'),intraday=module.endsWith('update'),priceLevel=module==='price_update'&&measure==='level';
 const capture=():InputSelection=>({sourceId:ctx.source_id,module,start,runId:ctx.coverage.find(item=>item.key===module)?.run_id??null,bundleId:ctx.bundle_id,recordKind:'history'});
 const [input,setInput]=useState<InputSelection|null>(()=>initialTab==='inputs'?capture():null);
 const reading=point?forecastReading(point,module):null,value=priceLevel?point?.predictions.price_update?.value??null:reading?.current??null;
 const actual=priceLevel?point?.actual_visible?point.observation_values?.rt_lmp??null:null:reading?.actual??null,unit=forecastUnit(module);
 return <aside className="energy-detail energy-detail-linked energy-historical-detail" aria-label="选中小时详情"><header className="energy-detail-heading"><h2>{point?utcRange(point.start,point.end).slice(11):start.slice(11,16)} <small>UTC</small></h2><p>市场当地 {marketLocalLabel(start)}</p></header><p className="energy-historical-record-tag">历史预测与实绩记录</p><dl className="energy-detail-hero"><div><dt>{module==='price_update'&&!priceLevel?'历史预测价差':intraday?'历史修订预测':'历史日前预测'}</dt><dd>{fmt(value)}</dd><small>{unit}</small></div><div><dt>实际观测</dt><dd>{fmt(actual)}</dd><small>{unit}</small></div></dl>{intraday&&<dl className="energy-forecast-equation"><div><dt>保存的日前基线</dt><dd>{fmt(reading?.baseline)} {unit}</dd></div>{power?<div><dt>模型原修正量</dt><dd>{fmt(reading?.correction)} {unit}</dd></div>:<div><dt>原模型加回价格</dt><dd>{fmt(point?.predictions.price_update?.value)} 美元/MWh</dd></div>}</dl>}<p className="energy-historical-point-note">历史同点偏差 {value!==null&&actual!==null?fmt(value-actual)+' '+unit:'缺少共同样本'}</p><footer className="energy-detail-actions"><button data-detail-entry="inputs" aria-label="历史预测输入与来源" onClick={()=>setInput(capture())}>历史预测输入与来源</button></footer>{input&&<EnergyInputDialog selection={input} close={()=>setInput(null)}/>}</aside>;
}
