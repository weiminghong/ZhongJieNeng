"""Read existing source history independently of model/result availability."""
from datetime import date, datetime, timedelta
import json
import math

from .energy_store import source, now
from .energy_simulation_time import make_policy, disclose
from .energy_wallclock import clock


def history(c, source_id, start=None, end=None, *, at=None):
    src=source(c,source_id)
    bounds=c.execute('SELECT min(start_at),max(start_at) FROM energy_interval WHERE source_id=?',(source_id,)).fetchone()
    if not bounds[0]:raise ValueError('当前没有可查看的历史数据')
    first,last=date.fromisoformat(bounds[0][:10]),date.fromisoformat(bounds[1][:10])
    try:
        finish=date.fromisoformat(end) if end else max(first,last-timedelta(days=1))
        begin=date.fromisoformat(start) if start else max(first,finish-timedelta(days=6))
    except (ValueError,TypeError):raise ValueError('请选择有效的开始和结束日期') from None
    if not 0<=(finish-begin).days<31:raise ValueError('请选择连续1至31天，可切换日期查看其他历史')
    from .energy_simulation import latest_session
    session=latest_session(c,source_id)
    policy=session['policy'] if session and session['day']==last.isoformat() else make_policy(last.isoformat())
    observed=clock(last.isoformat(),at or now())['source_batch']
    field_keys={f['key'] for f in src['metadata'].get('fields',[])}
    records=c.execute('SELECT * FROM energy_interval WHERE source_id=? AND start_at>=? AND start_at<? ORDER BY start_at',
                      (source_id,begin.isoformat()+'T00:00:00+00:00',(finish+timedelta(days=1)).isoformat()+'T00:00:00+00:00'))
    output=[]
    for record in records:
        raw=json.loads(record['values_json']);hidden=[]
        if record['start_at'][:10]==last.isoformat():
            visible=disclose(dict(record),observed,policy)
            values=visible['values'];hidden=[key for key,item in visible['evidence'].items() if not item['available']]
        else:values=raw
        numeric={key:(float(value) if type(value) in (int,float) and math.isfinite(value) else None)
                 for key,value in values.items() if key in field_keys and (value is None or type(value) in (int,float))}
        output.append({'start':record['start_at'],'end':record['end_at'],'values':numeric,
                       'hidden':[key for key in hidden if key in field_keys]})
    return {'start':begin.isoformat(),'end':finish.isoformat(),'available_start':first.isoformat(),
            'available_end':last.isoformat(),'observed_until':observed,'rows':output}
