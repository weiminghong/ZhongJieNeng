import type {EContext} from './energyTypes';

/** 历史记录可复盘；只有明确绑定仿真轮次的结果进入当前风险与采用流程。 */
export function isHistoricalRecord(ctx:Pick<EContext,'simulation'>):boolean{return !ctx.simulation||ctx.simulation.wall_clock?.is_current_cycle===false;}
export function currentRecordWarnings<T>(ctx:Pick<EContext,'simulation'>,warnings:T[]):T[]{return isHistoricalRecord(ctx)?[]:warnings;}
export const recordScopeName=(ctx:Pick<EContext,'simulation'>)=>isHistoricalRecord(ctx)?'历史记录':'本轮仿真';
