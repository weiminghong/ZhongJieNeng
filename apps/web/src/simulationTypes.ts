export type SimPoint={id:string;slot:number;target_start:string;target_end:string;logical_cutoff:string;prediction:number;actual:number|null;source_reference:number|null;error:number|null;quality:string};
export type SimTask={hourly:boolean;id:string;name:string;unit:string;points:SimPoint[];expected:number;paired:number;mae:number|null;model_name:string|null;run_id:string|null;created_at:string|null;inputs:{feature_count:number;description:string;notice:string}};
export type SimPlan={id:string;plan_id:string;day:string;version:number;summary:string;logical_cutoff:string;created_at:string;archived:number;reviews:number;experiences:number;is_latest:number};
export type SimContext={day:string;until:string;view_mode:string;prediction_binding:{version:number;until:string}|null;observed_until:string;notice:string;tasks:SimTask[];plans:SimPlan[];price_notice:string;summary:{estimated_energy:number|null;peak_power:number|null;peak_time:string|null;mean_da:number|null;mean_spread:number|null;pending_plans:number;pending_reviews:number;confirmed_experiences:number};attention:{task:string;name:string;unit:string;slot:number;time:string;kind:string;value:number}[]};
export const simTime=(p:{target_start:string})=>p.target_start.slice(11,16);
export const simTaskName=(id:string)=>({pv_day_ahead_reference:'光伏日前',pv_intraday_reference:'光伏日内',rt_price_day_ahead_reference:'实时电价',da_price_reference:'日前电价',prebid_spread_reference:'申报前价差',intraday_spread_reference:'日内价差'}[id]||'预测任务');

import type {EvidenceItem} from './evidenceTypes';
export type SimAdvice={point_id:string;task_id:string;run_id:string;name:string;unit:string;slot:number;target_start:string;prediction:number;reference_value:number|null;delta:number|null;reason:string;reference_reason:string|null};
export type SimReviewPoint={point_id:string;task_id:string;slot:number;target_start:string;unit:string;prediction:number;reference_value:number;actual:number|null;model_error:number|null;reference_error:number|null};
export type SimDetail={
 version:{id:string;plan_id:string;version:number;day:string;summary:string;limitations:string;logical_cutoff:string};
 versions:{id:string;version:number;logical_cutoff:string}[];
 candidates:{id:string;name:string;advice:SimAdvice[]}[];
 evidence:{id:string;title?:string;text?:string;experience_id?:string;citation?:EvidenceItem['citation'];explanation:string}[];
 archives:{id:string;candidate_id:string}[];
 reviews:{id:string;points:SimReviewPoint[];result:{tasks:Record<string,{n:number;expected:number;model_mae:number|null;chosen_mae:number|null;unit:string}>};cases:{text:string;case_kind:string}[]}[];
 experience_retrievals:{disposition:string;reason:string;text:string;case_kind:string}[];
 agent:{mode:string;status:string}|null;
};
