"""Deterministic comparisons of saved forecasts; no thresholds or business assumptions."""
import math
from datetime import datetime
from decimal import Decimal,ROUND_HALF_UP

PRICE_TASKS=('rt_price_day_ahead_reference','da_price_reference','prebid_spread_reference')

def finite(value):return isinstance(value,(int,float)) and not isinstance(value,bool) and math.isfinite(value)

def revision_evaluation(points):
 def group(rows):
  paired=[p for p in rows if finite(p.get('prediction')) and finite(p.get('actual'))]
  common=[p for p in paired if finite(p.get('baseline_prediction'))]
  return dict(points=len(rows),paired=len(paired),mae=sum(abs(p['prediction']-p['actual']) for p in paired)/len(paired) if paired else None,
              comparison_points=len(common),baseline_mae=sum(abs(p['baseline_prediction']-p['actual']) for p in common)/len(common) if common else None,
              reference_mae=sum(abs(p.get('reference_value',p['prediction'])-p['actual']) for p in paired)/len(paired) if paired and all(finite(p.get('reference_value',p['prediction'])) for p in paired) else None)
 result=dict(fresh=group([p for p in points if p.get('revision_status')=='revised']),baseline=group([p for p in points if p.get('revision_status') in ('executed_baseline','unsupported_baseline')]),adopted=group(points),unclassified=sum(p.get('revision_status') not in ('revised','executed_baseline','unsupported_baseline','issued_prediction') for p in points))
 if any(p.get('revision_status')=='issued_prediction' for p in points):result['earlier']=group([p for p in points if p.get('revision_status')=='issued_prediction'])
 return result

def price_comparison(points,cutoff=None,adopted=False):
 by_task={task:{} for task in PRICE_TASKS}
 for point in points:
  p=dict(point);task=p.get('task_id') or p.get('task')
  if task not in by_task:continue
  if cutoff and p.get('logical_cutoff') and datetime.fromisoformat(p['logical_cutoff'].replace('Z','+00:00'))>datetime.fromisoformat(cutoff.replace('Z','+00:00')):continue
  value=p.get('reference_value') if adopted and p.get('reference_value') is not None else p.get('prediction')
  if finite(value):by_task[task][p['slot']]=None if p['slot'] in by_task[task] else dict(value=value,point_id=p.get('point_id') or p.get('id'))
 rows=[]
 for hour in range(24):
  rt=[by_task[PRICE_TASKS[0]].get(hour*4+i) for i in range(4)];da=by_task[PRICE_TASKS[1]].get(hour*4+3);direct=by_task[PRICE_TASKS[2]].get(hour*4+3)
  if not any(rt) and not da and not direct:continue
  rt_mean=sum(p['value'] for p in rt)/4 if all(rt) else None
  derived=rt_mean-da['value'] if rt_mean is not None and da else None
  gap=derived-direct['value'] if derived is not None and direct else None
  rows.append(dict(hour=hour,rt_mean=rt_mean,rt_quarters=sum(p is not None for p in rt),da=da['value'] if da else None,derived=derived,direct=direct['value'] if direct else None,gap=gap,
                   disagrees=gap is not None and Decimal(str(derived)).quantize(Decimal('.01'),rounding=ROUND_HALF_UP)!=Decimal(str(direct['value'])).quantize(Decimal('.01'),rounding=ROUND_HALF_UP),references=[p['point_id'] for p in [*rt,da,direct] if p and p['point_id']]))
 complete=[r for r in rows if r['gap'] is not None]
 return dict(rows=rows,complete_hours=len(complete),disagreement_hours=sum(r['disagrees'] for r in complete),max_abs_gap=max((abs(r['gap']) for r in complete),default=None),
             definition='实时预测四季度均价－日前小时预测，与直接价差预测分别比较；按两位小数辨认显示分歧，不作为风险阈值。',adopted=adopted)

def context_diagnostics(result):
 points=[]
 for task in result['tasks']:
  points.extend(dict(p,task_id=task['id']) for p in task['points'])
  if task.get('revision'):task['evaluation']=revision_evaluation(task['points'])
 result['price_comparison']=price_comparison(points,result.get('cutoff_at'))
 return result
