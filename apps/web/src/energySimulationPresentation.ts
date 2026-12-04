import type {EContext} from './energyTypes';

/** 用户看到的是当天模拟进度；计算轮次只留在运行记录中。 */
export function simulationPhaseLabel(simulation: EContext['simulation']): string {
  if (!simulation) return '历史回看';
  const state=simulation.current_state||simulation.state;
  if (state==='ended') return '模拟已结束';
  if (state==='ended_incomplete') return '模拟已结束，有预测缺项';
  if (state==='failed') return '预测未完成';
  if (state==='blocked') return '预测资料缺项';
  if (state==='queued'||state==='running') return '预测计算中';
  return simulation.paused?'模拟已暂停':'模拟进行中';
}
