import EnergyInputDialog from './EnergyInputDialog';
import type {EContext,Module} from './energyTypes';

export default function EnergyForecastBasis({ctx,module,selected,choose}:{ctx:EContext;module:Module;selected:string;choose:(start:string)=>void}){
  const index=ctx.points.findIndex(point=>point.start===selected);
  if(index<0)return <section className="energy-section"><h2>预测依据</h2><p className="energy-empty">没有对应预测时段，请先在量价曲线上选择时段。</p></section>;
  const runId=ctx.coverage.find(item=>item.key===module)?.run_id||null;
  const selection={sourceId:ctx.source_id,module,start:selected,runId,simulationId:ctx.simulation?.id,bundleId:ctx.bundle_id,recordKind:ctx.simulation?'current' as const:'history' as const};
  return <EnergyInputDialog key={[ctx.source_id,module,selected,runId,ctx.simulation?.id||''].join('|')} inline selection={selection} close={()=>{}} actions={<nav className="energy-basis-time-nav" aria-label="预测依据时段"><button disabled={index<=0} onClick={()=>choose(ctx.points[index-1].start)}>上一时段</button><button disabled={index<0||index+1>=ctx.points.length} onClick={()=>choose(ctx.points[index+1].start)}>下一时段</button></nav>}/>;
}
