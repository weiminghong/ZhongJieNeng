"""Read-only quality → original cell → fixed prediction dependency navigation.

Counts describe source cells, never feature contributions or changed predictions.
Only the selected day's retained runs are considered; no parent-source fallback.
"""
from collections import Counter
from datetime import datetime, timedelta
import json
import math

from . import energy_ingest as ingest, energy_model_services as services
from .energy_contracts import MODULES, hours, instant
from .energy_store import opened
from .energy_time_policy import qualify_field
from .energy_views import GROUPS, feature_name, rows_for_day
from .energy_observations import role_name


STATES = {
    'missing': '原值缺失', 'invalid': '原值非有效数值', 'zero': '真实零值',
    'negative': '原始负值', 'positive': '正值', 'text': '时间或标识',
    'not_visible': '截止时不可见',
}
OPINIONS = {'open': '待核对', 'noted': '已记录意见', 'needs_review': '待复查',
            'rejected': '不作修正', 'correction_recorded': '研究修正已保存，待复查',
            'reviewed': '研究修正已复查'}
PAGE_SIZE = 5


def _page(items, page, query='', keys=('name',)):
    if isinstance(page, bool) or not isinstance(page, int) or page < 0:
        raise ValueError('请选择有效页码')
    if not isinstance(query, str) or len(query) > 120:
        raise ValueError('搜索内容不能超过一百二十字')
    needle = query.strip().casefold()
    filtered = [x for x in items if not needle or any(needle in str(x.get(k, '')).casefold() for k in keys)]
    total = len(filtered)
    pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
    page = min(page, pages - 1)
    return {'items': filtered[page*PAGE_SIZE:(page+1)*PAGE_SIZE], 'page': page,
            'pages': pages, 'page_size': PAGE_SIZE, 'total': total, 'query': query}


def _counts(cells):
    counts = Counter(x['state'] for x in cells)
    return [{'key': key, 'name': name, 'count': counts[key]} for key, name in STATES.items()]


def _cell(row, field, scope):
    key = field['key']
    value = row['values'].get(key)
    original = row['original'].get(key)
    numeric = field.get('role') not in ingest.NONNUMERIC | {'attribute'} and field.get('group') not in ('identity', 'location')
    visibility = '该小时已到研究观察截止；不表示原发布时点已核验'
    visible = row['end_at'] <= scope['cutoff']
    if scope['mode'] == 'strict':
        if not numeric:
            visible, visibility = True, '原行时间与对象标识'
        else:
            # Test availability independently of missingness. Missing is not a
            # fabricated late publication, and late values must not leak sign.
            q = qualify_field(value if isinstance(value, (float, int)) and math.isfinite(value) else 0,
                              field, row['timing'].get(key), target_start=row['start_at'],
                              target_end=row['end_at'], cutoff=scope['cutoff'])
            visible, visibility = q['available'], q['reason']
    elif not visible:
        visibility = '该小时尚未到研究观察截止'
    timing = row['timing'].get(key)
    correction_time = timing.get('research_known_at') if isinstance(timing, dict) else None
    if correction_time and instant(correction_time) > scope['cutoff']:
        visible, visibility = False, '该研究修正版本形成于所选截止之后'
    if not visible:
        state = 'not_visible'
    elif value is None or value == '':
        state = 'missing' if original is None or str(original).strip().lower() in ('', 'nan', 'null', 'none') or not numeric else 'invalid'
    elif not numeric:
        state = 'text'
    elif isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        state = 'invalid'
    else:
        state = 'zero' if value == 0 else 'negative' if value < 0 else 'positive'
    attention = state in ('missing', 'invalid') or (key == 'solar_actual_mw' and state == 'negative')
    note = '负价格是保留的市场原值，不自动判错' if state == 'negative' and field['group'] in ('price', 'spread') else ''
    if key == 'solar_actual_mw' and state == 'negative':
        note = '原始负功率保留，需核对口径；模型比较值单独截零，不改原件'
    jump = {**scope, 'selected_start': row['start_at'], 'field': key, 'group': field['group']}
    return {'start': row['start_at'], 'end': row['end_at'], 'source_row': row['source_row'],
            'interval_id': row['id'], 'field': key, 'field_name': field['name'],
            'group': field['group'], 'group_name': GROUPS.get(field['group'], '其他原始字段'),
            'role_name': role_name(field['role']), 'unit': field['unit'],
            'value_name': '本版本研究修正值' if field.get('role') == 'research_correction' else '本版本原值',
            'state': state, 'state_name': STATES[state], 'visible': visible,
            'visibility_reason': visibility, 'value': value if visible and state != 'invalid' else None,
            'original': original if visible else None,
            'pv_comparison': max(0, value) if visible and key == 'solar_actual_mw' and state in ('zero', 'negative', 'positive') else None,
            'valid_start': instant(datetime.fromisoformat(row['start_at']) - timedelta(hours=1)) if key in ('shortwave_radiation', 'direct_radiation', 'diffuse_radiation') else row['start_at'],
            'valid_end': row['start_at'] if key in ('shortwave_radiation', 'direct_radiation', 'diffuse_radiation') else row['end_at'],
            'attention': attention, 'note': note, 'jump': jump}


def _registered(c, scope, cells):
    lookup = {(x['interval_id'], x['field']): x for x in cells}
    items = []
    bounds = hours(scope['day'])
    rows = c.execute('SELECT i.*,a.decision,a.reason,a.application_id,d.new_source_id FROM energy_data_issue i '
                     'LEFT JOIN energy_data_issue_action a ON a.id=(SELECT id FROM energy_data_issue_action '
                     'WHERE issue_id=i.id ORDER BY rowid DESC LIMIT 1) '
                     'LEFT JOIN energy_data_application d ON d.id=a.application_id '
                     'WHERE i.source_id=? AND i.start_at>=? AND i.start_at<? ORDER BY i.start_at,i.field_key,i.rowid',
                     (scope['source_id'], bounds[0]['start'], bounds[-1]['end']))
    for row in rows:
        cell = lookup.get((row['interval_id'], row['field_key']))
        if not cell or not cell['visible']:
            continue
        # Preview issues can concern a different candidate file at the same
        # timestamp. A matching interval ID alone does not identify its value.
        if row['preview_id']:
            if row['source_row'] != cell['source_row'] or json.loads(row['original_json']) != cell['original']:
                continue
        state = row['decision'] or 'open'
        items.append({'id': row['id'], 'name': cell['field_name'], 'field': cell['field'],
                      'start': cell['start'], 'source_row': cell['source_row'],
                      'message': row['message'], 'state': state, 'state_name': OPINIONS[state],
                      'last_opinion': row['reason'], 'jump': cell['jump'],
                      'correction': {'application_id': row['application_id'], 'new_source_id': row['new_source_id'],
                                     'name': '研究修正另存版本，原值保留'} if row['new_source_id'] else None,
                      'opinion_target': {'issue_id': row['id'], 'source_id': scope['source_id']}})
    return items


def _dependencies(c, scope, ctx, fields, cells, findings):
    """Evidence is a real manifest leaf AND an intersecting retained run hour."""
    runs, specs, unknown = {}, {}, {}
    for item in ctx['coverage']:
        rid = item['run_id']
        if not rid:
            continue
        run = c.execute('SELECT * FROM energy_run WHERE id=? AND source_id=?', (rid, scope['source_id'])).fetchone()
        model = c.execute('SELECT * FROM energy_model WHERE id=? AND source_id=?',
                          (run['model_id'], scope['source_id'])).fetchone() if run else None
        if not model:
            raise ValueError('固定运行的模型来源不完整，请核对该版本登记')
        module = item['key']
        runs[module] = dict(run)
        specs[module], unknown[module] = ingest._dependency_specs(c, scope['source_id'], json.loads(model['manifest']))
    edges = []
    per_cell = {}
    finding_keys = {(x['start'], x['field']) for x in findings}
    for cell in cells:
        hit_modules = set()
        if (cell['start'], cell['field']) not in finding_keys:
            continue
        begin, end = datetime.fromisoformat(cell['start']), datetime.fromisoformat(cell['end'])
        for module, run in runs.items():
            rules = [r for r in specs[module] if r['field'] == cell['field']]
            for point in ctx['points']:
                if not point['predictions'].get(module):
                    continue
                target = datetime.fromisoformat(point['start'])
                for rule in rules:
                    lo, hi = target + timedelta(hours=rule['start']), target + timedelta(hours=rule['end'])
                    if begin >= hi or end <= lo:
                        continue
                    name, _, _ = feature_name(rule['feature'], fields)
                    hit_modules.add(module)
                    edges.append({'module': module, 'name': MODULES[module]['name'], 'run_id': run['id'],
                                  'model_id': run['model_id'], 'target_start': point['start'],
                                  'source_start': cell['start'], 'field': cell['field'], 'field_name': cell['field_name'],
                                  'feature': rule['feature'], 'feature_name': name,
                                  'window_start': instant(lo), 'window_end': instant(hi),
                                  'kind': 'input_window', 'reason': '已登记输入窗口覆盖该原值，需核对输入；未证明预测数值已改变',
                                  'raw_jump': cell['jump'],
                                  'prediction_jump': {**scope, 'module': module, 'run_id': run['id'], 'selected_start': point['start']}})
        per_cell[(cell['start'], cell['field'])] = hit_modules
    # Propagate only the actual bound baseline at the SAME target hour.
    direct = list(edges)
    for module, run in runs.items():
        if not run['baseline_id']:
            continue
        for edge in direct:
            if edge['run_id'] != run['baseline_id']:
                continue
            point = next((p for p in ctx['points'] if p['start'] == edge['target_start']), None)
            if not point or not point['predictions'].get(module):
                continue
            per_cell[(edge['source_start'], edge['field'])].add(module)
            edges.append({**edge, 'module': module, 'name': MODULES[module]['name'],
                          'run_id': run['id'], 'model_id': run['model_id'], 'baseline_id': run['baseline_id'],
                          'kind': 'bound_baseline', 'reason': '该修订在同一小时真实引用上述日前基线，需一并核对',
                          'prediction_jump': {**scope, 'module': module, 'run_id': run['id'], 'selected_start': point['start']}})
    for cell in findings:
        affected = per_cell.get((cell['start'], cell['field']), set())
        cell['affected_tasks'] = [{'module': k, 'name': MODULES[k]['name']} for k in MODULES if k in affected]
        known = any(r['field'] == cell['field'] for rs in specs.values() for r in rs)
        cell['dependency_state'] = 'matched_window' if affected else 'input_outside_window' if known else 'no_fixed_run' if not runs else 'unresolved' if any(unknown.values()) else 'background'
        cell['dependency_note'] = ('存在同日固定结果的输入或基线依赖' if affected else
                                   '字段已入模，但本次原值未落入当前日保存结果的输入窗口' if known else
                                   '当前日没有可核对的固定运行，未将该字段判为纯背景，也未借用其他日期预测' if not runs else
                                   '未证实影响；部分模型依赖尚未核全，不能判定为纯背景' if any(unknown.values()) else
                                   '当前固定模型没有此字段的输入依赖，仅作背景资料')
    tasks = []
    for module, definition in MODULES.items():
        related = [e for e in edges if e['module'] == module]
        points = ctx['points']
        tasks.append({'module': module, 'name': definition['name'], 'run_id': runs.get(module, {}).get('id'),
                      'prediction_count': sum(p['predictions'].get(module) is not None for p in points),
                      'missing_prediction_count': sum(p['predictions'].get(module) is None for p in points),
                      'prediction_scope_name': '当前固定业务日全部小时',
                      'affected_prediction_count': len({e['target_start'] for e in related}),
                      'affected_cell_count': len({(e['source_start'], e['field']) for e in related}),
                      'unresolved_feature_count': len(unknown.get(module, [])),
                      'state_name': '需核对依赖窗口' if related else '当前范围无保存运行' if module not in runs else '未证实本范围问题影响此任务'})
    return tasks, edges


def _plans(c, scope, edges):
    items = []
    for row in c.execute('SELECT * FROM energy_plan WHERE source_id=? AND day=? ORDER BY rowid', (scope['source_id'], scope['day'])):
        if scope.get('plan_id') and row['id'] != scope['plan_id']:
            continue
        refs, points = json.loads(row['runs_json']), json.loads(row['points_json'])
        starts = {p['start'] for p in points}
        affected = sorted({e['target_start'] for e in edges if e['run_id'] in refs.values() and e['target_start'] in starts})
        if not affected:
            continue
        items.append({'plan_id': row['id'], 'version': row['version'], 'name': '研究方案第'+str(row['version'])+'版',
                      'affected_hour_count': len(affected), 'reason': '该方案固定引用上述运行和小时；未改写方案或确认结果失效',
                      'jump': {'source_id': scope['source_id'], 'day': row['day'], 'mode': row['mode'],
                               'cutoff': row['cutoff_at'], 'plan_id': row['id'], 'bundle_id': row['bundle_id'], 'selected_start': affected[0]}})
    return items


def _saved_impacts(c, scope, cells):
    """Existing correction receipts stay separate from current dependency checks."""
    starts = {x['start'] for x in cells}
    fields = {x['field'] for x in cells}
    names = {'source': '资料版本', 'input': '输入快照', 'model_dependency': '模型依赖核对',
             'run': '保存预测', 'plan': '研究方案', 'review': '研究复盘'}
    items = []
    for row in c.execute('SELECT * FROM energy_data_impact WHERE source_id=? ORDER BY rowid', (scope['source_id'],)):
        evidence = json.loads(row['scope_json'])
        if scope['day'] not in evidence.get('dates', []):
            continue
        if not fields.intersection(evidence.get('fields', [])):
            continue
        matching = starts.intersection(evidence.get('starts', []))
        if scope.get('selected_start') and not matching:
            continue
        # A receipt is historical evidence, not a run in the child source.
        items.append({'id': row['id'], 'application_id': row['application_id'],
                      'source_id': row['source_id'], 'new_source_id': row['affected_source_id'],
                      'name': names[row['kind']], 'reason': row['reason'],
                      'created_at': row['created_at'], 'matched_hour_count': len(matching),
                      'run_id': row['run_id'], 'plan_id': row['plan_id'], 'review_id': row['review_id'],
                      'state_name': '已登记版本变更影响，未执行重算',
                      'note': '此记录属于原来源变更回执，不代表新版本已产生预测或完成复查'})
    return items


def navigation(path, body, *, page=0, query='', field_page=0, field_query='',
               cell_page=0, cell_query='', cell_state=None, registered_page=0, registered_query='',
               evidence_page=0, evidence_query='', plan_page=0, plan_query='',
               impact_page=0, impact_query='', access=None):
    """DTO lists are independently searchable and capped at five rows.

    body: existing model-service selection, optional module (defaults pv_day),
    plus field/group. selected_start filters the original row, not target hours.
    Finding counts are unique cells; registered notes have a separate count.
    """
    if access is None:
        raise PermissionError('请使用当前登录身份读取质量资料')
    services._access(access)
    if 'research' not in access.environments or not access.scopes:
        raise PermissionError('当前身份无权读取此研究范围')
    if not isinstance(body, dict):
        raise ValueError('请选择完整质量核对范围')
    services._body({**body, 'module': body.get('module', 'pv_day')}, extra=('field', 'group'))
    if body.get('family', 'registered_supervised') != 'registered_supervised':
        raise ValueError('本入口核对四核心监督模型保存结果；其他模型请使用其独立输入合同')
    # Validate pagination before doing source or asset reads.
    for p, q in ((page, query), (field_page, field_query), (cell_page, cell_query),
                 (registered_page, registered_query), (evidence_page, evidence_query), (plan_page, plan_query),
                 (impact_page, impact_query)):
        _page([], p, q)
    if cell_state is not None and cell_state not in STATES:
        raise ValueError('请选择已有的原值状态')
    with opened(path) as c:
        c.execute('BEGIN')  # One read snapshot across counts, records and fixed runs.
        selection = {k: v for k, v in body.items() if k not in ('field', 'group')}
        selection.setdefault('module', 'pv_day')
        scope, ctx, source, selected_model, selected_run, _ = services._selection(c, selection, require_model=False)
        if selected_model and selected_run and selected_model['id'] != selected_run['model_id']:
            raise ValueError('质量影响须使用固定运行自身的模型，不能替换输入合同')
        scope['module'] = selection['module']
        scope['run_id'] = next(x['run_id'] for x in ctx['coverage'] if x['key'] == selection['module'])
        fields = source['metadata']['fields']
        selected_fields = fields
        for key, attr in (('field', 'key'), ('group', 'group')):
            if body.get(key) is not None:
                if not isinstance(body[key], str) or body[key] not in {f[attr] for f in fields}:
                    raise ValueError('请选择当前来源已有的字段或字段组')
                selected_fields = [f for f in selected_fields if f[attr] == body[key]]
        if not selected_fields:
            raise ValueError('字段不属于当前所选数据组')
        rows = rows_for_day(c, scope['source_id'], scope['day'])
        rows = [r for r in rows if not scope.get('selected_start') or r['start_at'] == scope['selected_start']]
        cells = []
        for r in rows:
            r.update(values=json.loads(r['values_json']), original=json.loads(r['original_json']), timing=json.loads(r['availability_json']))
            cells.extend(_cell(r, f, scope) for f in selected_fields)
        registered = _registered(c, scope, cells)
        registered_keys = {(r['start'], r['field']) for r in registered}
        findings = [x for x in cells if x['attention'] or (x['start'], x['field']) in registered_keys]
        for x in findings:
            x['registered_count'] = sum((r['start'], r['field']) == (x['start'], x['field']) for r in registered)
            x['name'] = x['field_name']
        tasks, edges = _dependencies(c, scope, ctx, fields, cells, findings)
        field_rows = []
        for f in selected_fields:
            subset = [x for x in cells if x['field'] == f['key']]
            field_rows.append({'field': f['key'], 'name': f['name'], 'unit': f['unit'],
                               'group': f['group'], 'group_name': GROUPS.get(f['group'], '其他原始字段'),
                               'count': len(subset), 'distribution': _counts(subset),
                               'finding_count': sum(x in findings for x in subset)})
        groups = [{'key': g, 'name': GROUPS.get(g, '其他原始字段'),
                   'count': sum(x['group'] == g for x in cells),
                   'distribution': _counts([x for x in cells if x['group'] == g])}
                  for g in dict.fromkeys(f['group'] for f in selected_fields)]
        heatmap = [{'start': r['start_at'], 'end': r['end_at'],
                    'distribution': _counts([x for x in cells if x['start'] == r['start_at']]),
                    'finding_count': sum(x['start'] == r['start_at'] for x in findings)} for r in rows]
        return {'scope': {**scope, **{k: body[k] for k in ('field', 'group') if body.get(k) is not None}},
                'source_name': source['metadata']['name'], 'source_mode': source['metadata'].get('source_mode'),
                'summary': {'row_count': len(rows), 'field_count': len(selected_fields), 'cell_count': len(cells),
                            'finding_cell_count': len(findings), 'registered_issue_count': len(registered),
                            'distribution': _counts(cells)}, 'groups': groups, 'hours': heatmap,
                'fields': _page(field_rows, field_page, field_query, ('name', 'group_name')),
                'cells': _page([x for x in cells if cell_state is None or x['state'] == cell_state], cell_page, cell_query, ('field_name', 'start', 'state_name')),
                'issues': _page(findings, page, query, ('field_name', 'start', 'state_name')),
                'registered_issues': _page(registered, registered_page, registered_query, ('name', 'message', 'start', 'state_name')),
                'tasks': tasks, 'evidence': _page(edges, evidence_page, evidence_query, ('name', 'field_name', 'feature_name', 'target_start', 'source_start')),
                'plans': _page(_plans(c, scope, edges), plan_page, plan_query),
                'saved_impacts': _page(_saved_impacts(c, scope, cells), impact_page, impact_query, ('name', 'reason', 'created_at')),
                'causal_attribution': False, 'read_only': True,
                'notice': '质量分布按当前来源、日期、截止和字段范围逐格统计；研究修正值与留存原件值分列。负价不自动判错；缺预测独立计数。影响仅证明当前日固定预测的输入窗口或基线引用，不代表贡献比例或预测已改变。未登记依赖明确留空；未自动创建问题、修正或人工审核。'}
