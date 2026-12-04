import {businessText} from './presentation';
import {useEffect,useRef,type ReactNode} from 'react';
import {createPortal} from 'react-dom';
export default function EnergyDialog({title,close,children,wide=false}:{title:string;close:()=>void;children:ReactNode;wide?:boolean}){
 const ref=useRef<HTMLDialogElement>(null);useEffect(()=>{const before=document.activeElement as HTMLElement|null;ref.current?.showModal();return()=>{ref.current?.close();before?.focus();};},[]);
 return createPortal(<dialog className={'energy-dialog'+(wide?' energy-dialog-wide':'')} ref={ref} aria-label={businessText(title)} onCancel={e=>{e.preventDefault();close();}}><header><h2>{businessText(title)}</h2><button onClick={close} aria-label="关闭弹窗">关闭</button></header><div className="energy-dialog-content">{children}</div></dialog>,document.body);
}
