import {Children,cloneElement,isValidElement,useEffect,useId,useRef,useState,type ReactNode,type SelectHTMLAttributes} from 'react';
import {createPortal} from 'react-dom';
import {businessText} from './presentation';

type Choice={value:string;label:string;group:string;disabled:boolean};
type Props=Omit<SelectHTMLAttributes<HTMLSelectElement>,'onChange'> & {onChange?:(event:{target:{value:string}})=>void;defaultGroup?:string;portal?:string};
function labelText(node:ReactNode):string{return Children.toArray(node).map(n=>typeof n==='string'||typeof n==='number'?String(n):isValidElement<{children?:ReactNode}>(n)?labelText(n.props.children):'').join('');}
export function businessOptions(children:ReactNode,group='',disabled=false):ReactNode[]{
 return Children.toArray(children).flatMap(node=>{
  if(!isValidElement<{children?:ReactNode;label?:string;disabled?:boolean;'data-group'?:string}>(node))return [];
  if(node.type==='option')return [cloneElement(node,{'data-group':node.props['data-group']||group,disabled:disabled||node.props.disabled},businessText(labelText(node.props.children)))];
  return businessOptions(node.props.children,node.type==='optgroup'?businessText(node.props.label||''):group,disabled||!!node.props.disabled);
 });
}
export default function BoundedSelect({value,children,onChange,disabled,id,'aria-label':label,defaultGroup='',className,portal}:Props){
 const generated=useId(),region=id||generated,button=useRef<HTMLButtonElement>(null),search=useRef<HTMLInputElement>(null);
 const [open,setOpen]=useState(false),[query,setQuery]=useState(''),[page,setPage]=useState(0),[group,setGroup]=useState(defaultGroup);
 const choices:Choice[]=businessOptions(children).filter(isValidElement).map(n=>{const p=n.props as {value?:string|number;children?:ReactNode;disabled?:boolean;'data-group'?:string};const text=labelText(p.children);return {value:p.value===undefined?text:String(p.value),label:businessText(text),disabled:!!p.disabled,group:businessText(p['data-group']||'')};});
 const selected=choices.find(c=>c.value===String(value??''));const groups=[...new Set(choices.map(c=>c.group).filter(Boolean))];
 const filtered=choices.filter(c=>(!group||c.group===group)&&c.label.toLocaleLowerCase().includes(query.trim().toLocaleLowerCase()));const pages=Math.max(1,Math.ceil(filtered.length/5));const current=Math.min(page,pages-1);
 useEffect(()=>{setOpen(false);setQuery('');setPage(0);},[disabled,value]);
 useEffect(()=>{if(open)search.current?.focus();},[open]);
 useEffect(()=>{if(!open)return;const close=(e:PointerEvent)=>{const target=e.target as Node;if(!button.current?.contains(target)&&!document.getElementById(region)?.contains(target))setOpen(false);};document.addEventListener('pointerdown',close);return()=>document.removeEventListener('pointerdown',close);},[open,region]);
 function choose(v:string){onChange?.({target:{value:v}});setOpen(false);button.current?.focus();}
 const content=open&&<span id={region} role="region" aria-label={(label||'业务记录')+'选择区'} className="bounded-picker-options" onKeyDown={e=>{if(e.key==='Escape'){e.preventDefault();setOpen(false);button.current?.focus();}}}>
   <input ref={search} type="search" aria-label={'搜索'+(label||'业务记录')} placeholder="按名称、日期或版本搜索" value={query} onChange={e=>{setQuery(e.target.value);setPage(0);}} onKeyDown={e=>{if(e.key==='Enter')e.preventDefault();}}/>
   {groups.length>0&&<span className="bounded-picker-groups">{['',...groups].map(g=><button type="button" key={g} aria-pressed={group===g} onClick={()=>{setGroup(g);setPage(0);}}>{g||'全部'}</button>)}</span>}
   <span className="bounded-picker-list">{filtered.slice(current*5,current*5+5).map((c,i)=><button key={c.value+':'+i} type="button" disabled={c.disabled} aria-pressed={c.value===String(value??'')} onClick={()=>choose(c.value)}>{c.label}{c.value===String(value??'')?' · 当前选择':''}</button>)}{!filtered.length&&<span role="status">没有匹配记录，请调整搜索或分组。</span>}</span>
   <span className="bounded-picker-pages"><button type="button" disabled={!current} onClick={()=>setPage(current-1)}>上一页</button><span aria-live="polite">{current+1} / {pages}页 · {filtered.length}项</span><button type="button" disabled={current+1>=pages} onClick={()=>setPage(current+1)}>下一页</button><button type="button" onClick={()=>{setOpen(false);button.current?.focus();}}>关闭选择区</button></span>
  </span>;
 return <span className={'bounded-picker '+(className||'')}>
  <button ref={button} type="button" className="bounded-picker-trigger" title={selected?.label} aria-label={label} aria-expanded={open} aria-controls={region} disabled={disabled} onClick={()=>{setOpen(v=>!v);setPage(0);}}><span>{selected?.label||'请选择'}</span><small>{open?'收起':'选择'}</small></button>
  {portal&&document.getElementById(portal)?createPortal(content,document.getElementById(portal)!):content}
 </span>;
}
