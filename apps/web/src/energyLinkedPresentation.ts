import type {EContext, EInput, EPoint, Module} from './energyTypes';

export type LinkedMeasure = 'power' | 'price' | 'spread';
export const isIntraday = (module: Module) => module.endsWith('update');
export const numberValue = (value: unknown): number | null =>
  typeof value === 'number' && Number.isFinite(value) ? value : null;

export function linkedValues(point: EPoint, measure: LinkedMeasure) {
  const observation = point.actual_visible ? point.observation_values : undefined;
  if (measure === 'spread') return {
    baseline: null, updated: point.predictions.price_update?.correction ?? null,
    correction: null, actual: numberValue(observation?.rt_minus_da_lmp),
  };
  const power = measure === 'power';
  const baseline = point.predictions[power ? 'pv_day' : 'price_day']?.value ?? null;
  const update = point.predictions[power ? 'pv_update' : 'price_update'];
  return {
    baseline, updated: update?.value ?? null,
    correction: update && baseline !== null ? update.value - baseline : null,
    actual: point.actual_visible ? power ? point.pv_comparison : numberValue(observation?.rt_lmp) : null,
  };
}

export function weatherPoint(ctx: EContext, selected: string): EPoint | undefined {
  const hasWeather = (point: EPoint) => point.actual_visible &&
    Date.parse(point.end) <= Date.parse(ctx.cutoff) &&
    ['temperature_2m', 'shortwave_radiation', 'cloud_cover', 'wind_speed_10m']
      .some(key => numberValue(weatherValues(ctx, point)[key]) !== null);
  const direct = ctx.points.find(point => point.start === selected && hasWeather(point));
  return direct ?? [...ctx.points].reverse().find(hasWeather);
}

export function weatherValues(ctx: Pick<EContext, 'mode'>, point: EPoint): Record<string, unknown> {
  return ctx.mode === 'reconstruction'
    ? {...point.observation_values, ...point.values}
    : point.observation_values ?? {};
}

export function inputMethod(input: EInput): string {
  if (input.transform.kind === 'historical_sequence') return '历史序列';
  if (input.transform.kind === 'composition_baseline') return '结果合成';
  if (input.transform.kind === 'forecast_horizon') return '预测时距';
  if (input.transform.kind === 'direct') return '原始取值';
  if (input.transform.kind === 'lag') return '历史同期';
  if (input.transform.kind === 'rolling') return input.transform.stat === 'mean' ? '窗口均值' : '窗口统计';
  return '派生输入';
}

export function inputCategory(input: EInput): string {
  if (input.transform.kind === 'composition_baseline') return '结果合成';
  if (input.transform.kind === 'forecast_horizon') return '预测设置';
  const text = input.group + ' ' + input.name;
  if (/天气|气象|辐射|辐照|云|风速|温度|湿度|weather/i.test(text)) return '天气';
  if (/日历|时间|小时周期|星期|月份|calendar/i.test(text)) return '日历';
  if (/价格|电价|负荷|市场|供需|联络线|market/i.test(text)) return '市场';
  return '历史';
}
