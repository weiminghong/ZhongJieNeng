import {Children,Fragment,cloneElement,isValidElement,useContext,useState,type ReactNode,type ReactElement,type TableHTMLAttributes} from 'react';
import {TableContext} from './tableContext';
function rows(children:ReactNode):ReactNode[]{return Children.toArray(children).flatMap(node=>isValidElement<{children?:ReactNode}>(node)&&node.type===Fragment?rows(node.props.children):[node]);}
export default function BusinessTable({children,...props}:TableHTMLAttributes<HTMLTableElement>){
 const title=useContext(TableContext);const [page,setPage]=useState(0);const parts=Children.toArray(children);const bodies=parts.filter(n=>isValidElement(n)&&n.type==='tbody');const count=bodies.reduce<number>((n,node)=>n+rows((node as ReactElement<{children?:ReactNode}>).props.children).length,0);const pages=Math.max(1,Math.ceil(count/12)),current=Math.min(page,pages-1);let offset=0;
 const visible=parts.map(node=>{if(!isValidElement<{children?:ReactNode}>(node)||node.type!=='tbody')return node;const all=rows(node.props.children),start=Math.max(0,current*12-offset),end=Math.max(0,(current+1)*12-offset);offset+=all.length;return cloneElement(node,{},all.slice(start,end));});
 return <><table {...props}>{visible}</table>{pages>1&&<nav className="business-table-pages" aria-label={title+'表格翻页'}><button type="button" disabled={!current} onClick={()=>setPage(current-1)}>上一页记录</button><span aria-live="polite">第{current+1}页 / 共{pages}页 · {count}条记录</span><button type="button" disabled={current+1>=pages} onClick={()=>setPage(current+1)}>下一页记录</button></nav>}</>;
}
