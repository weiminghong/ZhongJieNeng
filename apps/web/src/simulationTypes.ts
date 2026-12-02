export type SimPoint={id:string;slot:number;target_start:string;target_end:string;logical_cutoff:string;prediction:number;actual:number|null;source_reference:number|null;error:number|null;quality:string;baseline_prediction?:number;revision_status?:string;revision_reason?:string;generated_prediction?:number|null};
export type SimTask={hourly:boolean;id:string;name:string;unit:string;points:SimPoint[];expected:number;paired:number;mae:number|null;model_name:string|null;run_id:string|null;created_at:string|null;inputs:{feature_count:number;description:string;notice:string};baseline?:{selected:Baseline|null;options:Baseline[]};execution_method?:string;revision?:{id:string;baseline_run_id:string;cutoff_at:string;revised_points:number}};
export type SimPlan={batch_id?:string;source_name?:string;id:string;plan_id:string;day:string;version:number;summary:string;logical_cutoff:string;created_at:string;archived:number;reviews:number;experiences:number;is_latest:number};
export type SimContext={scope?:BusinessScope;runtime?:RuntimeState;cutoff_at?:string;day:string;until:string;view_mode:string;prediction_binding:{version:number;until:string}|null;observed_until:string;notice:string;tasks:SimTask[];plans:SimPlan[];price_notice:string;summary:{estimated_energy:number|null;peak_power:number|null;peak_time:string|null;mean_da:number|null;mean_spread:number|null;pending_plans:number;pending_reviews:number;confirmed_experiences:number};attention:{task:string;name:string;unit:string;slot:number;time:string;kind:string;value:number}[]};
export const simTime=(p:{target_start:string})=>p.target_start.slice(11,16);
export const simTaskName=(id:string)=>({pv_day_ahead_reference:'光伏日前',pv_intraday_reference:'光伏日内',rt_price_day_ahead_reference:'实时电价',da_price_reference:'日前电价',prebid_spread_reference:'申报前价差',intraday_spread_reference:'日内价差'}[id]||'预测任务');

import type {EvidenceItem} from './evidenceTypes';
export type SimAdvice={reason_origin?:string;support_kind?:'selected_support'|'tool_evidence'|'context_only';id:string;evidence_ids?:string[];point_id:string;task_id:string;run_id:string;name:string;unit:string;slot:number;target_start:string;prediction:number;reference_value:number|null;delta:number|null;reason:string;reference_reason:string|null};
export type SimReviewPoint={modified?:boolean;absolute_error_change?:number|null;point_id:string;task_id:string;slot:number;target_start:string;unit:string;prediction:number;reference_value:number;actual:number|null;model_error:number|null;reference_error:number|null};
export type SimDetail={
 scope?:BusinessScope|null;business_evidence?:BusinessEvidence[];
 version:{id:string;plan_id:string;version:number;day:string;summary:string;limitations:string;logical_cutoff:string};
 versions:{id:string;version:number;logical_cutoff:string}[];
 candidates:{id:string;name:string;advice:SimAdvice[]}[];
 evidence:{id:string;title?:string;text?:string;experience_id?:string;citation?:EvidenceItem['citation'];explanation:string}[];
 archives:{id:string;candidate_id:string}[];
 reviews:{id:string;points:SimReviewPoint[];result:{tasks:Record<string,{n:number;expected:number;model_mae:number|null;chosen_mae:number|null;modified_paired?:number;improved_points?:number;worsened_points?:number;model_modified_mae?:number|null;chosen_modified_mae?:number|null;missing_points?:number;unit:string}>};cases:{text:string;case_kind:string}[]}[];
 experience_retrievals:{disposition:string;reason:string;text:string;case_kind:string}[];
 agent:{mode:string;status:string;protocol?:string;selected_claims?:{key:string;text:string;evidence_ids:string[]}[];selected_advice_count?:number}|null;
};

export type BusinessScope={source_name?:string;id:string|null;batch_id:string;target_date:string;information_cutoff:string;knowledge_mode:string;knowledge_cutoff:string};
export type Baseline={id:string;name:string;created_at:string;points?:SimPoint[]};
export type RuntimeTask={id:string;task_id:string;name:string;state:string;message:string;updated_at:string;retry_at:string|null;result:{reused?:boolean;revised_points?:number}};
export type RuntimeState={enabled?:boolean;tasks:RuntimeTask[];checked_at:string|null;automatic:{day?:string;cutoff_at?:string;input_state?:string;blocked?:{name:string;reason:string;category?:string}[];error?:string;enabled?:boolean}|null;configuration?:{target_date:string;information_cutoff:string;follow_latest:number;enabled:number}};
export type BusinessEvidence={id:string;kind:string;title:string;explanation:string;scope:{day:string;cutoff_at:string};metrics:{name:string;value:number|null;unit:string}[];references:{point_id:string;kind:string}[];sample_count?:number;window_end?:string;formula?:string;groups?:{name:string;sample_count:number|null;metrics:{name:string;value:number|null;unit:string}[]}[];category?:string;result?:string;reason?:string;text?:string;known_at?:string;citation?:EvidenceItem['citation'];time?:string};
