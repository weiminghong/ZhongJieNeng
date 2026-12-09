import {businessText} from './presentation';
import {useEffect,useId,useRef,type ReactNode} from 'react';
import {createPortal} from 'react-dom';
import {X} from 'lucide-react';
export default function EnergyDialog({title,description,close,children,wide=false,footer,className=''}:{title:string;description?:string;close:()=>void;children:ReactNode;wide?:boolean;footer?:ReactNode;className?:string}){
 const ref=useRef<HTMLDialogElement>(null),closeButton=useRef<HTMLButtonElement>(null),id=useId();
 useEffect(()=>{const before=document.activeElement as HTMLElement|null,overflow=document.body.style.overflow;document.body.style.overflow='hidden';ref.current?.showModal();closeButton.current?.focus();return()=>{ref.current?.close();document.body.style.overflow=overflow;if(before?.isConnected)before.focus({preventScroll:true});};},[]);
 return createPortal(<dialog className={'energy-dialog'+(wide?' energy-dialog-wide':'')+(className?' '+className:'')} ref={ref} aria-labelledby={id} aria-describedby={description?id+'-description':undefined} onCancel={e=>{e.preventDefault();close();}}><header><div><h2 id={id}>{businessText(title)}</h2>{description&&<p id={id+'-description'}>{businessText(description)}</p>}</div><button ref={closeButton} type="button" onClick={close} aria-label="关闭弹窗"><X size={17}/><span>关闭</span></button></header><div className="energy-dialog-content">{children}</div>{footer&&<footer className="energy-dialog-footer">{footer}</footer>}</dialog>,document.body);
}
