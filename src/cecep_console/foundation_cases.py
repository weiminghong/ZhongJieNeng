"""Shared source, time and paired-task gates for historical opinion retrieval."""
from datetime import datetime
import json


def paired_tasks(conditions):
    review = conditions.get('review') if isinstance(conditions, dict) else None
    tasks = review.get('tasks') if isinstance(review, dict) else None
    if not isinstance(tasks, dict):
        return set()
    return {name for name, result in tasks.items()
            if isinstance(result, dict) and type(result.get('n')) is int and result['n'] > 0}


def read_cases(c):
    return [dict(row) for row in c.execute(
        "SELECT e.*,p.day,p.site_id,p.batch_id FROM experience_case e "
        "JOIN review_record r ON r.id=e.review_id JOIN plan_archive a ON a.id=r.archive_id "
        "JOIN plan_version v ON v.id=a.version_id JOIN analysis_plan p ON p.id=v.plan_id "
        "ORDER BY e.known_at DESC,e.rowid DESC")]


def applicability(c, case, batch_id, site_id, day, knowledge_cutoff, task_ids=None):
    if case['site_id'] != site_id or case['day'] >= day:
        return False, '场景不一致或案例业务日期不在目标日前'
    try:
        recorded = datetime.fromisoformat(case['known_at'].replace('Z', '+00:00'))
        cutoff = datetime.fromisoformat(knowledge_cutoff.replace('Z', '+00:00'))
        if recorded.tzinfo is None or cutoff.tzinfo is None or recorded > cutoff:
            return False, '案例尚未在本次知识截止前形成'
        tasks = paired_tasks(json.loads(case['conditions_json']))
    except (ValueError, TypeError, AttributeError):
        return False, '案例时点或配对范围记录不完整'
    if not tasks or (task_ids is not None and not tasks.intersection(task_ids)):
        return False, '本次任务不在案例的有效实际配对范围内'
    old = c.execute('SELECT * FROM processing_batch WHERE id=?', (case['batch_id'],)).fetchone()
    current = c.execute('SELECT * FROM processing_batch WHERE id=?', (batch_id,)).fetchone()
    if not old or not current:
        return False, '案例或当前数据版本无法核对'
    if old['source_version_id'] != current['source_version_id']:
        return False, '来源数据版本已变化，尚未核验该历史经验在新版本的适用性'
    try:
        same_contract = json.loads(old['field_contract_json']) == json.loads(current['field_contract_json'])
    except (ValueError, TypeError):
        same_contract = False
    if old['protocol'] != current['protocol'] or not same_contract:
        return False, '处理或字段口径不一致，尚未核验历史经验适用性'
    return True, '来源、时点及有效配对任务一致；仅作历史意见参考，附加条件仍需核对'


def candidates(c, batch_id, site_id, day, knowledge_cutoff, task_ids=None, limit=5):
    eligible = [case for case in read_cases(c)
                if applicability(c, case, batch_id, site_id, day, knowledge_cutoff, task_ids)[0]]
    eligible.sort(key=lambda item: datetime.fromisoformat(item['known_at'].replace('Z', '+00:00')), reverse=True)
    return eligible[:limit]
