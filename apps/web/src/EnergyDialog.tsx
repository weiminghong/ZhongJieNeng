import {businessText} from './presentation';
import {useEffect,useId,useRef,type ReactNode} from 'react';
import {createPortal} from 'react-dom';
import {X} from 'lucide-react';
let opened=0,previousOverflow='';
function lockDialogScroll(){
 if(!opened){previousOverflow=document.body.style.overflow;document.body.style.overflow='hidden';}
 opened++;
 return ()=>{opened--;if(opened===0)document.body.style.overflow=previousOverflow;};
}
export default function EnergyDialog({title,description,close,children,wide=false,footer,className=''}:{title:string;description?:string;close:()=>void;children:ReactNode;wide?:boolean;footer?:ReactNode;className?:string}){
 const ref=useRef<HTMLDialogElement>(null),closeButton=useRef<HTMLButtonElement>(null),id=useId();
 useEffect(()=>{
  const before=document.activeElement as HTMLElement|null,dialog=ref.current;
  if(!dialog)return;
  const unlock=lockDialogScroll();
  dialog.showModal();
  closeButton.current?.focus({preventScroll:true});
  return()=>{dialog.close();unlock();if(before?.isConnected)before.focus({preventScroll:true});};
 },[]);
 return createPortal(<dialog className={'energy-dialog'+(wide?' energy-dialog-wide':'')+(className?' '+className:'')} ref={ref} aria-labelledby={id} aria-describedby={description?id+'-description':undefined} onCancel={e=>{e.preventDefault();e.stopPropagation();close();}}><header><div><h2 id={id}>{businessText(title)}</h2>{description&&<p id={id+'-description'}>{businessText(description)}</p>}</div><button ref={closeButton} type="button" onClick={close} aria-label="关闭弹窗"><X size={17}/><span>关闭</span></button></header><div className="energy-dialog-content">{children}</div>{footer&&<footer className="energy-dialog-footer">{footer}</footer>}</dialog>,document.body);
}
