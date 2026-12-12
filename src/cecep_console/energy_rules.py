"""Versioned applicability checks and research calculations for the CAISO study.

Only the programs below execute. A document binding never supplies a fee formula
or a market permission by itself. Saved receipts and uses are append-only.
"""
from __future__ import annotations

from datetime import date, datetime
import json
import re

from .energy_contracts import finite, instant, require_actor
from .energy_store import opened, source, ident, now, encoded, digest, action, command_result, remember
from .knowledge_core import Access, require_role, get_version, get_clause

VERSION = '1.0'
ROLES = {
    'model_description': '模型说明',
    'official_market_rule': '官方市场规则', 'enterprise_policy': '企业制度',
    'case': '参考案例', 'research_reference': '研究参考',
}
PROGRAMS = {
    'context_eligibility': {'name': '范围与输入资格检查', 'unit': '', 'required': {}, 'formula': '逐项检查来源、时点、主体、环节、有效期及必需输入'},
    'power_to_energy': {'name': '研究估算电量', 'unit': 'MWh', 'required': {'power_mw': 'MW', 'duration_h': 'h'}, 'formula': '明确功率 × 明确持续时间；未绑定原区间时属于研究假设'},
    'gross_value_reference': {'name': '研究毛额参考', 'unit': 'USD', 'required': {'energy_mwh': 'MWh', 'price_usd_mwh': 'USD/MWh'}, 'formula': '明确研究电量 × 明确研究价格；未扣费用，不是净收益'},
    'declaration_reference': {'name': '分时电量研究参考', 'unit': 'MWh', 'required': {}, 'formula': '固定方案功率参考 × 原始区间真实时长；不执行申报'},
    'quote_reference': {'name': '逐小时价格研究参考', 'unit': 'USD/MWh', 'required': {}, 'formula': '读取固定方案的价格参考；不执行报价'},
}
SCOPE = {'source_id', 'day', 'cutoff', 'mode', 'context_key', 'bundle_id', 'plan_id'}


def _text(value, name, *, minimum=1, maximum=1200):
    if not isinstance(value, str) or not minimum <= len(value.strip()) <= maximum:
        raise ValueError('请填写'+name)
    return value.strip()


def _fields(body, allowed, required=()):
    if not isinstance(body, dict) or set(body)-set(allowed):
        raise ValueError('请求包含未登记内容；身份、规则程序和结果由系统核对')
    if any(k not in body for k in required):
        raise ValueError('请填写完整的业务范围与本次操作内容')
    for key,value in body.items():
        if key.endswith('_id') and value is not None:
            _text(value,'引用对象',maximum=200)


def _access(access=None, actor=None, write=False):
    access = access or Access(principal=actor or 'intranet', environments=('research',))
    require_role(access, 'editor' if write else 'reader')
    if 'internal' not in access.visibilities:
        raise PermissionError('规则与方案含内部项目资料，当前身份无权读取')
    if actor is not None and access.principal != actor:
        raise PermissionError('操作身份与当前登录身份不一致')
    return access


def _date(value, label):
    if value is None:
        return None
    try:
        return date.fromisoformat(value).isoformat()
    except (ValueError, TypeError):
        raise ValueError(label+'无效，请填写完整日期') from None


def _scope(c, body):
    from .energy_context import checked_context
    from .energy_workflow import plan_detail
    if any(not isinstance(body.get(k), str) or not body[k] for k in ('source_id', 'day', 'cutoff', 'mode', 'context_key')):
        raise ValueError('请选择完整来源、日期、观察截止和研究模式')
    b = {k: body[k] for k in SCOPE if k in body}
    plan = plan_detail(c, b['plan_id']) if b.get('plan_id') else None
    if plan:
        if any(plan[k] != b[v] for k, v in [('source_id', 'source_id'), ('day', 'day'), ('mode', 'mode')]) or plan['cutoff_at'] != instant(b['cutoff']):
            raise ValueError('方案与当前来源、日期或观察截止不同')
        if b.get('bundle_id') and b['bundle_id'] != plan['bundle_id']:
            raise ValueError('所选固定结果与方案原运行不同')
        b['bundle_id'] = plan['bundle_id']
    ctx = checked_context(c, b)
    if ctx['context_key'] != body['context_key']:
        raise ValueError('业务范围或预测版本已变化，请按原范围重新核对')
    result = {k: ctx[k] for k in ('source_id', 'day', 'cutoff', 'mode', 'context_key')}
    result['runs'] = {v['key']: v['run_id'] for v in ctx['coverage']}
    if b.get('bundle_id'):
        result['bundle_id'] = b['bundle_id']
    if plan:
        result['plan_id'] = plan['id']
    return result, ctx, plan


def _bound_document(c, sid, document_id, project_document_id, access, *, clause_id=None, require_active=True):
    if document_id and project_document_id:
        raise ValueError('一次只绑定一种原文资料')
    if not document_id and not project_document_id:
        return None
    if project_document_id:raise ValueError('项目材料不属于业务资料，不能绑定或执行')
    project = False
    table = 'energy_project_document' if project else 'energy_document'
    row = c.execute('SELECT * FROM '+table+' WHERE id=? AND source_id=?', (project_document_id or document_id, sid)).fetchone()
    if not row:
        raise ValueError('原文没有绑定当前资料来源')
    if c.execute('SELECT 1 FROM energy_project_document WHERE knowledge_version_id=?',(row['knowledge_version_id'],)).fetchone():raise ValueError('开发资料不能改名后接回业务')
    from .energy_knowledge import knowledge_path
    from .storage import Store
    with Store(knowledge_path(), readonly=True) as store:
        version = get_version(store, row['knowledge_version_id'], access)
        if require_active and version['state'] != 'published':
            raise ValueError('原文尚未发布或已撤回，不能新增执行依据')
        clause = get_clause(store, clause_id, access, require_published=False) if clause_id else None
        if clause and clause['version_id'] != row['knowledge_version_id']:
            raise ValueError('所选段落不属于绑定的原文版本')
    return {
        'document_id': document_id, 'project_document_id': project_document_id,
        'knowledge_version_id': row['knowledge_version_id'], 'title': version['title'],
        'authority': version['authority'], 'market': version['market'],
        'effective_from': version['effective_from'], 'effective_to': version['effective_to'],
        'available_at': row['available_at'] if not project else version['published_at'] or version['ingested_at'],
        'ingested_at': version['ingested_at'], 'role': 'project_requirement' if project else {'official_rule': 'official_market_rule', 'model_contract': 'model_description', 'research_reference': 'research_reference'}[row['purpose']],
        'clause_id': clause_id, 'quote': clause['text'] if clause else None, 'state': version['state'],
    }


def classify_knowledge(path, body, actor, key, access=None):
    actor = require_actor(actor); access = _access(access, actor, True)
    _fields(body, {'source_id', 'document_id', 'project_document_id', 'parent_id', 'role', 'scope', 'reason'}, ('source_id', 'role', 'reason'))
    why = _text(body['reason'], '分类依据', minimum=3)
    if not isinstance(body['role'],str) or body['role'] not in ROLES:
        raise ValueError('请选择已登记的资料角色')
    if not isinstance(body.get('scope', {}), dict):
        raise ValueError('资料范围须明确填写')
    declared=body.get('scope',{})
    _fields(declared,{'market','stages','subject_types','valid_from','valid_until'})
    if 'market' in declared and declared['market']!='CAISO':raise ValueError('当前分类不得替换已确认的CAISO市场')
    if any(not isinstance(declared.get(k,[]),list) or any(not isinstance(x,str) or not x for x in declared.get(k,[])) for k in ('stages','subject_types')):raise ValueError('资料范围中的环节和主体须逐项填写')
    if any(x not in ('day_ahead','intraday','review') for x in declared.get('stages',[])):raise ValueError('资料范围包含未知业务环节')
    for k in ('valid_from','valid_until'):_date(declared.get(k),'资料适用日期')
    with opened(path, write=True) as c:
        prior = command_result(c, key, actor, body)
        if prior: return prior
        doc = _bound_document(c, body['source_id'], body.get('document_id'), body.get('project_document_id'), access)
        if not doc: raise ValueError('请先绑定真实原文版本')
        if doc['role'] == 'project_requirement' and body['role'] != 'project_requirement':
            raise ValueError('项目材料只能作为项目要求，不能改成官方规则或企业制度')
        if body['role'] == 'official_market_rule' and (doc['role'] != 'official_market_rule' or doc['authority'] != 'official'):
            raise ValueError('该资料没有已登记的官方来源，不能分类为官方市场规则')
        if body['role'] == 'enterprise_policy' and doc['authority'] != 'enterprise':
            raise ValueError('企业制度须有企业原件，研究说明不能替代')
        old = c.execute('SELECT * FROM energy_knowledge_role WHERE source_id=? AND document_id IS ? AND project_document_id IS ? ORDER BY version DESC LIMIT 1', (body['source_id'], body.get('document_id'), body.get('project_document_id'))).fetchone()
        if (body.get('parent_id') or None) != (old['id'] if old else None):
            raise ValueError('资料角色已有新版本，请查看后再追加分类')
        oid = ident('knowledge_role'); version = old['version']+1 if old else 1
        c.execute('INSERT INTO energy_knowledge_role VALUES(?,?,?,?,?,?,?,?,?,?,?)', (oid, now(), actor, body['source_id'], body.get('document_id'), body.get('project_document_id'), body.get('parent_id'), version, body['role'], encoded(body.get('scope', {})), encoded({'reason': why, 'document': doc})))
        action(c, actor, 'knowledge_role_classified', oid, {'version': version, 'role': body['role']})
        result = {'id': oid, 'version': version, 'role': body['role'], 'name': ROLES[body['role']], 'message': '资料角色及原版本已保存'}
        remember(c, key, actor, body, result); return result


def _definition(body):
    raw = body.get('definition', {})
    _fields(raw, {'market', 'stage', 'subject_types', 'valid_from', 'valid_until', 'required_inputs', 'purpose', 'clause_id', 'reason'}, ('market', 'stage', 'purpose', 'reason'))
    if raw['market'] != 'CAISO' or raw['stage'] not in ('day_ahead', 'intraday', 'review', 'any'):
        raise ValueError('当前规则须明确CAISO市场及业务环节')
    types = raw.get('subject_types', [])
    if not isinstance(types, list) or len(types) > 12 or any(not isinstance(x, str) or not x.strip() for x in types):
        raise ValueError('适用主体类型不完整')
    req = raw.get('required_inputs', [])
    if not isinstance(req, list) or len(req) > 24:
        raise ValueError('必需输入过多或格式不正确')
    seen = set()
    for field in req:
        _fields(field, {'key', 'name', 'unit'}, ('key', 'name', 'unit'))
        if not all(isinstance(field[k], str) and field[k].strip() for k in field) or field['key'] in seen:
            raise ValueError('必需输入须有唯一名称、业务说明和单位')
        seen.add(field['key'])
    start, end = _date(raw.get('valid_from'), '生效日期'), _date(raw.get('valid_until'), '失效日期')
    if start and end and start > end:
        raise ValueError('失效日期不得早于生效日期')
    return {**raw, 'valid_from': start, 'valid_until': end, 'subject_types': types, 'required_inputs': req,
            'purpose': _text(raw['purpose'], '规则用途', minimum=3), 'reason': _text(raw['reason'], '程序与原文的对应说明', minimum=3)}


def register_rule(path, body, actor, key, access=None):
    actor = require_actor(actor); access = _access(access, actor, True)
    _fields(body, {'source_id', 'name', 'kind', 'program', 'document_id', 'project_document_id', 'parent_id', 'definition'}, ('source_id', 'name', 'kind', 'program', 'definition'))
    name = _text(body['name'], '规则名称', maximum=100)
    if body['kind'] not in ('technical_check', 'research_assumption', 'official_rule', 'enterprise_policy') or not isinstance(body['program'],str) or body['program'] not in PROGRAMS:
        raise ValueError('此规则类型或计算程序未登记，不能执行未知公式')
    definition = _definition(body)
    with opened(path, write=True) as c:
        prior = command_result(c, key, actor, body)
        if prior: return prior
        source(c, body['source_id'])
        doc = _bound_document(c, body['source_id'], body.get('document_id'), body.get('project_document_id'), access, clause_id=definition.get('clause_id'))
        if body['kind'] in ('official_rule', 'enterprise_policy'):
            require_role(access, 'publisher')
            wanted = 'official' if body['kind'] == 'official_rule' else 'enterprise'
            if not doc or doc['project_document_id'] or doc['authority'] != wanted or (wanted == 'official' and doc['role'] != 'official_market_rule'):
                raise ValueError('正式规则须绑定对应责任来源的真实原文，项目书不能代替')
            if doc['market'] not in ('CAISO', '全部'):
                raise ValueError('所绑定原文不适用于CAISO，不能套用其他市场规则')
            if not doc['clause_id']:
                raise ValueError('正式规则须定位原文条款，不能只绑定整份文档')
        definition['document'] = doc
        parent = c.execute('SELECT * FROM energy_rule_version WHERE id=?', (body.get('parent_id'),)).fetchone() if body.get('parent_id') else None
        if body.get('parent_id') and (not parent or parent['source_id'] != body['source_id']):
            raise ValueError('父规则不属于当前来源')
        if parent and parent['kind'] in ('official_rule','enterprise_policy'):
            require_role(access,'publisher')
        if parent and c.execute('SELECT max(version) FROM energy_rule_version WHERE family_id=?', (parent['family_id'],)).fetchone()[0] != parent['version']:
            raise ValueError('规则已有后续版本，不能从旧版本分叉')
        oid, family = ident('rule'), parent['family_id'] if parent else ident('rule_family')
        version = parent['version']+1 if parent else 1
        c.execute('INSERT INTO energy_rule_version VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)', (oid, now(), actor, body['source_id'], family, version, body.get('parent_id'), name, body['kind'], body['program'], VERSION, body.get('document_id'), body.get('project_document_id'), encoded(definition)))
        if parent:
            _event(c, parent['id'], actor, 'superseded', definition['reason'], oid)
        action(c, actor, 'rule_version_registered', oid, {'version': version, 'kind': body['kind'], 'program': body['program'], 'official_execution': False})
        result = {'rule_id': oid, 'version': version, 'message': '规则版本已保存；每次执行仍逐项核对适用条件'}
        remember(c, key, actor, body, result); return result


def _rule(c, rule_id):
    _text(rule_id,'保存规则',maximum=200)
    r = c.execute('SELECT * FROM energy_rule_version WHERE id=?', (rule_id,)).fetchone()
    if not r: raise ValueError('规则版本不存在')
    r = dict(r); r['definition'] = json.loads(r.pop('definition_json')); return r


def _event(c, rid, actor, kind, reason, replacement=None):
    eid = ident('rule_event')
    c.execute('INSERT INTO energy_rule_event VALUES(?,?,?,?,?,?,?)', (eid, now(), actor, rid, kind, replacement, reason))
    # Only an explicit plan-use edge establishes a dependency. A later read-only
    # inspection of an archived plan must not manufacture its former rule use.
    direct = {r[0] for r in c.execute('SELECT DISTINCT u.plan_id FROM energy_rule_plan_use u JOIN energy_rule_receipt r ON r.id=u.receipt_id WHERE r.rule_id=?', (rid,))}
    plans = [r[0] for r in c.execute('WITH RECURSIVE affected(id) AS (SELECT DISTINCT u.plan_id FROM energy_rule_plan_use u JOIN energy_rule_receipt r ON r.id=u.receipt_id WHERE r.rule_id=? UNION SELECT p.id FROM energy_plan p JOIN affected a ON p.parent_id=a.id) SELECT id FROM affected', (rid,))]
    for pid in plans:
        cases = [r[0] for r in c.execute('SELECT e.id FROM energy_experience e JOIN energy_review r ON r.id=e.review_id WHERE r.plan_id=?', (pid,))]
        for case in [None]+cases:
            c.execute('INSERT INTO energy_rule_impact VALUES(?,?,?,?,?,?)', (ident('rule_impact'), now(), eid, pid, case, ('当前方案明确采用的规则已' if pid in direct else '原版本采用的规则已')+('撤回' if kind == 'withdrawn' else '有后续版本')+'；请复核当前版本适用性，原归档及经验原文保持不变'))
    action(c, actor, 'rule_changed', eid, {'rule_id': rid, 'kind': kind, 'affected_plan_count': len(plans)})
    return eid


def withdraw_rule(path, rule_id, body, actor, key, access=None):
    actor = require_actor(actor); access = _access(access, actor, True)
    _fields(body, {'source_id', 'reason'}, ('source_id', 'reason'))
    why = _text(body['reason'], '撤回理由', minimum=3)
    payload = {'rule_id': rule_id, **body}
    with opened(path, write=True) as c:
        prior = command_result(c, key, actor, payload)
        if prior: return prior
        r = _rule(c, rule_id)
        if r['kind'] in ('official_rule','enterprise_policy'):
            require_role(access,'publisher')
        if r['source_id'] != body['source_id']: raise ValueError('规则不属于当前来源')
        if c.execute('SELECT 1 FROM energy_rule_event WHERE rule_id=?', (rule_id,)).fetchone():
            raise ValueError('该版本已撤回或已有后续版本')
        eid = _event(c, rule_id, actor, 'withdrawn', why)
        result = {'rule_id': rule_id, 'event_id': eid, 'message': '规则已撤回，受影响对象已登记复核待办；旧归档未改变'}
        remember(c, key, actor, payload, result); return result


def _parameters(raw):
    if not isinstance(raw, dict) or len(raw) > 24:
        raise ValueError('请逐项填写研究参数')
    result = {}
    for key, item in raw.items():
        if not isinstance(key, str) or not key: raise ValueError('参数名称不能为空')
        _fields(item, {'value', 'unit', 'basis'}, ('value', 'unit', 'basis'))
        result[key] = {'value': finite(item['value']), 'unit': _text(item['unit'], '参数单位', maximum=40), 'basis': _text(item['basis'], '参数来源或研究假设', minimum=3)}
    return result


def _participation(c, scope, subject, stage, access):
    """Consume a previously reviewed structured conclusion, never infer from words."""
    missing = {'state': 'unknown', 'reason': '尚无当前主体、市场、环节和期间都匹配的已核验资格结论；研究参考仍可计算'}
    if not subject.get('document_id') or not subject.get('clause_id'):
        return missing
    doc = _bound_document(c, scope['source_id'], subject['document_id'], None, access, clause_id=subject['clause_id'])
    row = c.execute('SELECT applicability_json FROM energy_document WHERE id=? AND source_id=?', (subject['document_id'], scope['source_id'])).fetchone()
    reviewed = json.loads(row['applicability_json']).get('qualification') if row else None
    if not isinstance(reviewed, dict) or not doc or doc['authority'] not in ('official', 'enterprise'):
        return missing
    expected = {'subject_name': subject.get('name'), 'subject_type': subject.get('type'), 'market': 'CAISO', 'stage': stage, 'clause_id': subject['clause_id'], 'review_state': 'verified'}
    if any(not value or reviewed.get(key) != value for key, value in expected.items()):
        return missing
    if not reviewed.get('reviewed_by') or reviewed.get('decision') not in ('eligible', 'not_eligible', 'not_required'):
        return missing
    start = _date(reviewed.get('valid_from'), '资格生效日期')
    end = _date(reviewed.get('valid_until'), '资格失效日期')
    if not start or not start <= scope['day'] or (end and end < scope['day']):
        return {'state': 'not_eligible', 'reason': '已核验资格结论不覆盖当前业务日'}
    if scope['mode'] == 'strict' and (not reviewed.get('reviewed_at') or instant(reviewed['reviewed_at']) > scope['cutoff']):
        return {**missing, 'reason': '该资格结论晚于严格信息截止，不能提前采用'}
    return {'state': reviewed['decision'], 'reason': {'eligible': '已绑定相同主体、市场、环节及期间的结构化资格核验结论；未执行申报或报价', 'not_eligible': '已核验的结构化结论明确不具备当前环节资格', 'not_required': '已核验结论明确此主体在当前环节不需要报价'}[reviewed['decision']], 'document_id': subject['document_id'], 'clause_id': subject['clause_id']}


def _preview(c, body, access):
    _fields(body, SCOPE | {'rule_id', 'program', 'inputs', 'subject', 'stage', 'selected_start'}, ('source_id', 'day', 'cutoff', 'mode', 'context_key'))
    scope, ctx, plan = _scope(c, body)
    if 'selected_start' in body and body['selected_start'] is not None:
        selected=instant(body['selected_start'])
        if selected not in {p['start'] for p in ctx['points']}:raise ValueError('所选区间不属于当前业务日')
        scope['selected_start']=selected
    rule = _rule(c, body['rule_id']) if body.get('rule_id') else None
    if rule and rule['source_id'] != scope['source_id']: raise ValueError('规则与当前来源不同')
    if rule and rule['program_version'] != VERSION:raise ValueError('保存规则的程序版本尚未加载，请核对版本；旧回执仍可读取')
    program = rule['program'] if rule else body.get('program', 'context_eligibility')
    if not isinstance(program,str) or program not in PROGRAMS: raise ValueError('此计算程序未登记，不能执行未知公式')
    if rule and body.get('program') and body['program'] != program: raise ValueError('不能更换保存规则的计算程序')
    inputs = _parameters(body.get('inputs', {})); definition = rule['definition'] if rule else {}
    subject = body.get('subject', {})
    _fields(subject, {'name', 'type', 'document_id', 'clause_id'})
    stage = body.get('stage') or (plan['purpose'] if plan else 'intraday')
    if stage not in ('day_ahead', 'intraday', 'review'): raise ValueError('请选择明确的业务环节')
    checks = []
    def check(name, state, reason): checks.append({'name': name, 'state': state, 'reason': reason})
    check('来源与固定结果', 'passed', '使用当前来源与固定运行；原结果不替换')
    check('业务市场', 'passed' if definition.get('market', 'CAISO') == 'CAISO' else 'not_applicable', '当前市场为CAISO NP15')
    if rule:
        latest = c.execute('SELECT * FROM energy_rule_event WHERE rule_id=?'+(' AND created_at<=?' if scope['mode'] == 'strict' else '')+' ORDER BY rowid DESC LIMIT 1', (rule['id'], scope['cutoff']) if scope['mode'] == 'strict' else (rule['id'],)).fetchone()
        if latest: check('规则版本状态', 'not_applicable', '该规则已撤回或被后续版本替代；原回执仍保留')
        if scope['mode'] == 'strict' and rule['created_at'] > scope['cutoff']:
            check('规则当时可得性', 'missing', '该规则登记晚于严格信息截止，不能提前使用')
        wanted = definition.get('stage', 'any')
        check('业务环节', 'passed' if wanted in ('any', stage) else 'not_applicable', '规则适用环节为'+{'any':'不限环节','day_ahead':'日前量价','intraday':'日内修订','review':'复盘核对'}[wanted])
        start, end = definition.get('valid_from'), definition.get('valid_until')
        valid = (not start or scope['day'] >= start) and (not end or scope['day'] <= end)
        check('有效日期', 'missing' if not start and rule['kind'] in ('official_rule','enterprise_policy') else 'passed' if valid else 'not_applicable', '按目标业务日检查生效与失效范围；正式规则须明确生效日期')
        types = definition.get('subject_types', [])
        if types:
            check('适用主体', 'missing' if not subject.get('type') else 'passed' if subject['type'] in types else 'not_applicable', '需与规则声明的主体类型对应')
        elif rule['kind'] in ('official_rule', 'enterprise_policy'):
            check('适用主体', 'missing', '正式规则尚未明确适用主体类型')
        doc = definition.get('document')
        if doc:
            try:
                fresh = _bound_document(c, scope['source_id'], rule['document_id'], rule['project_document_id'], access, clause_id=doc.get('clause_id'))
            except ValueError as exc:
                fresh = None;check('原文状态','not_applicable',str(exc))
            if fresh:
                valid = (not fresh['effective_from'] or scope['day'] >= fresh['effective_from']) and (not fresh['effective_to'] or scope['day'] <= fresh['effective_to'])
                if fresh['role']=='project_requirement' and scope['mode']=='reconstruction':
                    check('原文用途','passed','当前项目要求仅用于研究方法参考，不作为历史业务日的官方政策')
                else:
                    check('原文有效日期', 'passed' if valid else 'not_applicable', '原文自身有效期独立于登记规则版本')
            if fresh and scope['mode'] == 'strict':
                available = fresh.get('available_at')
                check('原文可得时点', 'passed' if available and instant(available) <= scope['cutoff'] and fresh['ingested_at'] <= scope['cutoff'] else 'missing', '原发布时间与收录时点均须不晚于严格截止')
    if program=='context_eligibility':
        for coverage in ctx['coverage']:
            check(coverage['name']+'结果资格','passed' if coverage['count'] else 'missing',
                  '已有当前模式可见的固定结果' if coverage['count'] else '严格截止前的发布与输入资格未证实' if scope['mode']=='strict' else '当前固定范围缺该任务保存结果，不以其他结果代替')
    if scope['mode']=='strict' and program in ('declaration_reference','quote_reference'):
        module=('pv_' if program=='declaration_reference' else 'price_')+('day' if plan and plan['purpose']=='day_ahead' else 'update')
        coverage=next(v for v in ctx['coverage'] if v['key']==module)
        check('所需模型输入资格','passed' if coverage['count'] else 'missing','仅检查当前研究参考实际依赖的任务；缺严格发布时间证明时不展示事前结果')
    required = {**PROGRAMS[program]['required'], **{f['key']: f['unit'] for f in definition.get('required_inputs', [])}}
    if set(inputs)-set(required):raise ValueError('存在当前程序或规则没有声明的参数，不能静默用于研究测算')
    for key, unit in required.items():
        check('必需参数：'+{'power_mw':'功率','duration_h':'持续时间','energy_mwh':'电量','price_usd_mwh':'研究价格'}.get(key,next((f['name'] for f in definition.get('required_inputs',[]) if f['key']==key),'已声明输入')), 'missing' if key not in inputs else 'passed' if inputs[key]['unit'] == unit else 'not_applicable', '应明确填写数值、'+unit+'单位以及来源或假设')
    try:
        participation = _participation(c, scope, subject, stage, access)
    except ValueError:
        participation = {'state':'unknown','reason':'资格资料不可用或结构化核验记录不完整；研究参考仍可继续'}
    qualification = participation['state'] in ('eligible', 'not_required')
    if rule and rule['kind'] in ('official_rule', 'enterprise_policy'):
        check('主体资格原文', 'passed' if qualification else 'not_applicable' if participation['state']=='not_eligible' else 'missing', participation['reason'])
    gaps = [x['reason'] for x in checks if x['state'] != 'passed']
    applicability = 'not_applicable' if any(x['state'] == 'not_applicable' for x in checks) else 'missing_conditions' if gaps else 'applicable'
    outputs, points = [], []
    numeric_ready = all(key in inputs and inputs[key]['unit'] == unit for key, unit in PROGRAMS[program]['required'].items())
    assumptions=program in ('power_to_energy','gross_value_reference')
    strict_blocked = scope['mode'] == 'strict' and not assumptions and any(x['state'] != 'passed' for x in checks)
    calculate = applicability == 'applicable' if program == 'context_eligibility' else numeric_ready and not strict_blocked
    formula = PROGRAMS[program]['formula']
    if calculate:
        if program == 'power_to_energy':
            power, duration = inputs['power_mw']['value'], inputs['duration_h']['value']
            if power < 0 or duration <= 0: raise ValueError('研究电量须有非负功率和正的区间时长')
            if body.get('selected_start'):
                selected=instant(body['selected_start'])
                interval=next((p for p in ctx['points'] if p['start']==selected),None)
                if interval is None:raise ValueError('所选区间不属于当前业务日')
                actual_duration=(datetime.fromisoformat(interval['end'])-datetime.fromisoformat(interval['start'])).total_seconds()/3600
                if duration!=actual_duration:raise ValueError('持续时间与所选原区间不一致；请明确使用实际区间时长或取消区间绑定作为研究假设')
                formula='明确功率 × 已核对的原始区间时长'
            outputs.append({'name': '研究估算电量', 'value': finite(power*duration), 'unit': 'MWh'})
        elif program == 'gross_value_reference':
            energy, price = inputs['energy_mwh']['value'], inputs['price_usd_mwh']['value']
            if energy < 0: raise ValueError('研究电量不能为负；负价格可按原值保留')
            outputs.append({'name': '研究毛额参考', 'value': finite(energy*price), 'unit': 'USD'})
        elif program in ('declaration_reference', 'quote_reference'):
            if not plan:
                gaps.append('先选择一份固定方案，不能按最新运行替代原参考')
                calculate = False
            else:
                chosen = body.get('selected_start')
                if chosen is not None:
                    chosen = instant(chosen)
                    if chosen not in {p['start'] for p in plan['points']}: raise ValueError('所选小时不属于当前固定方案')
                for p in plan['points']:
                    if chosen and p['start'] != chosen: continue
                    duration = (datetime.fromisoformat(p['end'])-datetime.fromisoformat(p['start'])).total_seconds()/3600
                    value = p['pv']*duration if program == 'declaration_reference' and p['pv'] is not None else p['price'] if program == 'quote_reference' else None
                    points.append({'start': p['start'], 'end': p['end'], 'value': value, 'unit': PROGRAMS[program]['unit'], 'name': PROGRAMS[program]['name'], 'state': 'available' if value is not None else 'missing'})
                if not any(p['value'] is not None for p in points):
                    calculate = False; gaps.append('固定方案缺对应功率或价格参考')
    formal_missing = ['当前没有已执行的正式金额核算程序、完整权益与费用资料']
    if not rule or rule['kind'] != 'official_rule': formal_missing.insert(0, '当前是技术检查或研究假设，不是官方市场执行规则')
    if not qualification: formal_missing.append('当前主体参与和报价资格尚未核验')
    return {
        'scope': scope, 'rule_id': rule['id'] if rule else None, 'rule_name': rule['name'] if rule else '内置技术资格检查',
        'rule_version': rule['version'] if rule else None, 'program': program, 'program_name': PROGRAMS[program]['name'], 'program_version': VERSION,
        'applicability': {'state': applicability, 'checks': checks, 'missing': gaps},
        'execution': {'state': 'succeeded' if calculate else 'blocked', 'formula': formula, 'outputs': outputs, 'points': points, 'notice': '使用逐项声明的研究假设计算，不将参数视为严格事前已知输入' if assumptions and scope['mode']=='strict' else '按代码登记的研究程序独立计算，不代表该条款适用或已获交易资格' if applicability!='applicable' and calculate else '研究检查与正式经营动作分别判断'},
        'inputs': inputs, 'subject': subject, 'stage': stage,
        'basis': definition.get('document'), 'research_only': True,
        'formal_money': {'available': False, 'value': None, 'net_revenue': None, 'missing': formal_missing},
        'declaration': {'performed': False, 'state': 'not_executed', 'reason': '研究参考不等于正式申报或报价，当前工具不执行交易'},
        'participation': participation,
        'input_qualification':{'kind':'declared_research_assumptions' if assumptions else 'saved_research_results','strict_operational':False,'reason':'研究假设与严格事前可得输入分开；不据此提升原模型或交易资格' if assumptions else '仍须逐项核对原输入、发布时点及主体条件'},
        'snapshot_kind': 'independent_post_archive_check' if plan and plan['archive'] else 'research_check',
    }


def preview(path, body, access=None):
    access = _access(access)
    with opened(path) as c: return _preview(c, body, access)


def execute(path, body, actor, key, access=None):
    actor = require_actor(actor); access = _access(access, actor, True)
    with opened(path, write=True) as c:
        prior = command_result(c, key, actor, body)
        if prior: return prior
        report = _preview(c, body, access)
        scope = report['scope']; oid = ident('rule_receipt'); fingerprint = digest(report)
        c.execute('INSERT INTO energy_rule_receipt VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)', (oid, now(), actor, scope['source_id'], report['rule_id'], scope.get('plan_id'), scope.get('bundle_id'), report['program'], report['program_version'], encoded(scope), encoded(report['inputs']), encoded(report), fingerprint))
        action(c, actor, 'rule_check_executed', oid, {'rule_id': report['rule_id'], 'state': report['execution']['state'], 'scope': scope, 'formal_money': False, 'business_declaration': False})
        result = {'receipt_id': oid, 'report': report, 'message': '实际检查回执已保存；缺项仅阻断对应计算，未执行交易'}
        remember(c, key, actor, body, result); return result


def get_receipt(path, receipt_id, access=None):
    access=_access(access)
    with opened(path) as c:
        row = c.execute('SELECT * FROM energy_rule_receipt WHERE id=?', (receipt_id,)).fetchone()
        if not row: raise ValueError('规则执行回执不存在')
        report = json.loads(row['result_json'])
        if digest(report) != row['snapshot_hash']: raise ValueError('执行回执内容校验未通过，不能作为依据')
        if report.get('basis'):
            basis=report['basis'];_bound_document(c,row['source_id'],basis.get('document_id'),basis.get('project_document_id'),access,require_active=False)
        uses = [r[0] for r in c.execute('SELECT plan_id FROM energy_rule_plan_use WHERE receipt_id=?', (receipt_id,))]
        return {'receipt_id': row['id'], 'created_at': row['created_at'], 'report': report, 'used_by_plans': uses}


def bind_to_plan(path, receipt_id, plan_id, actor, key, reason, access=None):
    actor = require_actor(actor); access = _access(access, actor, True)
    _text(receipt_id,'执行回执',maximum=200);_text(plan_id,'保存方案',maximum=200)
    why = _text(reason, '采用本回执的理由', minimum=3)
    payload = {'receipt_id': receipt_id, 'plan_id': plan_id, 'reason': why}
    from .energy_workflow import plan_detail
    with opened(path, write=True) as c:
        prior = command_result(c, key, actor, payload)
        if prior: return prior
        p = plan_detail(c, plan_id); r = c.execute('SELECT * FROM energy_rule_receipt WHERE id=?', (receipt_id,)).fetchone()
        if not r: raise ValueError('规则执行回执不存在')
        if p['archive']: raise ValueError('归档后不能追加原方案采用依据；可另存独立核查回执')
        report=json.loads(r['result_json'])
        if digest(report)!=r['snapshot_hash']:raise ValueError('执行回执内容校验未通过，不能新增采用')
        if r['program_version']!=VERSION:raise ValueError('原执行程序版本已变化，旧回执只读；请重新核验后再采用')
        if r['rule_id'] and c.execute('SELECT 1 FROM energy_rule_event WHERE rule_id=?',(r['rule_id'],)).fetchone():
            raise ValueError('原规则已撤回或被替代，旧回执可读但不能新增采用；请重新核验')
        basis=report.get('basis')
        if basis:
            _bound_document(c,r['source_id'],basis.get('document_id'),basis.get('project_document_id'),access)
        scope = json.loads(r['scope_json'])
        if (p['source_id'], p['day'], p['cutoff_at'], p['mode']) != (scope['source_id'], scope['day'], scope['cutoff'], scope['mode']) or p['runs'] != scope['runs']:
            raise ValueError('回执的来源、时间或固定运行与方案不一致')
        if c.execute('SELECT 1 FROM energy_rule_plan_use WHERE receipt_id=? AND plan_id=?', (receipt_id, plan_id)).fetchone():
            raise ValueError('此回执已被当前方案采用，不重复登记')
        c.execute('INSERT INTO energy_rule_plan_use VALUES(?,?,?,?,?)', (receipt_id, plan_id, now(), actor, why))
        from .energy_business_rules import bind_current_draft
        bind_current_draft(c,plan_id,r,actor,why)
        action(c, actor, 'rule_receipt_adopted', plan_id, payload)
        result = {'plan_id': plan_id, 'receipt_id': receipt_id, 'message': '执行回执已关联当前未归档方案；后续规则变更可定位复核'}
        remember(c, key, actor, payload, result); return result


def evidence_facts(receipt):
    report = receipt.get('report', receipt); rid = receipt.get('receipt_id')
    if not rid: raise ValueError('只有实际保存的执行回执能作为固定方案依据')
    state = report['execution']['state']
    facts = [{'id': 'rule-receipt:'+rid, 'kind': 'rule_check', 'name': report['rule_name']+' · 执行回执', 'value': None, 'unit': '', 'start': report['scope'].get('selected_start'),
              'text': report['program_name']+'；'+('已完成研究计算' if state == 'succeeded' else '对应分项被缺项或适用性检查阻断')+'；正式金额未计算，未执行申报或报价。', 'receipt_id': rid, 'rule_id': report['rule_id']}]
    for i, o in enumerate(report['execution']['outputs']):
        facts.append({'id': 'rule-output:'+rid+':'+str(i), 'kind': 'research_calculation', 'name': o['name'], 'value': o['value'], 'unit': o['unit'], 'start': report['scope'].get('selected_start'), 'text': report['execution']['formula'], 'receipt_id': rid})
    return facts


def list_impacts(path, source_id, *, page=0, access=None):
    _access(access); page = max(0, int(page))
    with opened(path) as c:
        source(c, source_id)
        total = c.execute('SELECT count(*) FROM energy_rule_impact i JOIN energy_plan p ON p.id=i.plan_id WHERE p.source_id=?', (source_id,)).fetchone()[0]
        page=min(page,max(0,(total-1)//5))
        rows = c.execute('SELECT i.*,p.day,p.version,e.rule_id FROM energy_rule_impact i JOIN energy_plan p ON p.id=i.plan_id JOIN energy_rule_event e ON e.id=i.event_id WHERE p.source_id=? ORDER BY i.rowid DESC LIMIT 5 OFFSET ?', (source_id, page*5)).fetchall()
        items = []
        for row in rows:
            item = dict(row); latest = c.execute('SELECT decision,reason,created_at FROM energy_rule_impact_action WHERE impact_id=? ORDER BY rowid DESC LIMIT 1', (row['id'],)).fetchone()
            item['state'] = latest['decision'] if latest else 'open'; item['last_action'] = dict(latest) if latest else None; items.append(item)
        return {'items': items, 'page': page, 'page_size': 5, 'total': total}


def resolve_impact(path, impact_id, body, actor, key, access=None):
    actor = require_actor(actor); _access(access, actor, True)
    _fields(body, {'source_id', 'decision', 'reason'}, ('source_id', 'decision', 'reason'))
    if body['decision'] not in ('acknowledged', 'reviewed', 'dismissed'): raise ValueError('请选择明确的复核处理意见')
    why = _text(body['reason'], '复核理由', minimum=3); payload = {'impact_id': impact_id, **body}
    with opened(path, write=True) as c:
        prior = command_result(c, key, actor, payload)
        if prior: return prior
        item = c.execute('SELECT i.id FROM energy_rule_impact i JOIN energy_plan p ON p.id=i.plan_id WHERE i.id=? AND p.source_id=?', (impact_id, body['source_id'])).fetchone()
        if not item: raise ValueError('复核事项不属于当前来源')
        oid = ident('rule_impact_action'); c.execute('INSERT INTO energy_rule_impact_action VALUES(?,?,?,?,?,?)', (oid, now(), actor, impact_id, body['decision'], why))
        action(c, actor, 'rule_impact_reviewed', impact_id, {'decision': body['decision'], 'reason': why, 'archive_unchanged': True})
        result = {'impact_id': impact_id, 'state': body['decision'], 'message': '复核意见已追加保存；原方案及原经验没有改写'}
        remember(c, key, actor, payload, result); return result


def catalog(path, source_id, *, page=0, query='', access=None):
    access = _access(access); page = max(0, int(page))
    with opened(path) as c:
        source(c, source_id)
        documents = []
        for project, table in ((False, 'energy_document'),):
            for row in c.execute('SELECT * FROM '+table+' WHERE source_id=?', (source_id,)):
                try:
                    bound=_bound_document(c,source_id,None if project else row['id'],row['id'] if project else None,access,require_active=False)
                    document_state='可核对' if bound['state']=='published' else '原文已撤回，不能新增使用' if bound['state']=='withdrawn' else '原文尚未发布，不能新增使用'
                except PermissionError:
                    continue
                except ValueError:
                    bound=None;document_state='原文暂不可用，其他检查仍可继续'
                default = 'project_requirement' if project else {'official_rule': 'official_market_rule', 'model_contract': 'model_description', 'research_reference': 'research_reference'}[row['purpose']]
                classified = c.execute('SELECT * FROM energy_knowledge_role WHERE source_id=? AND '+('project_document_id' if project else 'document_id')+'=? ORDER BY version DESC LIMIT 1', (source_id, row['id'])).fetchone()
                role = 'project_requirement' if project else classified['role'] if classified else default
                documents.append({'id': row['id'], 'project_document': project, 'title': bound['title'] if bound else row['title'] if project else ROLES[role], 'role': role, 'role_name': ROLES[role], 'version': classified['version'] if classified else 1, 'classification_id': classified['id'] if classified else None, 'knowledge_version_id': row['knowledge_version_id'],'state':document_state,'usable':bool(bound and bound['state']=='published'),'scope':json.loads(classified['scope_json']) if classified else {},'classified_at':classified['created_at'] if classified else None})
        query=_text(query,'搜索内容',minimum=0,maximum=120)
        match='%'+query.replace('\\','\\\\').replace('%','\\%').replace('_','\\_')+'%'
        where="source_id=? AND name LIKE ? ESCAPE '\\'"
        permitted_documents={d['id'] for d in documents}
        matched=c.execute('SELECT * FROM energy_rule_version WHERE '+where+' ORDER BY rowid DESC',(source_id,match)).fetchall()
        matched=[r for r in matched if not (r['document_id'] or r['project_document_id']) or (r['document_id'] or r['project_document_id']) in permitted_documents]
        total = len(matched)
        page=min(page,max(0,(total-1)//5))
        rows = matched[page*5:page*5+5]
        rules = []
        for row in rows:
            item = _rule(c, row['id']); event = c.execute('SELECT kind FROM energy_rule_event WHERE rule_id=? ORDER BY rowid DESC LIMIT 1', (row['id'],)).fetchone(); item['state'] = event['kind'] if event else 'registered'; rules.append(item)
        return {'documents': documents, 'rules': rules, 'page': page, 'page_size': 5, 'total': total,
                'programs': [{'key': k, 'version': VERSION, **v} for k, v in PROGRAMS.items()],
                'official_money': {'available': False, 'reason': '尚未登记完整权益、费用及正式核算程序；研究检查与参考计算仍可用'}}


def list_receipts(path, source_id, *, plan_id=None, page=0, access=None):
    _access(access); page = max(0, int(page))
    with opened(path) as c:
        source(c, source_id); where, args = 'source_id=?', [source_id]
        if plan_id: where += ' AND (plan_id=? OR id IN (SELECT receipt_id FROM energy_rule_plan_use WHERE plan_id=?))'; args += [plan_id, plan_id]
        total = c.execute('SELECT count(*) FROM energy_rule_receipt WHERE '+where, args).fetchone()[0]
        page=min(page,max(0,(total-1)//5))
        rows = c.execute('SELECT id,created_at,rule_id,program,result_json FROM energy_rule_receipt WHERE '+where+' ORDER BY rowid DESC LIMIT 5 OFFSET ?', args+[page*5]).fetchall()
        return {'items': [{'receipt_id': r['id'], 'created_at': r['created_at'], 'rule_id': r['rule_id'], 'program_name': json.loads(r['result_json'])['program_name'], 'state': json.loads(r['result_json'])['execution']['state'], 'scope': json.loads(r['result_json'])['scope']} for r in rows], 'page': page, 'page_size': 5, 'total': total}


def relationships(path, receipt_id, access=None):
    saved = get_receipt(path, receipt_id, access); report = saved['report']
    nodes, edges, seen = [], [], set()
    def node(key, kind, name, **extra):
        if key in seen:return key
        seen.add(key)
        nodes.append({'id': key, 'kind': kind, 'name': name, **extra}); return key
    receipt = node('receipt:'+receipt_id, 'execution', report['program_name'], state=report['execution']['state'])
    program = node('program:'+report['program'], 'program', report['program_name']+' · 第'+report['program_version']+'版', text=report['execution']['formula'])
    edges.append({'from': program, 'to': receipt, 'relation': '实际执行'})
    if report['rule_id']:
        rule = node('rule:'+report['rule_id'], 'rule', report['rule_name']+' · 第'+str(report['rule_version'])+'版')
        edges.append({'from': rule, 'to': receipt, 'relation': '逐项检查适用性'})
        if report.get('basis'):
            basis = report['basis']; oid = node('document:'+basis['knowledge_version_id'], 'document', basis['title'], text=basis.get('quote'))
            edges.append({'from': oid, 'to': rule, 'relation': '登记原文依据'})
    for i, check in enumerate(report['applicability']['checks']):
        nid = node('condition:'+str(i), 'condition', check['name'], state=check['state'], text=check['reason'])
        edges.append({'from': nid, 'to': receipt, 'relation': '适用条件检查'})
    for key, value in report['inputs'].items():
        nid = node('input:'+key, 'input', {'power_mw':'功率','duration_h':'持续时间','energy_mwh':'电量','price_usd_mwh':'研究价格'}.get(key,'规则声明输入'), **value)
        edges.append({'from': nid, 'to': receipt, 'relation': '本次实际输入'})
    for i, output in enumerate(report['execution']['outputs']):
        nid = node('output:'+str(i), 'output', **output)
        edges.append({'from': receipt, 'to': nid, 'relation': '确定性输出'})
    with opened(path) as c:
        for pid in saved['used_by_plans']:
            row = c.execute('SELECT day,version FROM energy_plan WHERE id=?', (pid,)).fetchone()
            nid = node('plan:'+pid, 'plan', row['day']+'研究方案 · 第'+str(row['version'])+'版')
            edges.append({'from': receipt, 'to': nid, 'relation': '明确采用的依据'})
        changes=c.execute('SELECT * FROM energy_rule_event WHERE rule_id=? ORDER BY rowid', (report['rule_id'],)).fetchall() if report['rule_id'] else []
        impact_count=0
        for event in changes:
            changed=node('change:'+event['id'],'rule_change','规则已撤回' if event['kind']=='withdrawn' else '规则有后续版本',at=event['created_at'],text=event['reason'])
            edges.append({'from':'rule:'+report['rule_id'],'to':changed,'relation':'后续登记变更'})
            rows=c.execute('SELECT i.*,p.day,p.version FROM energy_rule_impact i JOIN energy_plan p ON p.id=i.plan_id WHERE i.event_id=? ORDER BY i.rowid LIMIT 200',(event['id'],)).fetchall()
            impact_count+=c.execute('SELECT count(*) FROM energy_rule_impact WHERE event_id=?',(event['id'],)).fetchone()[0]
            for item in rows:
                affected=node('impact:'+item['id'],'review_task','相关依据需复核',text=item['reason'])
                target=node('plan:'+item['plan_id'],'plan',item['day']+'研究方案 · 第'+str(item['version'])+'版')
                edges.extend([{'from':changed,'to':affected,'relation':'登记影响'},{'from':affected,'to':target,'relation':'相关版本需复核'}])
                if item['experience_id']:
                    case=node('experience:'+item['experience_id'],'experience','原研究经验 · 适用性需复核')
                    edges.append({'from':affected,'to':case,'relation':'关联原复盘经验'})
    return {'nodes': nodes, 'edges': edges, 'scope': report['scope'], 'inferred_relations': False,
            'audit_as_of':now(),'temporal_use':'current_audit_not_original_scope_inputs','impact_total':impact_count,
            'impact_graph_truncated':sum(n['kind']=='review_task' for n in nodes)<impact_count}


def search_knowledge(path, body, access=None):
    """Filter versions by role and scope before either retrieval channel ranks."""
    access = _access(access)
    _fields(body, SCOPE | {'question', 'roles', 'stage'}, ('source_id','day','cutoff','mode','context_key','question','roles'))
    question = _text(body['question'], '检索问题', maximum=1200)
    roles = body['roles']
    if not isinstance(roles, list) or not roles or any(not isinstance(r,str) or r not in ROLES for r in roles):raise ValueError('请选择需要检索的资料角色')
    with opened(path) as c:
        scope, _, _ = _scope(c, body)
    candidates = catalog(path, scope['source_id'], access=access)['documents']
    chosen=[]
    for d in candidates:
        if d['role'] not in roles or not d['usable']:continue
        declared=d['scope']
        if declared.get('market','CAISO')!='CAISO':continue
        if declared.get('stages') and body.get('stage') not in declared['stages']:continue
        if declared.get('valid_from') and scope['day']<declared['valid_from'] or declared.get('valid_until') and scope['day']>declared['valid_until']:continue
        if scope['mode']=='strict' and d['classified_at'] and d['classified_at']>scope['cutoff']:continue
        chosen.append(d)
    from .energy_knowledge import knowledge_path
    from .storage import Store
    from .knowledge_core import embedding_config, embed
    versions = {}
    with Store(knowledge_path(), readonly=True) as store:
        for doc in chosen:
            try:
                v = get_version(store, doc['knowledge_version_id'], access, require_published=False,
                                market='CAISO', business_date=scope['day'] if doc['role']=='official_market_rule' else None,
                                knowledge_at=scope['cutoff'] if scope['mode']=='strict' else None)
            except (ValueError, PermissionError):continue
            if v['state'] == 'published':versions[v['id']]=doc
        if not versions:return {'facts': [], 'documents': [], 'channels': [], 'gaps': ['当前角色、来源、权限和时点内没有可用原文'], 'role_filter_applied_before_ranking': True}
        marks=','.join('?' for _ in versions)
        rows=store.db.execute('SELECT c.*,q.version_id FROM knowledge_chunk c JOIN knowledge_clause q USING(clause_id) WHERE q.version_id IN ('+marks+') ORDER BY q.version_id,q.ordinal,c.ordinal LIMIT 2000',list(versions)).fetchall()
        byid={r['chunk_id']:r for r in rows};chunks=list(byid)
        if not chunks:return {'facts': [], 'documents': list(versions.values()), 'channels': [], 'gaps': ['所选资料没有可检索正文'], 'role_filter_applied_before_ranking': True}
        terms=[]
        for term in re.findall(r'[A-Za-z0-9_]{3,}|[\u4e00-\u9fff]+',question):terms.extend([term] if len(term)<=5 or term.isascii() else [term[i:i+3] for i in range(0,len(term)-2,2)])
        terms=list(dict.fromkeys(terms))[:32];keyword=[]
        if terms:
            query=' OR '.join('"'+t.replace('"','""')+'"' for t in terms)
            keyword=[r[0] for r in store.db.execute('SELECT chunk_id FROM knowledge_fts WHERE knowledge_fts MATCH ? AND chunk_id IN ('+','.join('?' for _ in chunks)+') ORDER BY bm25(knowledge_fts) LIMIT 60',[query,*chunks])]
        if not keyword:
            # Short Chinese words may be inside a longer FTS token. Count them
            # only in the already authorized, role-filtered candidate texts.
            counts={r['chunk_id']:sum(r['text'].lower().count(t.lower()) for t in terms) for r in rows}
            keyword=[cid for cid,n in sorted(counts.items(),key=lambda x:x[1],reverse=True) if n][:60]
        ranks={'full_text':keyword};semantic=embedding_config();gaps=[]
        if semantic['configured']:
            try:
                import numpy as np
                vectors=store.db.execute('SELECT * FROM knowledge_embedding WHERE space_id=? AND chunk_id IN ('+','.join('?' for _ in chunks)+')',[semantic['space_id'],*chunks]).fetchall()
                if vectors:
                    q=embed([question],visibility='internal')[0]
                    valid=[(r['chunk_id'],np.frombuffer(r['vector'],dtype='<f4')) for r in vectors if r['text_hash']==byid[r['chunk_id']]['text_hash'] and r['dimensions']==len(q)]
                    if any(not np.isfinite(v).all() or np.linalg.norm(v)<=0 for _,v in valid):raise ValueError('Invalid stored vector')
                    ranks['semantic_vector']=[k for k,value in sorted(((k,float(np.dot(v,q))) for k,v in valid),key=lambda x:x[1],reverse=True)[:60] if value>0]
            except Exception:gaps.append('语义检索本次不可用，仅保留实际全文检索命中')
        scores={}
        for ordered in ranks.values():
            for rank,cid in enumerate(ordered):scores[cid]=scores.get(cid,0)+1/(61+rank)
        facts=[];seen=set()
        for cid in sorted(scores,key=scores.get,reverse=True):
            row=byid[cid]
            if row['clause_id'] in seen:continue
            seen.add(row['clause_id']);clause=get_clause(store,row['clause_id'],access,require_published=False);doc=versions[row['version_id']]
            facts.append({'id':'document-'+row['clause_id'],'kind':'project_document' if doc['project_document'] else 'policy_reference','name':doc['title'],'text':row['text'][:900],'value':None,'unit':'','start':None,'document_id':doc['id'] if doc['project_document'] else None,'rules_document_id':doc['id'],'clause_id':row['clause_id'],'role':doc['role'],'role_name':doc['role_name'],'source_location':clause['heading'],'official_market_rule':doc['role']=='official_market_rule','use':'原文引用不等于规则已经适用或执行'})
            if len(facts)>=4:break
        return {'facts':facts,'documents':list(versions.values()),'channels':[k for k,v in ranks.items() if v],'gaps':gaps+([] if facts else ['所选资料内未找到当前问题的实际命中']),'role_filter_applied_before_ranking':True,'considered_chunks':len(rows),'candidate_scope_truncated':len(rows)==2000}
