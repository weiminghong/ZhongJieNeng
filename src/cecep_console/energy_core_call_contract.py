"""Keep the historical-only research variant out of original core-task service.

An unchanged checkpoint does not establish unchanged targets or covariates.
Existing research runs remain immutable and readable by their saved identity.
"""
import json

from .energy_contracts import digest

HISTORY_VARIANT = 'original_timesfm3_causal_history_v1'
PROTOCOL = 'core_call_contract_guard_v1'
ORIGINAL_TASKS = {
    'pv_day': ('日前出力', 10, '实际出力', '历史出力、辐射及日历特征'),
    'pv_update': ('日内出力修正', 10, '原K10基线的出力残差', '源出力预报、原K10基线、历史出力及辐射特征'),
    'price_day': ('日前电价', 18, '日前电价', '风电、光伏、系统负荷、净负荷研究参考、辐射及历史价格特征'),
    'price_update': ('日内价差', 18, '实时价减日前价', '日前出清、历史实时价格分项及新能源源预报特征'),
}


def route_issue(model):
    """Recognize the withdrawn substitution, not estimator file availability."""
    manifest = model.get('manifest') or {}
    if manifest.get('joint_protocol'):
        from .energy_joint_contract import contract_issue
        reason=contract_issue(model)
        if not reason:return None
        return {'module':model.get('module'),'name':'量价协同预测','code':'joint_contract_mismatch','reason':reason,'actual_route':manifest['joint_protocol']}
    if manifest.get('original_multivariate_protocol'):
        from .energy_intraday_forecaster import contract_issue
        reason=contract_issue(model)
        if not reason:return None
        module=model['module'];name,count,target,inputs=ORIGINAL_TASKS[module]
        return {'module':module,'name':name,'code':'original_core_contract_mismatch','expected_target':target,'expected_selected_features':count,'expected_inputs':inputs,'actual_route':manifest['original_multivariate_protocol'],'reason':reason}
    if manifest.get('original_sequence_protocol') != HISTORY_VARIANT:
        return None
    module = model.get('module')
    name, count, target, inputs = ORIGINAL_TASKS[module]
    return {
        'module': module, 'name': name, 'code': 'original_core_contract_mismatch',
        'expected_target': target, 'expected_selected_features': count,
        'expected_inputs': inputs,
        'actual_route': HISTORY_VARIANT,
        'reason': name+'当前绑定的是仅历史序列研究变体，未按原共享模型的'+str(count)+'项特征及目标调用；已停止作为四核心预测执行，原研究结果保留。',
    }


def require_core_route(model):
    issue = route_issue(model)
    if issue:
        raise ValueError(issue['reason'])


def qualify_context(c, session, ctx):
    """Project business qualification without rewriting any stored run or plan."""
    issues = []
    for module, model_id in session['model_ids'].items():
        row = c.execute('SELECT * FROM energy_model WHERE id=?', (model_id,)).fetchone()
        if not row:
            continue
        model = dict(row)
        model['manifest'] = json.loads(model['manifest'])
        issue = route_issue(model)
        if issue:
            issues.append(issue)
    if not issues:
        return ctx
    already = ctx.get('execution_contract', {}).get('protocol') == PROTOCOL
    invalid = {item['module']: item for item in issues}
    for point in ctx['points']:
        for module in invalid:
            point.get('predictions', {})[module] = None
            point.get('reference_predictions', {}).pop(module, None)
    ctx.pop('display_reference', None)
    for coverage in ctx['coverage']:
        issue = invalid.get(coverage['key'])
        if issue:
            coverage.update(excluded_research_points=coverage.get('excluded_research_points',coverage['count']), count=0,
                            callable=False, status='原模型调用合同待修复', reason=issue['reason'])
    ctx['execution_contract'] = {'protocol': PROTOCOL, 'qualified': False, 'issues': issues,
                                 'stored_research_preserved': True}
    if not already:
        ctx['context_key'] = digest([ctx['context_key'], PROTOCOL, sorted(invalid)])
    ctx['simulation'].update(original_contract_qualified=False, prediction_complete=False,
                             state='blocked', current_state='blocked',
                             problem='本轮历史单变量研究结果已隔离，四核心原模型调用合同正在修复。')
    return ctx
