import {useState,type ReactNode} from 'react';
import EnergyDialog from './EnergyDialog';
import './styles/energy-disclosure.css';

/** Auxiliary details open outside document flow, preserving the current view. */
export default function EnergyDisclosure({title,children,wide=false,onOpen}:{title:string;children:ReactNode;wide?:boolean;onOpen?:()=>void}){
 const [open,setOpen]=useState(false);
 return <span className="energy-disclosure"><button type="button" className="energy-text-button" aria-haspopup="dialog" aria-expanded={open} onClick={()=>{onOpen?.();setOpen(true);}}>{title}</button>{open&&<EnergyDialog title={title} wide={wide} close={()=>setOpen(false)}><div className="energy-disclosure-content" onClick={event=>{if(event.target instanceof Element&&event.target.closest('[data-dialog-close]'))setOpen(false);}}>{children}</div></EnergyDialog>}</span>;
}
