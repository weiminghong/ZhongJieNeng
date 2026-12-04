import type {AdoptedWarning} from './EnergyAdoptedRisk';
import type {EContext} from './energyTypes';
import {currentRecordWarnings} from './energyRecordScope';
import {warningGroups, type WarningGroup} from './energyWarnings';

export type ForecastCondition = AdoptedWarning & {
  values?: Record<string, {value: number; unit: string}>;
  clear_condition?: string;
  temporal?: string;
  evidence_current?: boolean;
};
export type ForecastRiskGroup = WarningGroup & {conditions: ForecastCondition[]};

/** 合并同一条件的覆盖区间；全范围缺项单独保留，不借用另一个小时的数值。 */
export function forecastRiskGroups(ctx:EContext, warnings:AdoptedWarning[]):ForecastRiskGroup[] {
  const current = currentRecordWarnings(ctx, warnings) as ForecastCondition[];
  const key = (warning:ForecastCondition) => [warning.rule || warning.name, warning.transition === 'resolved' ? 'resolved' : warning.state, warning.quantity || ''].join(':');
  const groups:ForecastRiskGroup[] = warningGroups(ctx.points, current).map(group => ({...group, conditions:current.filter(warning => key(warning) === group.key)}));
  for (const warning of current.filter(item => item.start === null)) {
    const identity = key(warning);
    const group = groups.find(item => item.key === identity);
    if (group) {if (!group.conditions.some(item => item.key === warning.key)) group.conditions.push(warning); group.coverage = '全范围'; continue;}
    groups.push({key:identity, name:warning.name, state:warning.transition === 'resolved' ? 'resolved' : warning.state, indices:[], text:warning.resolution || warning.text, coverage:'全范围', conditions:[warning]});
  }
  return groups;
}

export function conditionAt(group:ForecastRiskGroup|undefined, start:string):ForecastCondition|undefined {
  return group?.conditions.find(warning => warning.start === start) || group?.conditions.find(warning => warning.start === null);
}
