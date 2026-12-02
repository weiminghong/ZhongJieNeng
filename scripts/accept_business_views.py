"""Read-only API verification of business charts and time/field provenance."""
import argparse,json,os
from urllib.request import Request,urlopen
from urllib.parse import urlencode

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base-url',default='http://127.0.0.1:18503');parser.add_argument('--day',default='2025-11-29');parser.add_argument('--cookie-env',default='CECEP_QA_COOKIE')
    args=parser.parse_args();cookie=os.environ.get(args.cookie_env)
    if not cookie:raise ValueError('需要从环境读取登录会话')
    checks=[]
    def api(path,**params):
        with urlopen(Request(args.base_url+path+'?'+urlencode(params),headers={'Cookie':cookie}),timeout=60) as r:return json.load(r)
    def check(value,name):
        if not value:raise AssertionError(name)
        checks.append(name)
    scope=dict(day=args.day,until='12:00')
    before=api('/api/v1/simulation/context',**scope);after=api('/api/v1/simulation/context',**scope,view_mode='historical')
    check(len(before['tasks'])==6,'六项任务可达')
    for task in before['tasks']:
        hist=next(t for t in after['tasks'] if t['id']==task['id'])
        check([p['prediction'] for p in task['points']]==[p['prediction'] for p in hist['points']],task['name']+'：切换实际模式不改变模型预测')
        check(len({p['slot'] for p in task['points']})==len(task['points']),task['name']+'：单次执行无重复时段')
        check(all(p['actual'] is None for p in task['points'] if p['target_end']>before['observed_until']),task['name']+'：不提前显示实际')
        if task['hourly']:
            check(any(p['actual'] is not None for p in task['points']),task['name']+'：小时实际已接入')
    source=api('/api/v1/simulation/source',**scope)
    check(sum(len(g['fields']) for g in source['groups'])+2==21,'全部21列有业务分组')
    check(all(v is None for r in source['rows'] if not r['visible'] for v in r['values'].values()),'原始字段遵守相同可见截止')
    point=api('/api/v1/simulation/point',**scope,task_id='pv_day_ahead_reference',slot=40)
    task=next(t for t in before['tasks'] if t['id']=='pv_day_ahead_reference');saved=next(p for p in task['points'] if p['slot']==40)
    check(point['point']['prediction']==saved['prediction'] and point['point']['actual']==saved['actual'],'图点与详情数值一致')
    check(bool(point['inputs']['features']) and all(f['position']==i+1 for i,f in enumerate(point['inputs']['features'])),'实际保存输入矩阵可核对')
    raw=next(r for r in source['rows'] if r['slot']==40)
    check(point['original_rows'][0]['source_line']==raw['source_line'],'原始文件行定位一致')
    calendar=api('/api/v1/simulation/calendar',**scope,month=args.day[:7],task_id='pv_day_ahead_reference')
    check(all(d['paired']<=d['predicted']<=d['expected'] for d in calendar['days']),'日历配对与保存覆盖一致')
    check(all(d['mae'] is None or d['paired']>0 for d in calendar['days']),'日历无配对不填造误差')
    check(calendar['scale_max']>=max((d['mae'] for d in calendar['days'] if d['mae'] is not None),default=0),'历史日历使用统一色阶')
    for plan in before['plans']:
        detail=api('/api/v1/simulation/plans/'+plan['id'])
        for review in detail['reviews']:
            check(all(p['actual'] is None or abs(p['prediction']-p['actual']-p['model_error'])<1e-8 for p in review['points']),'复盘模型误差与保存配对点一致')
            check(all(p['actual'] is None or abs(p['reference_value']-p['actual']-p['reference_error'])<1e-8 for p in review['points']),'复盘采用误差与保存配对点一致')
    hour=point['alignment'];quarter=[r for r in source['rows'] if 40<=r['slot']<=43]
    if len(quarter)==4 and all(r['values']['rt_price'] not in (None,'') for r in quarter):
        check(abs(sum(float(r['values']['rt_price']) for r in quarter)/4-hour['rt_price'])<1e-8,'实时小时均价与四季度原值一致')
    print(json.dumps(dict(status='passed',day=args.day,checks=checks),ensure_ascii=False,indent=2))

if __name__=='__main__':main()
