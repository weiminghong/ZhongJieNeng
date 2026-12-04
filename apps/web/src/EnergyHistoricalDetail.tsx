import {useState} from 'react';
import EnergyInputDialog, {type InputSelection} from './EnergyInputDialog';
import EnergySelectedMetrics from './EnergySelectedMetrics';
import type {EContext,Module} from './energyTypes';

export default function EnergyHistoricalDetail({ctx,start,module,initialTab='point'}:{ctx:EContext;start:string;module:Module;measure?:'level'|'spread';initialTab?:'point'|'inputs'}){
 const capture=():InputSelection=>({sourceId:ctx.source_id,module,start,runId:ctx.coverage.find(item=>item.key===module)?.run_id??null,bundleId:ctx.bundle_id,recordKind:'history'});
 const [input,setInput]=useState<InputSelection|null>(()=>initialTab==='inputs'?capture():null);
 return <EnergySelectedMetrics ctx={ctx} start={start} module={module} kind="history" warnings={[]} loading={false} error="" openInputs={()=>setInput(capture())}>{input&&<EnergyInputDialog selection={input} close={()=>setInput(null)}/>}</EnergySelectedMetrics>;
}
