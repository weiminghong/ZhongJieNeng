import {useEffect,useState} from 'react';
import {fmt} from './api';
import {Pages} from './EnergyDetail';
import type {Line} from './EnergyCharts';
import type {EContext} from './energyTypes';

type Props={ctx:EContext;selected:string;choose:(start:string)=>void;unit:string;lines:Line[]};

// Show the exact plotted series, including their own actual-visibility and missing-value rules.
export default function EnergyForecastReadings({ctx,selected,choose,unit,lines}:Props) {
 const size=5;
 const index=ctx.points.findIndex(point=>point.start===selected);
 const selectedPage=Math.max(0,Math.floor(index/size));
 const [page,setPage]=useState(selectedPage);
 useEffect(()=>{setPage(selectedPage);},[selected,selectedPage]);
 if(!lines.length)return null;
 const pages=Math.max(1,Math.ceil(ctx.points.length/size)),current=Math.min(page,pages-1),offset=current*size;
 return <section className="mq-readings" aria-label="分时预测">
  <header><h2>分时预测</h2><span>{unit}</span></header>
  <table>
   <thead><tr><th scope="col">时段 · UTC</th>{lines.map(line=><th scope="col" key={line.name}>{line.name}</th>)}</tr></thead>
   <tbody>{ctx.points.slice(offset,offset+size).map((point,i)=>
    <tr key={point.start} aria-selected={point.start===selected}>
     <th scope="row"><button type="button" className="energy-text-button" aria-pressed={point.start===selected} onClick={()=>choose(point.start)}>{point.start.slice(11,16)}–{point.end.slice(11,16)==='00:00'?'24:00':point.end.slice(11,16)}</button></th>
     {lines.map(line=><td key={line.name} data-label={line.name}>{fmt(line.values[i+offset])}</td>)}
    </tr>)}</tbody>
  </table>
  {pages>1&&<Pages page={current} pages={pages} total={ctx.points.length} set={setPage}/>}
 </section>;
}
