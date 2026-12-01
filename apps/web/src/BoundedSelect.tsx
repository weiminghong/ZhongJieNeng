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
export default function BoundedSelect({value,children,onChange,disabled,id,'aria-label':label,defaultGroup='',className}:Props){
 const generated=useId(),region=id||generated,button=useRef<HTMLButtonElement>(null),search=useRef<HTMLInputElement>(null),dialog=useRef<HTMLDialogElement>(null);
 const [open,setOpen]=useState(false),[query,setQuery]=useState(''),[page,setPage]=useState(0),[group,setGroup]=useState(defaultGroup),[title,setTitle]=useState(label||'选择业务记录');
 const choices:Choice[]=businessOptions(children).filter(isValidElement).map(n=>{const p=n.props as {value?:string|number;children?:ReactNode;disabled?:boolean;'data-group'?:string};const text=labelText(p.children);return {value:p.value===undefined?text:String(p.value),label:businessText(text),disabled:!!p.disabled,group:businessText(p['data-group']||'')};});
 const selected=choices.find(c=>c.value===String(value??''));const groups=[...new Set(choices.map(c=>c.group).filter(Boolean))];
 const filtered=choices.filter(c=>(!group||c.group===group)&&c.label.toLocaleLowerCase().includes(query.trim().toLocaleLowerCase()));const pages=Math.max(1,Math.ceil(filtered.length/5));const current=Math.min(page,pages-1);
 useEffect(()=>{setOpen(false);setQuery('');setPage(0);},[disabled,value]);
 useEffect(()=>{if(!open)return;const d=dialog.current;const overflow=document.body.style.overflow;document.body.style.overflow='hidden';d?.showModal();search.current?.focus();return()=>{d?.close();document.body.style.overflow=overflow;button.current?.focus();};},[open]);
 function show(){const parent=button.current?.closest('label');const text=parent?Array.from(parent.childNodes).filter(n=>!(n instanceof Element&&n.contains(button.current))).map(n=>n.textContent||'').join('').trim():'';setTitle(label||text||'选择业务记录');setQuery('');setPage(0);setGroup(defaultGroup&&groups.includes(defaultGroup)?defaultGroup:'');setOpen(true);}
 function choose(v:string){onChange?.({target:{value:v}});setOpen(false);}
 const content=open&&<dialog ref={dialog} id={region} aria-labelledby={region+'-title'} className="business-selection-dialog" onCancel={e=>{e.preventDefault();setOpen(false);}} onClick={e=>{e.stopPropagation();if(e.target===e.currentTarget){const r=e.currentTarget.getBoundingClientRect();if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)setOpen(false);}}}>
  <header className="selection-dialog-heading"><div><h2 id={region+'-title'}>{title}</h2><p>搜索并选择一项，选择后自动返回原页面。</p></div><button type="button" aria-label="关闭选择弹窗" onClick={()=>setOpen(false)}>关闭</button></header>
  <input ref={search} type="search" aria-label={'搜索'+title} placeholder="搜索名称、日期或版本" value={query} onChange={e=>{setQuery(e.target.value);setPage(0);}} onKeyDown={e=>{if(e.key==='Enter')e.preventDefault();}}/>
  {groups.length>0&&<div className="bounded-picker-groups" aria-label="选项分类">{['',...groups].map(g=><button type="button" key={g} aria-pressed={group===g} onClick={()=>{setGroup(g);setPage(0);}}>{g||'全部'}</button>)}</div>}
  <div className="bounded-picker-list">{filtered.slice(current*5,current*5+5).map((c,i)=><button key={c.value+':'+i} type="button" disabled={c.disabled} aria-pressed={c.value===String(value??'')} onClick={()=>choose(c.value)}><span>{c.label}</span>{c.value===String(value??'')&&<small>当前选择</small>}</button>)}{!filtered.length&&<p role="status">没有匹配记录，请调整搜索或分类。</p>}</div>
  <footer className="bounded-picker-pages"><button type="button" disabled={!current} onClick={()=>setPage(current-1)}>上一页</button><span aria-live="polite">第{current+1} / {pages}页 · {filtered.length}项</span><button type="button" disabled={current+1>=pages} onClick={()=>setPage(current+1)}>下一页</button></footer>
 </dialog>;
 return <span className={'bounded-picker '+(className||'')}><button ref={button} type="button" className="bounded-picker-trigger" title={selected?.label} aria-label={label} aria-haspopup="dialog" aria-expanded={open} aria-controls={region} disabled={disabled} onClick={show}><span>{selected?.label||'请选择'}</span><small aria-hidden="true">⌄</small></button>{open&&createPortal(content,document.body)}</span>;
}
