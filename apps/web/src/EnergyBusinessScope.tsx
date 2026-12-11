import {businessNumber} from './EnergyPlanBusinessFields';
export type ScopeGroup={name:string;count:number;quantity:number|null;known_quantity:number|null;quantity_count:number;missing_quantity_count:number;starts:string[]};
export type BusinessScope={draft:ScopeGroup;revised:ScopeGroup;retained:ScopeGroup;confirmed:ScopeGroup;effective:ScopeGroup};
export default function EnergyBusinessScope({value}:{value:BusinessScope}){
 return <dl className="business-scope-summary" aria-label="草案与采用数量口径">{(['draft','revised','retained','confirmed','effective'] as const).map(key=>{const r=value[key];return <div key={key}><dt>{r.name}</dt><dd>{r.count} 个时段 · {r.quantity===null?r.count?'电量未齐':'尚无采用':businessNumber(r.quantity)+' MWh'}{r.missing_quantity_count>0&&<small>缺 {r.missing_quantity_count} 个时段电量</small>}</dd></div>;})}</dl>;
}
