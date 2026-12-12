"""Human-controlled experience eligibility and traceable improvement work.

Events never replace the original review, experience, plan or forecast. Closing a
work item is an administrative action, not a claim of model or revenue gains.
"""
from datetime import date, datetime
import json

from .energy_contracts import MODULES, instant, require_actor
from .energy_store import action, command_result, encoded, ident, now, opened, remember, source

CASE_NAMES={"active":"可供核对","withdrawn":"已撤回","needs_review":"待复核"}
ITEM_NAMES={"proposed":"待采纳","active":"处理中","closed":"人工已关闭","cancelled":"已取消"}
CATEGORIES={"data":"数据问题","feature":"输入与特征","rule":"规则依据","model_interface":"模型接口","workflow":"业务流程"}


def text(value, label="说明", maximum=4000):
    if not isinstance(value,str) or not 3<=len(value.strip())<=maximum:
        raise ValueError(label+"须填写至少三个字，并保持在允许长度内")
    return value.strip()


def _case(c, case_id):
    row=c.execute("SELECT * FROM energy_experience WHERE id=?",(case_id,)).fetchone()
    if not row:raise ValueError("此经验不存在")
    return {**dict(row),"scope":json.loads(row["scope_json"])}


def case_state(c, case_id, cutoff=None):
    rows=[dict(r) for r in c.execute("SELECT * FROM energy_case_event WHERE case_id=? ORDER BY rowid",(case_id,))]
    if cutoff:
        bound=datetime.fromisoformat(instant(cutoff))
        rows=[r for r in rows if datetime.fromisoformat(r["created_at"])<=bound]
    state,conditions="active",{}
    for row in rows:
        state={"withdraw":"withdrawn","require_review":"needs_review","reinstate":"active","verify":"active"}[row["action"]]
        conditions=json.loads(row["conditions_json"])
    return {"state":state,"name":CASE_NAMES[state],"conditions":conditions,
            "last_event_id":rows[-1]["id"] if rows else None,
            "changed_at":rows[-1]["created_at"] if rows else None}


def eligibility(c, case_id, ctx):
    current=case_state(c,case_id)
    historical=case_state(c,case_id,ctx["cutoff"])
    if ctx['mode']=='strict':
        # Later administrative knowledge cannot select better historical cases.
        current=historical
    if current["state"]!="active":
        return {"usable":False,"reason":"当前经验"+current["name"]+"，新方案不自动引用；旧引用保持原样",
                "current_state":current["state"],"asof_state":historical["state"],
                "post_cutoff_admin_exclusion":bool(current["changed_at"] and datetime.fromisoformat(current["changed_at"])>datetime.fromisoformat(instant(ctx["cutoff"])))}
    if ctx["mode"]=="strict" and historical["state"]!="active":
        return {"usable":False,"reason":"信息截止时经验"+historical["name"],"current_state":"active","asof_state":historical["state"]}
    conditions=historical["conditions"] if ctx["mode"]=="strict" else current["conditions"]
    if conditions.get("valid_from") and ctx["day"]<conditions["valid_from"] or conditions.get("valid_until") and ctx["day"]>conditions["valid_until"]:
        return {"usable":False,"reason":"业务日期不在人工核对的经验适用期间","current_state":"active","asof_state":historical["state"]}
    covered={x["key"] for x in ctx.get("coverage",[]) if x["count"]>0}
    if any(m not in covered for m in conditions.get("required_modules",[])):
        return {"usable":False,"reason":"经验要求的预测任务结果尚不完整","current_state":"active","asof_state":historical["state"]}
    return {"usable":True,"reason":"经验当前可供核对，结论类别和适用条件仍保留","current_state":"active","asof_state":historical["state"]}


def case_detail(c, case_id):
    case=_case(c,case_id)
    events=[]
    for r in c.execute("SELECT * FROM energy_case_event WHERE case_id=? ORDER BY rowid DESC",(case_id,)):
        events.append({"id":r["id"],"at":r["created_at"],"action":r["action"],"reason":r["reason"],"conditions":json.loads(r["conditions_json"])})
    references=[dict(r) for r in c.execute("SELECT p.id,p.day,p.purpose,p.version,u.decision,u.reason FROM energy_experience_use u JOIN energy_plan p ON p.id=u.plan_id WHERE u.experience_id=? ORDER BY p.rowid DESC",(case_id,))]
    return {"id":case_id,"source_id":case["scope"].get("source_id"),"text":case["text"],"kind":case["kind"],"known_at":case["known_at"],"review_id":case["review_id"],"scope":case["scope"],"lifecycle":case_state(c,case_id),"events":events,"references":references}


def _conditions(value):
    if not isinstance(value,dict) or set(value)-{"valid_from","valid_until","required_modules"}:
        raise ValueError("经验条件仅接受适用期间和已登记预测任务，不接受自由执行参数")
    result={}
    for key in ("valid_from","valid_until"):
        if key in value and value[key] not in (None,""):
            try:parsed=date.fromisoformat(value[key]).isoformat()
            except (ValueError,TypeError):raise ValueError("经验适用日期无效") from None
            if parsed!=value[key]:raise ValueError("经验适用日期无效")
            result[key]=parsed
    if result.get("valid_from","")>result.get("valid_until","9999-12-31"):
        raise ValueError("经验适用结束日期不能早于开始日期")
    modules=value.get("required_modules",[])
    if not isinstance(modules,list) or len(modules)>4 or any(not isinstance(m,str) or m not in MODULES for m in modules) or len(set(modules))!=len(modules):
        raise ValueError("经验条件含无效或重复预测任务")
    result["required_modules"]=modules
    return result


def _item(c, source_id, category, title, description, actor, *, plan_id=None, review_id=None, event_id=None, links=None):
    if not isinstance(source_id,str) or not source_id:raise ValueError("改进事项必须绑定明确的原资料来源")
    source(c,source_id)
    if not isinstance(category,str) or category not in CATEGORIES:raise ValueError("请选择已登记的改进类别，不接受训练或自动优化指令")
    if any(value is not None and (not isinstance(value,str) or not value.strip()) for value in (plan_id,review_id)):raise ValueError("方案与复盘关联须为明确的保存记录")
    if review_id:
        review=c.execute("SELECT plan_id FROM energy_review WHERE id=?",(review_id,)).fetchone()
        if not review or plan_id and review["plan_id"]!=plan_id:raise ValueError("复盘与所选方案不一致")
        plan_id=review["plan_id"]
    if plan_id:
        p=c.execute("SELECT source_id FROM energy_plan WHERE id=?",(plan_id,)).fetchone()
        if not p or p["source_id"]!=source_id:raise ValueError("改进事项与原方案来源不一致")
    oid=ident("improvement")
    c.execute("INSERT INTO energy_improvement VALUES(?,?,?,?,?,?,?,?,?,?,?)",(oid,now(),actor,source_id,plan_id,review_id,event_id,category,text(title,"事项名称",120),text(description),encoded(links or [])))
    c.execute("INSERT INTO energy_improvement_event VALUES(?,?,?,?,?,?,?)",(ident("improvement_event"),oid,now(),actor,"proposed","提出待人工处理的改进事项",encoded([])))
    return oid


def case_event(path, case_id, body, actor, key):
    actor=require_actor(actor)
    if set(body)-{"source_id","action","reason","confirmed","conditions"}:raise ValueError("经验操作含未登记字段")
    if body.get("action") not in ("withdraw","reinstate","require_review","verify"):raise ValueError("请选择撤回、恢复或条件复核")
    if body.get("confirmed") is not True:raise ValueError("请明确确认本次经验状态操作")
    why=text(body.get("reason"),"操作理由",1200);payload={"kind":"case_event","case_id":case_id,"body":body}
    with opened(path,write=True) as c:
        prior=command_result(c,key,actor,payload)
        if prior:return prior
        case=_case(c,case_id)
        if body.get("source_id")!=case["scope"].get("source_id"):raise ValueError("经验与当前来源不同，请返回原对象核对")
        current=case_state(c,case_id);kind=body["action"]
        if kind=="withdraw" and current["state"]=="withdrawn":raise ValueError("此经验已经撤回")
        if kind=="reinstate" and current["state"]!="withdrawn":raise ValueError("此经验没有处于撤回状态")
        if kind=="require_review" and current["state"]=="withdrawn":raise ValueError("此经验已撤回，不能通过待复核状态绕过明确恢复")
        if kind=="verify" and current["state"]=="withdrawn":raise ValueError("已撤回经验须先明确恢复，不能仅靠修改条件重新启用")
        conditions=_conditions(body.get("conditions",current["conditions"]))
        event_id=ident("case_event")
        c.execute("INSERT INTO energy_case_event VALUES(?,?,?,?,?,?,?)",(event_id,case_id,now(),actor,kind,why,encoded(conditions)))
        impacts=[]
        if kind in ("withdraw","require_review") or kind=="verify" and (conditions!=current["conditions"] or current["state"]=="needs_review"):
            for p in c.execute("SELECT p.id,p.source_id,p.day FROM energy_experience_use u JOIN energy_plan p ON p.id=u.plan_id WHERE u.experience_id=? AND u.decision='used'",(case_id,)).fetchall():
                impacts.append(_item(c,p["source_id"],"workflow","原引用经验需复核",why,actor,plan_id=p["id"],event_id=event_id,links=[{"kind":"experience","id":case_id}]))
        action(c,actor,"experience_"+kind,case_id,{"event_id":event_id,"affected_plans":len(impacts),"original_references_unchanged":True})
        result={"case_id":case_id,"event_id":event_id,"affected_count":len(impacts),"message":"经验状态已追加保存；旧方案引用保留，受影响对象列入复核"}
        remember(c,key,actor,payload,result);return result


def create_improvement(path, body, actor, key):
    actor=require_actor(actor)
    if set(body)-{"source_id","category","title","description","plan_id","review_id","details","report_id","instance_id"}:raise ValueError("改进事项含未登记字段")
    payload={"kind":"create_improvement","body":body}
    with opened(path,write=True) as c:
        prior=command_result(c,key,actor,payload)
        if prior:return prior
        details=None
        if "details" in body:
            value=body["details"]
            if not isinstance(value,dict) or set(value)-{"problem","hypothesis","recommendation","verification","evidence_note","evidence_ids"}:raise ValueError("改进意见分项含未登记字段")
            if not isinstance(body.get("plan_id"),str) or not body["plan_id"]:raise ValueError("分项改进意见须关联明确方案")
            plan=c.execute("SELECT source_id,evidence_json FROM energy_plan WHERE id=?",(body["plan_id"],)).fetchone()
            if not plan or plan["source_id"]!=body.get("source_id"):raise ValueError("改进事项与原方案来源不一致")
            details={k:text(value.get(k),label,1200) for k,label in (("problem","发现的问题"),("recommendation","具体建议"),("verification","验证方向"))}
            for k in ("hypothesis","evidence_note"):
                item=value.get(k,"")
                if not isinstance(item,str) or len(item)>1200:raise ValueError("原因假设与依据说明须为允许长度内的文字")
                details[k]=item.strip()
            ids=value.get("evidence_ids",[])
            allowed={f["id"] for f in json.loads(plan["evidence_json"])}
            if not isinstance(ids,list) or len(ids)>8 or any(not isinstance(i,str) or i not in allowed for i in ids) or len(set(ids))!=len(ids):raise ValueError("引用依据不属于当前方案")
            details["evidence_ids"]=ids
        description=details["problem"]+"\n建议："+details["recommendation"] if details else body.get("description")
        links=[]
        if body.get('report_id'):
            from .energy_period_report import detail,report_evidence
            from .energy_report_instances import workspace
            report=detail(c,body['report_id'])
            if report['source_id']!=body.get('source_id'):raise ValueError('改进事项与复盘报告来源不同')
            if report_evidence(c,report)['status']!='verified':raise ValueError('原复盘依据无法核验，不能登记固定实例改进')
            item=next((x for x in workspace(c,report)['items'] if x['id']==body.get('instance_id')),None)
            if not item:raise ValueError('请选择本报告中的具体复盘实例')
            links=[{'kind':'period_report_instance','report_id':report['id'],'instance_id':item['id'],
                    'report_hash':report['content_hash'],'instance_hash':item['token'],'title':item['title']}]
        elif body.get('instance_id'):raise ValueError('复盘实例须关联明确的原报告')
        oid=_item(c,body.get("source_id"),body.get("category"),body.get("title"),description,actor,plan_id=body.get("plan_id"),review_id=body.get("review_id"),links=links)
        action(c,actor,"improvement_proposed",oid,{"source_id":body["source_id"],"category":body["category"],"training_started":False,**({"details":details} if details else {})})
        result={"improvement_id":oid,"message":"改进事项已保存待人工处理，没有触发训练或自动修改规则"}
        remember(c,key,actor,payload,result);return result


def improvement_detail(c, oid):
    row=c.execute("SELECT * FROM energy_improvement WHERE id=?",(oid,)).fetchone()
    if not row:raise ValueError("此改进事项不存在")
    events=[{**dict(r),"evidence":json.loads(r["evidence_json"])} for r in c.execute("SELECT * FROM energy_improvement_event WHERE improvement_id=? ORDER BY rowid DESC",(oid,))]
    for event in events:event.pop("evidence_json");event.pop("actor")
    proposed=c.execute("SELECT detail FROM energy_action WHERE kind='improvement_proposed' AND object_id=? ORDER BY id DESC LIMIT 1",(oid,)).fetchone()
    details=json.loads(proposed["detail"]).get("details") if proposed else None
    validations=[json.loads(r['detail']) for r in c.execute("SELECT detail FROM energy_action WHERE kind='improvement_matched_validation_v1' AND object_id=? ORDER BY id DESC",(oid,))]
    from .energy_candidate_acceptance import current
    acceptance=current(c,oid)
    from .energy_change_release import current as current_release
    release=current_release(c,oid)
    return {"id":oid,"source_id":row["source_id"],"plan_id":row["plan_id"],"review_id":row["review_id"],"category":row["category"],"category_name":CATEGORIES[row["category"]],"title":row["title"],"description":row["description"],"details":details,"created_at":row["created_at"],"links":json.loads(row["links_json"]),"state":events[0]["state"],"state_name":ITEM_NAMES[events[0]["state"]],"events":events,"validations":validations,"acceptance":acceptance,"release":release,"closure_is_effectiveness_claim":False}


def transition(path, oid, body, actor, key):
    actor=require_actor(actor)
    if set(body)-{"source_id","state","reason","confirmed"}:raise ValueError("改进状态请求含未登记字段")
    if body.get("state") not in ("active","closed","cancelled"):raise ValueError("请选择处理、人工关闭或取消")
    if body.get("confirmed") is not True:raise ValueError("请明确确认此状态操作")
    why=text(body.get("reason"),"处理意见",1200);payload={"kind":"improvement_event","id":oid,"body":body}
    with opened(path,write=True) as c:
        prior=command_result(c,key,actor,payload)
        if prior:return prior
        item=improvement_detail(c,oid)
        if item["source_id"]!=body.get("source_id"):raise ValueError("事项与当前来源不一致")
        if item["state"] in ("closed","cancelled") and body["state"]!="active":raise ValueError("此事项已结束；如需继续，请明确重新处理")
        c.execute("INSERT INTO energy_improvement_event VALUES(?,?,?,?,?,?,?)",(ident("improvement_event"),oid,now(),actor,body["state"],why,encoded([])))
        action(c,actor,"improvement_status_changed",oid,{"state":body["state"],"manual_status_only":True})
        result={"improvement_id":oid,"message":"人工处理状态已保存；不代表模型精度或收益已得到验证"}
        remember(c,key,actor,payload,result);return result


def list_improvements(c, source_id, page=0, plan_id=None):
    source(c,source_id)
    if type(page) is not int or page<0:raise ValueError("事项页码无效")
    where="source_id=?";params=[source_id]
    if plan_id is not None:
        if not isinstance(plan_id,str) or not plan_id:raise ValueError("请选择明确的关联方案")
        plan=c.execute("SELECT source_id FROM energy_plan WHERE id=?",(plan_id,)).fetchone()
        if not plan or plan["source_id"]!=source_id:raise ValueError("改进意见查询与所选方案来源不一致")
        where+=" AND plan_id=?";params.append(plan_id)
    total=c.execute("SELECT count(*) FROM energy_improvement WHERE "+where,params).fetchone()[0]
    page=min(page,max(0,(total-1)//5))
    rows=c.execute("SELECT id FROM energy_improvement WHERE "+where+" ORDER BY rowid DESC LIMIT 5 OFFSET ?",(*params,page*5)).fetchall()
    return {"total":total,"page":page,"page_size":5,"items":[improvement_detail(c,r["id"]) for r in rows]}


def list_cases(c, source_id, page=0):
    source(c,source_id)
    if type(page) is not int or page<0:raise ValueError("经验页码无效")
    total=c.execute("SELECT count(*) FROM energy_experience WHERE json_extract(scope_json,'$.source_id')=?",(source_id,)).fetchone()[0]
    rows=c.execute("SELECT id FROM energy_experience WHERE json_extract(scope_json,'$.source_id')=? ORDER BY rowid DESC LIMIT 5 OFFSET ?",(source_id,page*5)).fetchall()
    return {"total":total,"page":page,"page_size":5,"items":[case_detail(c,r["id"]) for r in rows]}
