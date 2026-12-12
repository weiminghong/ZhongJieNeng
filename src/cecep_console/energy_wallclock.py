"""Beijing daily cycles over the fixed final UTC source day.

The wall calendar selects the cycle and hourly batch; original UTC rows and
model calendar features are never relabelled as Beijing measurements.
"""
from datetime import datetime,timedelta,timezone
from zoneinfo import ZoneInfo

from .energy_contracts import instant

POLICY='beijing_daily_wall_v1'
BEIJING=ZoneInfo('Asia/Shanghai')


def clock(source_day,at):
    wall=datetime.fromisoformat(instant(at)).astimezone(BEIJING)
    origin=datetime.fromisoformat(source_day+'T00:00:00+00:00')
    batch=origin+timedelta(hours=wall.hour)
    next_hour=wall.replace(minute=0,second=0,microsecond=0)+timedelta(hours=1)
    return {'policy':POLICY,'timezone':'Asia/Shanghai','cycle_day':wall.date().isoformat(),
            'beijing_now':wall.isoformat(timespec='seconds'),'source_day':source_day,
            'source_batch':batch.isoformat(),'source_now':(batch+timedelta(minutes=wall.minute,seconds=wall.second,microseconds=wall.microsecond)).isoformat(),
            'next_update_at':next_hour.isoformat(timespec='seconds'),
            'mapping':'Beijing clock hour maps to the fixed source UTC hour; source timestamps and model features remain UTC'}


def metadata(session,at):
    if session.get('clock_policy')!=POLICY:return None
    value=clock(session['day'],at)
    return {**value,'cycle_day':session['cycle_day'],'is_current_cycle':session['cycle_day']==value['cycle_day'],
            'running_cycle_day':value['cycle_day']}
