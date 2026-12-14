"""Human checks of saved advice, bound to immutable plan content and evidence."""
import json
from datetime import datetime

from .energy_store import action, command_result, digest, opened, remember

ACTION = 'plan_item_checked_v1'
STATES = {'verified': '通过', 'needs_review': '待补充', 'rejected': '不通过'}
GROUPS = {'recommendations': '方案建议', 'risks': '风险事项', 'counterview': '反例与备选边界'}


def snapshot(c, pid):
    from .energy_workflow import plan_detail
    p = plan_detail(c, pid)
    # Read stored values, excluding the moving simulation clock and UI flags.
    raw = dict(c.execute('SELECT * FROM energy_plan WHERE id=?', (pid,)).fetchone())
    stamp = digest({k: raw[k] for k in ('id', 'version', 'source_id', 'bundle_id',
        'day', 'cutoff_at', 'mode', 'points_json', 'runs_json', 'analysis_json', 'evidence_json')})
    facts = {f['id']: f for f in p['evidence']}
    starts = {datetime.fromisoformat(x['start']) for x in p['points']}
    items = []
    for group, label in GROUPS.items():
        for index, item in enumerate(p['analysis'].get(group, [])):
            refs = item.get('evidence', [])
            outside = [key for key in refs if key in facts and facts[key].get('kind') == 'adopted_risk'
                       and facts[key].get('start') and (datetime.fromisoformat(facts[key]['start']) not in starts
                       or facts[key].get('condition_current') is False)]
            items.append({'key': group + ':' + str(index), 'group': label,
                'title': item['title'], 'text': item['text'],
                'details':item.get('details'),
                'evidence': [{**facts[x], 'background_only': x in outside} for x in refs if x in facts],
                'outside_scope': bool(outside), 'review_revision': 0,
                'evidence_complete': bool(refs) and not outside and all(x in facts for x in refs), 'review': None})
    records = []
    latest = {}
    for row in c.execute('SELECT id,at,detail FROM energy_action WHERE kind=? AND object_id=? ORDER BY id DESC', (ACTION, pid)):
        detail = json.loads(row['detail'])
        if detail.get('digest') != stamp:
            continue
        record = {k: detail[k] for k in ('item_key', 'title', 'state', 'reason', 'actor_name')}
        record.update(at=row['at'], state_name=STATES[detail['state']])
        records.append(record)
        latest.setdefault(record['item_key'], row['id'])
    for item in items:
        item['review_revision'] = latest.get(item['key'], 0)
        item['review'] = next((r for r in records if r['item_key'] == item['key']), None)
    ready = not p['analysis'].get('manual_revision') and not p['analysis'].get('material_excluded') and p['analysis'].get('mode') == 'llm_assisted' and p['analysis'].get('status') == 'succeeded'
    passed = sum(bool(x['evidence_complete'] and x['review'] and x['review']['state'] == 'verified') for x in items)
    return p, {'plan_id': pid, 'version': p['version'], 'digest': stamp, 'items': items,
        'review_token': digest([stamp, latest]),
        'ready': ready, 'passed': passed, 'total': len(items),
        'all_passed': ready and bool(items) and passed == len(items)}, records


def listing(path, pid, page=0):
    if not isinstance(page, int) or isinstance(page, bool) or page < 0:
        raise ValueError('请选择有效记录页码')
    with opened(path) as c:
        _, result, history = snapshot(c, pid)
    return {**result, 'history': history[page * 5:page * 5 + 5],
        'history_total': len(history), 'history_page': page}


def save(path, pid, body, actor, key, actor_name):
    from .energy_workflow import require_plan_context
    allowed = {'source_id', 'day', 'cutoff', 'mode', 'digest', 'item_key', 'state',
        'reason', 'confirmed', 'expected_simulation_revision', 'review_revision'}
    if not isinstance(body, dict) or set(body) - allowed:
        raise ValueError('校验内容包含未登记字段')
    if body.get('confirmed') is not True or body.get('state') not in STATES:
        raise ValueError('请选择并明确确认本条校验结论')
    why = body.get('reason', '')
    if not isinstance(why, str) or len(why.strip()) > 1200 or (body['state'] != 'verified' and len(why.strip()) < 3):
        raise ValueError('待补充或不通过时，请填写至少三个字的意见')
    payload = {'operation': ACTION, 'plan_id': pid, 'body': body}
    with opened(path, write=True) as c:
        prior = command_result(c, key, actor, payload)
        if prior:
            return prior
        p, report, _ = snapshot(c, pid)
        require_plan_context(p, body)
        if p['archive']:
            raise ValueError('已归档版本的校验记录只读')
        latest = c.execute('SELECT max(version) FROM energy_plan WHERE family_id=?', (p['family_id'],)).fetchone()[0]
        if p['version'] != latest:
            raise ValueError('已有更新版本，请回到当前版本逐条校验')
        from .energy_simulation_effects import guard_plan
        scope = guard_plan(c, p, body)
        if scope and scope['current_business_time'] >= p['coverage_end']:
            raise ValueError('覆盖时段已经结束，历史校验记录只读')
        if body.get('digest') != report['digest']:
            raise ValueError('方案内容或引用依据已变化，请重新打开本条校验')
        item = next((x for x in report['items'] if x['key'] == body.get('item_key')), None)
        if not item:
            raise ValueError('此条目不属于当前方案')
        revision = body.get('review_revision', 0)
        if type(revision) is not int or revision != item['review_revision']:
            raise ValueError('本条已有新的审核意见，请核对最新结论后重新校验')
        if not report['ready']:
            raise ValueError('本版研判尚未完成，不能校验为完整方案')
        if body['state'] == 'verified' and item['outside_scope']:
            raise ValueError('引用含本版范围外或已失效的风险，请重新研判')
        if body['state'] == 'verified' and not item['evidence_complete']:
            raise ValueError('本条引用依据不完整，不能确认通过')
        action(c, actor, ACTION, pid, {'digest': report['digest'], 'item_key': item['key'],
            'title': item['title'], 'state': body['state'], 'reason': why.strip(),
            'actor_name': actor_name or '姓名未提供'})
        result = {'plan_id': pid, 'message': '本条校验记录已保存'}
        remember(c, key, actor, payload, result)
        return result


def require_adoption_checks(c, pid, body):
    """Completed professional advice requires checks through every archive entry."""
    p, report, _ = snapshot(c, pid)
    if p['analysis'].get('mode')=='llm_assisted' and p['analysis'].get('status')!='succeeded':
        raise ValueError('本版研判尚未完成，不能采用归档；请完成重新研判后逐条核对')
    # Older tools-only research archives remain research records, not advice approval.
    if p['analysis'].get('mode') == 'llm_assisted' and p['analysis'].get('status') == 'succeeded' and not report['all_passed']:
        raise ValueError('本版方案尚有未通过的条目，请完成逐条人工校验后再采用归档')
    if p['analysis'].get('mode') == 'llm_assisted' and body.get('review_token') != report['review_token']:
        raise ValueError('逐条审核记录已变化，请核对最新审核结论后再确认归档')
