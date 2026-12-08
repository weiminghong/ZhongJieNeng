"""Durable control of automatic plan drafts, independent of forecast execution."""
import json

from .energy_contracts import require_actor
from .energy_store import opened, source, action, command_result, remember

SETTING = 'automatic_plan_setting_v1'


class AutoPlanStopped(ValueError):
    pass


def read(c, source_id):
    source(c, source_id)
    row = c.execute('SELECT id,detail FROM energy_action WHERE kind=? AND object_id=? ORDER BY id DESC LIMIT 1',
                    (SETTING, source_id)).fetchone()
    return {'enabled': json.loads(row['detail'])['enabled'] if row else True,
            'revision': row['id'] if row else 0}


def update(path, source_id, body, actor, key):
    actor = require_actor(actor)
    if (not isinstance(body, dict) or set(body) != {'enabled', 'expected_revision'}
            or type(body['enabled']) is not bool or type(body['expected_revision']) is not int
            or body['expected_revision'] < 0):
        raise ValueError('请明确选择自动调整开关')
    payload = {'operation': SETTING, 'source_id': source_id, 'body': body}
    with opened(path, write=True) as c:
        previous = command_result(c, key, actor, payload)
        if previous:
            return previous
        current = read(c, source_id)
        if current['revision'] != body['expected_revision']:
            raise ValueError('开关设置已变化，请核对当前状态后重试')
        if current['enabled'] != body['enabled']:
            action(c, actor, SETTING, source_id, {'enabled': body['enabled']})
        result = read(c, source_id)
        remember(c, key, actor, payload, result)
        return result


def guard(c, body):
    marker = body.get('automatic_plan')
    if marker is None:
        return
    if (not isinstance(marker, dict) or set(marker) != {'revision'}
            or type(marker['revision']) is not int or marker['revision'] < 0):
        raise ValueError('自动方案缺少对应开关版本')
    current = read(c, body['source_id'])
    if not current['enabled']:
        raise AutoPlanStopped('方案自动调整已关闭')
    if marker['revision'] != current['revision']:
        raise AutoPlanStopped('自动调整设置已变化，原排队任务已停止')
