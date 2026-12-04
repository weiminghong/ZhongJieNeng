"""Recompute adopted-plan warnings without rewriting model or execution records."""
from .energy_contracts import digest, instant

ACTION='adopted_plan_risk_handled_v1'
ACTION_STATES={'acknowledged':'已知悉','needs_review':'待复核','mitigation_recorded':'已记录处理措施'}


def price_anchor(row, *, purpose, mode):
    """A known DA clearing price is distinct from a DA model forecast.

    Decision contexts already enforce per-field availability. Reconstruction
    contexts can expose observations only for the explicitly observed period;
    their anchor is a retrospective reference, never proof of publication.
    """
    actual = row.get("observation_values", {}).get("dam_lmp")
    simulated=row.get('simulation_disclosure') is True
    visible=row.get('field_availability',{}).get('dam_lmp',{}).get('available') if mode=='strict' or simulated else row.get('actual_visible')
    if purpose == "intraday" and visible and actual is not None:
        return {"kind": "known_day_ahead_clearing", "value": actual,
                "qualification": "simulation_disclosure" if simulated else "decision_context" if mode == "strict" else "retrospective_observation",
                "name": "本轮已揭示日前出清价" if simulated else "已知日前出清价" if mode == "strict" else "事后可见日前出清价"}
    predicted = (row.get("predictions", {}).get("price_day") or {}).get("value")
    return {"kind": "day_ahead_model", "value": predicted,
            "qualification": "model_reference", "name": "日前模型价格参考"}


def evaluate(points, *, purpose, cutoff, intent, parent=None, analysis_current=True):
    warnings = []
    scope = [p for p in points if intent != "decision" or instant(p["start"]) > instant(cutoff)]

    def add(point, rule, name, text, state="attention"):
        warnings.append({"key": digest([point["start"], rule]), "rule": rule,
                         "start": point["start"], "end": point["end"], "name": name,
                         "text": text, "state": state, "requires_human": True})

    for p in scope:
        if p.get("pv") is None or p.get("price") is None:
            add(p,"missing_reference","量价参考不完整","此时段缺功率或价格参考，不能形成完整量价建议。","missing")
        if p.get("manual") and not analysis_current:
            add(p,"adopted_value_changed","采用值已变更，分析待复核","风险已按新数值重算；原文字不代表当前采用值，请重新研判后确认。")
        anchor=p.get("price_anchor") or {"kind":"day_ahead_model","value":p.get("baseline_price")}
        if purpose == "intraday" and anchor["kind"] != "known_day_ahead_clearing":
            add(p,"clearing_anchor_missing","日前出清基准待核验","当前仍以日前模型价格作参考，不能当作已公布出清价计算正式价差风险。","missing")
        baseline, power, price = p.get("baseline_pv"),p.get("pv"),p.get("price")
        if all(v is not None for v in (baseline,power,price,anchor.get("value"))):
            delta_pv, delta_price = power-baseline, price-anchor["value"]
            if delta_pv < 0 and delta_price > 0:
                add(p,"lower_power_higher_price","出力下调且价格上行","采用功率低于日前功率基线，采用价格高于对应价格参考；需核对偏差敞口，不代表已发生损失。")
            elif delta_pv > 0 and delta_price < 0:
                add(p,"higher_power_lower_price","出力上调且价格下行","采用功率高于日前功率基线，采用价格低于对应价格参考；需核对可售电量及策略，不代表已发生损失。")
    prior={w["key"]:w for w in (parent or {}).get("warnings",[])}
    current={w["key"] for w in warnings}
    for w in warnings:w["transition"]="continuing" if w["key"] in prior else "new"
    resolved=[{**w,"transition":"resolved","resolution":"当前版本不再满足此触发条件；原版本记录保留。"} for k,w in prior.items() if k not in current]
    return {"protocol":"adopted_plan_risk_v1","reference_digest":digest(points),
            "purpose":purpose,"cutoff":cutoff,"intent":intent,"evaluated_points":len(scope),
            "warnings":warnings,"resolved":resolved,"analysis_current":analysis_current,
            "requires_review":bool(warnings),"automatic_actions":[],
            "notice":"自动重算和风险提示不执行申报、不改变原模型、不解除人工确认。"}


def facts(report):
    return [{"id":"adopted-risk-"+w["key"],"kind":"adopted_risk","name":w["name"],
             "text":w["text"],"value":None,"unit":"","start":w["start"],
             "risk_protocol":report["protocol"],"reference_digest":report["reference_digest"]}
            for w in report["warnings"]]


def handle(path,pid,body,actor,key,access):
    """Record human disposition; acknowledgement never erases a live trigger."""
    from .knowledge_core import require_role
    from .energy_workflow import plan_detail,require_plan_context,reason
    from .energy_store import opened,command_result,remember,action
    require_role(access,'editor')
    if access.principal!=actor:raise PermissionError('风险处理身份与当前登录身份不一致')
    if 'internal' not in access.visibilities or 'research' not in access.environments or not ({'*','energy_project'} & set(access.scopes)):
        raise PermissionError('当前身份无权处理内部研究方案风险')
    allowed={'source_id','day','cutoff','mode','risk_key','risk_digest','state','reason','confirmed'}
    if not isinstance(body,dict) or set(body)-allowed:raise ValueError('风险处理含未登记字段')
    if any(not isinstance(body.get(k),str) or not body[k] for k in ('source_id','day','cutoff','mode','risk_key','risk_digest','state')):
        raise ValueError('请选择完整的方案范围与风险记录')
    if not isinstance(key,str) or not 8<=len(key)<=160:raise ValueError('风险处理操作标记无效')
    if body.get('confirmed') is not True:raise ValueError('请明确确认本次风险处理记录')
    if body.get('state') not in ACTION_STATES:raise ValueError('请选择知悉、复核或记录处理措施；不能手动抹除触发条件')
    why=reason(body.get('reason'))
    payload={'operation':ACTION,'plan_id':pid,'body':body}
    with opened(path,write=True) as c:
        prior=command_result(c,key,actor,payload)
        if prior:return prior
        p=plan_detail(c,pid);require_plan_context(p,body)
        report=p['analysis'].get('adopted_risk') or {}
        if not report or report.get('reference_digest')!=digest(p['points']) or body.get('risk_digest')!=report.get('reference_digest'):
            raise ValueError('风险与采用值版本不一致，请核对当前方案后重新处理')
        warning=next((w for w in report.get('warnings',[]) if w['key']==body.get('risk_key')),None)
        if not warning:raise ValueError('此风险不属于当前固定方案的触发记录')
        action(c,actor,ACTION,pid,{'risk_key':warning['key'],'reference_digest':report['reference_digest'],
            'state':body['state'],'reason':why,'start':warning['start'],'name':warning['name']})
        answer={'plan_id':pid,'message':'处理意见已保存；触发条件与原方案保持，后续版本重新核验'}
        remember(c,key,actor,payload,answer)
        return answer


def actions(path,pid,page=0):
    import json
    from .energy_store import opened
    if not isinstance(page,int) or isinstance(page,bool) or page<0:raise ValueError('请选择有效页码')
    with opened(path) as c:
        if not c.execute('SELECT 1 FROM energy_plan WHERE id=?',(pid,)).fetchone():raise ValueError('此方案不存在')
        count=c.execute('SELECT count(*) FROM energy_action WHERE kind=? AND object_id=?',(ACTION,pid)).fetchone()[0]
        records=[]
        for row in c.execute('SELECT at,detail FROM energy_action WHERE kind=? AND object_id=? ORDER BY id DESC LIMIT 5 OFFSET ?',(ACTION,pid,page*5)):
            detail=json.loads(row['detail'])
            records.append({'at':row['at'],'state_name':ACTION_STATES[detail['state']],
                'name':detail['name'],'start':detail['start'],'reason':detail['reason']})
    return {'page':page,'page_size':5,'total':count,'items':records}
