import type {ReactNode} from 'react';

export default function EnergyPanel({title,description,actions,children,className=''}:{title:string;description?:string;actions?:ReactNode;children:ReactNode;className?:string}){
 return <section className={'energy-reading-panel '+className}><header><div><h3>{title}</h3>{description&&<p>{description}</p>}</div>{actions&&<div className="energy-panel-actions">{actions}</div>}</header><div className="energy-panel-body">{children}</div></section>;
}
