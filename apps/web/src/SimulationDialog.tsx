import {useEffect,useRef,type ReactNode} from 'react';
import {createPortal} from 'react-dom';
export default function SimulationDialog({title,close,children}:{title:string;close:()=>void;children:ReactNode}){
 const ref=useRef<HTMLDialogElement>(null);
 useEffect(()=>{const before=document.activeElement as HTMLElement;const dialog=ref.current;dialog?.showModal();return()=>{dialog?.close();before?.focus();};},[]);
 return createPortal(<dialog ref={ref} aria-label={title} className="simulation-dialog" onCancel={close}><header><h2>{title}</h2><button type="button" onClick={close} aria-label="关闭弹窗">关闭</button></header>{children}</dialog>,document.body);
}
