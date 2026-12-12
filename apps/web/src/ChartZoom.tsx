import {createContext,useContext,useState,type ReactNode} from 'react';
import {Maximize2} from 'lucide-react';
import EnergyDialog from './EnergyDialog';

// A grouped chart owns the zoom action for its constituent plots, including inside a dialog.
const Owned=createContext(false);
export function ChartGroup({children}:{children:ReactNode}){
 return <Owned.Provider value>{children}</Owned.Provider>;
}

type Props={label:string;render:()=>ReactNode;corner?:boolean};
export default function ChartZoom({label,render,corner=false}:Props){
 const owned=useContext(Owned);
 const [open,setOpen]=useState(false);
 if(owned)return null;
 return <>
  <button type="button" className="chart-zoom-trigger" data-position={corner?'corner':'inline'} aria-label={'放大'+label}
   title={'放大'+label} aria-haspopup="dialog" onClick={()=>setOpen(true)}>
   <Maximize2 size={17} aria-hidden="true" strokeWidth={1.8}/>
  </button>
  {open&&<EnergyDialog wide title={label} className="plot-viewer" close={()=>setOpen(false)}>
   <ChartGroup><div className="plot-inspection">{render()}</div></ChartGroup>
  </EnergyDialog>}
 </>;
}
