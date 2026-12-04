import {useState} from 'react';
import {fmt} from './api';
import EnergyDialog from './EnergyDialog';
import {editChanges,slot,type PlanEdit,type WorkbenchPlan,type WorkbenchPoint} from './energyPlanWorkbenchState';

function ReferenceInput({label,value,original,power=false,disabled,change}:{label:string;value:string;original:number|null;power?:boolean;disabled:boolean;change:(value:string)=>void}){
 const [focused,setFocused]=useState(false);
 const display=!focused&&value.trim()!==''&&Number.isFinite(Number(value))?Number(value).toFixed(2):value;
 return <label><span>{power?'功率 · MW':'价格 · 美元/MWh'}<small>模型 {fmt(original)}</small></span><input aria-label={label} type="number" min={power?0:undefined} step="any" value={display} disabled={disabled} onFocus={()=>setFocused(true)} onBlur={()=>setFocused(false)} onChange={e=>change(e.target.value)}/></label>;
}

export function PlanEditDialog({plan,point,edit,allowed,locked,saving,fork,error,change,reset,save,startFork,close}:{plan:WorkbenchPlan;point:WorkbenchPoint;edit:PlanEdit;allowed:boolean;locked:boolean;saving:boolean;fork:boolean;error:string;change:(value:Partial<PlanEdit>)=>void;reset:()=>void;save:()=>void;startFork?:()=>void;close:()=>void}){
 const changes=editChanges(point,edit);
 return <EnergyDialog title={slot(point)+' · '+(allowed?'调整参考':'参考只读')} close={close}><section className="plan-workbench-editor" aria-label="所选小时人工调整">
  <div className="plan-workbench-edit-fields"><ReferenceInput label="人工功率参考" power value={edit.pv} original={point.model_pv} disabled={!allowed||locked||point.model_pv===null} change={pv=>change({pv})}/><ReferenceInput label="人工价格参考" value={edit.price} original={point.model_price} disabled={!allowed||locked||point.model_price===null} change={price=>change({price})}/></div>
  <label>修改理由<input aria-label="修改理由" value={edit.reason} maxLength={1200} disabled={!allowed||locked} placeholder="填写修改依据" onChange={e=>change({reason:e.target.value})}/></label>
  <p className="plan-workbench-edit-delta">较当前参考：功率 {changes.pv?fmt(Number(edit.pv)-point.pv!):'0.00'} MW · 价格 {changes.price?fmt(Number(edit.price)-point.price!):'0.00'} 美元/MWh</p>
  {!allowed&&<p className="plan-workbench-readonly">{plan.archive?'已归档，原采用值保留。':'当前时段或版本只读。'}</p>}
  {startFork&&!fork&&<button type="button" disabled={locked} onClick={startFork}>另存未来调整</button>}{fork&&<p className="plan-workbench-readonly">另存未来候选，原采用值保留。</p>}
  {error&&<p className="energy-error" role="alert">{error}</p>}
  <div className="plan-workbench-edit-actions"><button type="button" disabled={locked||!changes.dirty&&!edit.reason} onClick={reset}>撤销修改</button><button type="button" className="primary-button" disabled={!allowed||locked||!changes.valid||!changes.dirty||edit.reason.trim().length<3} onClick={save}>{saving?'正在重算风险…':'保存修改'}</button></div>
 </section></EnergyDialog>;
}

export function PlanApprovalDialog({plan,note,checked,locked,canArchive,saving,error,changeNote,changeChecked,save,close}:{plan:WorkbenchPlan;note:string;checked:boolean;locked:boolean;canArchive:boolean;saving:boolean;error:string;changeNote:(value:string)=>void;changeChecked:(value:boolean)=>void;save:()=>void;close:()=>void}){
 return <EnergyDialog title="审核采用" close={close}><section className="plan-workbench-approval" aria-label="人工审核与归档">
  <p>{plan.day} · 第{plan.version}版 · {slot({start:plan.coverage_start,end:plan.coverage_end})} UTC</p>
  <label>审核意见<textarea aria-label="审核意见" value={note} maxLength={1200} rows={3} placeholder="填写审核意见" disabled={locked} onChange={e=>changeNote(e.target.value)}/></label>
  <label className="plan-workbench-check"><input type="checkbox" aria-label="已核对采用范围与风险" checked={checked} disabled={locked} onChange={e=>changeChecked(e.target.checked)}/>已核对采用范围与风险</label>
  <p className="plan-workbench-readonly">确认后记录本轮采用，不自动提交市场。</p>
  {error&&<p className="energy-error" role="alert">{error}</p>}
  <button type="button" className="primary-button" disabled={!canArchive} onClick={save}>{saving?'正在归档…':'确认采用并归档'}</button>
 </section></EnergyDialog>;
}
