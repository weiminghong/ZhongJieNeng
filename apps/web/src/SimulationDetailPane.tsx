import type {ReactNode} from 'react';
export default function SimulationDetailPane({title,close,children}:{title:string;close:()=>void;children:ReactNode}){
 return <section className="desktop-detail-pane" aria-label={title}><header><h2>{title}</h2><button onClick={close}>返回工作区</button></header>{children}</section>;
}
