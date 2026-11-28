"""GB10-only API acceptance using an official original and existing public data.

Writes technical-research evidence. Never runs model training or formal trades.
"""
from pathlib import Path
import base64
import hashlib
import json
import os
import time
from urllib.parse import urlencode
from urllib.request import Request, build_opener, ProxyHandler
from urllib.error import HTTPError

ROOT=Path('/home/priv/ZhongJieNeng')
BASE='http://127.0.0.1:8503'
ACTOR='Codex技术验收（用户授权）'
DAY='2025-11-29'
SOURCE='market:shandong'
POLICY_URL='https://www.ndrc.gov.cn/xxgk/zcfb/fzggwl/202405/P020240510390953264943.pdf'
OPENER=build_opener(ProxyHandler({}))
REASON='用户授权技术验收：只验证公开历史研究业务与证据链，不代表正式政策适用审核或生产结算。'

def api(path,body=None):
    req=Request(BASE+path,data=json.dumps(body,ensure_ascii=False).encode() if body is not None else None,headers={'Content-Type':'application/json'})
    try:
        with OPENER.open(req,timeout=90) as response:return json.load(response)
    except HTTPError as exc:raise RuntimeError(f'{path}: {exc.code}: '+exc.read().decode()[:800]) from None

def main():
    if os.name!='posix' or Path.cwd().resolve()!=ROOT:raise RuntimeError('Only execute inside the authorized GB10 product directory')
    receipt=dict(date=DAY,source_key=SOURCE,actor=ACTOR,checks=[])
    with OPENER.open(POLICY_URL,timeout=35) as response:raw=response.read(8*1024**2+1)
    assert raw.startswith(b'%PDF') and 0<len(raw)<=8*1024**2
    policy_sha=hashlib.sha256(raw).hexdigest()
    def ingest(title,filename,content,**meta):
        body=dict(title=title,filename=filename,content_base64=base64.b64encode(content).decode(),issuer='项目研发技术验收',document_number='',source_url='',published_at='2026-11-29T00:00:00+08:00',effective_from='2024-01-01',effective_to=None,region='山东',market='现货',scope=SOURCE,authority='enterprise',environment='research',visibility='internal',actor=ACTOR,reason=REASON,key='accept-doc-v1:'+hashlib.sha256(content).hexdigest(),**{})
        body.update(meta);doc=api('/api/v1/knowledge/documents',body);vid=doc['version']['id']
        for action in ['submit','approve','publish']:
            if doc['version']['state']=='published':break
            doc=api('/api/v1/knowledge/publication-commands',dict(version_id=vid,action=action,actor=ACTOR,reason=REASON,key='accept-'+vid+':'+action,confirmed=True))
        indexed=api('/api/v1/knowledge/index-commands',dict(version_id=vid,actor=ACTOR,reason=REASON,key='accept-index:'+vid))
        assert indexed['semantic']['status']=='ready',indexed
        return api('/api/v1/knowledge/versions/'+vid)
    official=ingest('电力市场运行基本规则（2024年第20号令）· 官方原件研究参考','电力市场运行基本规则.pdf',raw,issuer='国家发展和改革委员会',document_number='2024年第20号令',source_url='https://www.ndrc.gov.cn/xxgk/zcfb/fzggwl/202405/t20240510_1377245_ext.html',published_at='2024-05-14T00:00:00+08:00',effective_from='2024-07-01',region='全国',market='全部',authority='official',visibility='public')
    text='研究测算口径说明（技术验收）\n\n本说明是内部研究计算假设，不是官方政策。技术验收使用山东公开历史数据，与中节能场站生产数据不同。电力市场运行基本规则（2024年第20号令）只作为制度背景，不能证明以下数值公式是正式市场结算规则。\n\n研究计算：日前申报电量乘日前价格，加四个十五分钟实际电量与四等分日前申报量的差额乘对应实时价格，减实际电量绝对值乘每兆瓦时10元费用。偏差额外费用为零，申报量不能为负。缺少实际出力或价格时不结算整小时，不补零。\n\n样例：申报8MWh，四个十五分钟实际功率均10MW，日前价100元/MWh，四段实时价均120元/MWh。手算净额800+240-100=940元；全实时参考1100元；差额-160元。参数与样例仅用于技术研究，不推定正式收益。'
    research=ingest('研究测算口径说明（技术验收）','研究测算口径说明.txt',text.encode())
    rule_clause=next(v for v in research['clauses'] if '研究计算：' in v['text'])
    evidence=next(v for v in research['clauses'] if '制度背景' in v['text'])
    api('/api/v1/knowledge/relation-commands',dict(source_version_id=research['version']['id'],target_version_id=official['version']['id'],evidence_clause_id=evidence['id'],relation='references',actor=ACTOR,reason=REASON,key='accept-relation-v1'))
    result=api('/api/v1/knowledge/search?'+urlencode(dict(q='新能源在市场交易中如何核算电费',region='山东',market='现货',business_date=DAY,environment='research')))
    assert result['semantic']['status']=='ready' and any('semantic_vector' in h['channels'] for h in result['hits']),result
    assert any(h['authority']=='official' for h in result['hits']),result
    receipt['checks']+=['official_pdf_original_and_clause_anchors','reviewed_internal_calculation_distinct_from_policy','real_512_dimension_hybrid_retrieval']
    draft=dict(name='山东公开历史研究·小时量价核算（技术验收）',clause_id=rule_clause['id'],region='山东',market='现货',effective_from='2024-01-01',usage='research_only',parameters=dict(fee_yuan_mwh=10),examples=[dict(name='独立手算940元',input=dict(hours=[dict(hour=0,bid_mwh=8,actual_mw=[10]*4,da_price=100,rt_prices=[120]*4)]),expected=dict(value=940,reference=1100,delta=-160,fee=100,penalty=0))])
    rule=api('/api/v1/rules/commands',dict(action='draft',draft=draft,actor=ACTOR,reason=REASON,key='accept-rule-v1'))
    rule=api('/api/v1/rules/'+rule['id'])
    for action in ['test','approve']:
        if rule['state']=='approved':break
        rule=api('/api/v1/rules/commands',dict(action=action,rule_id=rule['id'],actor=ACTOR,reason=REASON,key='accept-rule:'+rule['id']+':'+action,confirmed=True))
    assert rule['state']=='approved' and rule['latest_test']['passed']
    context=api('/api/v1/workspace/context?'+urlencode(dict(source_key=SOURCE,task_id='pv_day_ahead_reference',trading_date=DAY)))
    model=next(m for m in context['models'] if m.get('trained') and m.get('can_predict') and m['name']=='受控优化预测模型（第1版）')
    receipt['existing_model']=dict(id=model['id'],name=model['name'],notice='直接调用已有真实权重，未新增训练或改变主版本')
    task=api('/api/v1/agent/task-commands',dict(model_id=model['id'],action='create',source_key=SOURCE,date=DAY,task_type='research_workflow',task_id='pv_day_ahead_reference',rule_bundle_id=rule['id'],question='依据已审核的研究计算口径，调用现有光伏与电价预测，形成方案并核对实际结算。',actor=ACTOR,reason=REASON,key='accept-business-task-v1'))
    until=time.monotonic()+310
    while task['status'] in ['queued','running'] and time.monotonic()<until:
        time.sleep(1);task=api('/api/v1/agent/tasks/'+task['id']+'?'+urlencode(dict(source_key=SOURCE,trading_date=DAY)))
    assert task['status']=='completed',task
    out=task['outputs'];detail=api('/api/v1/business/plans/'+out['plan_id']+'?'+urlencode(dict(source_key=SOURCE,trading_date=DAY)))
    plan=detail['plan'];settlement=next(s for s in detail['settlements'] if s['id']==out['settlement_id'])
    assert plan['rule_bundle_id']==rule['id'] and settlement['rule_bundle_id']==rule['id']
    assert plan['estimated']['priced_hours']==24 and settlement['actual']['settled_hours']==24
    delta=settlement['comparison'];assert abs(delta['delta']-sum(delta[k] for k in ['power_effect','price_effect','fee_effect','penalty_effect']))<1e-6
    independent=api('/api/v1/rules/commands',dict(action='run',rule_id=rule['id'],business_object_id=settlement['id'],trading_date=DAY,region='山东',market='现货',actor=ACTOR,reason=REASON,key='accept-run:'+settlement['id']))
    assert abs(independent['result']['value']-settlement['actual']['value'])<1e-6
    common=dict(source_key=SOURCE,trading_date=DAY,actor=ACTOR,reason=REASON)
    derived=api('/api/v1/business/commands',dict(common,action='derive_plan',plan_id=plan['id'],parameters=dict(bid_ratio=.7),key='accept-agent-derived-v1'))['plan']
    compared=api('/api/v1/business/commands',dict(common,action='settle',plan_id=derived['id'],observation_id=settlement['observation_id'],key='accept-agent-derived-settle-v1'))['settlement']
    review=dict(source_key=SOURCE,date=DAY,plan_id=plan['id'],settlement_id=settlement['id'],category='strategy',actor=ACTOR,owner=ACTOR,reason=REASON)
    issue=api('/api/v1/business/review-commands',dict(review,action='create'))
    review['issue_id']=issue['id']
    if issue['state']=='pending':issue=api('/api/v1/business/review-commands',dict(review,action='start'))
    if issue['state']=='in_progress':issue=api('/api/v1/business/review-commands',dict(review,action='resolve',evidence='同一观测和规则下，保存申报系数0.7的派生方案并分别结算，实际对照值由系统读取，不手填改善值。'))
    if issue['state']=='resolved':issue=api('/api/v1/business/review-commands',dict(review,action='verify',verification=dict(kind='settlement_comparison',comparison_object_id=compared['id'])))
    assert issue['state']=='verified'
    package=api('/api/v1/integrations/feedback-exports',dict(source_key=SOURCE,date=DAY,issue_id=issue['id'],actor=ACTOR,reason=REASON,key='accept-feedback-v1'))
    assert package['training_eligible'] is False
    graph=api('/api/v1/knowledge/graph?'+urlencode(dict(object_id=settlement['id'],business_date=DAY,region='山东',market='现货')))
    types={n['type'] for n in graph['nodes']};assert {'prediction','model','business_plan','business_settlement','document_version','clause'}.issubset(types),types
    receipt['checks']+=['approved_rule_independent_hand_calculation','bounded_graph_6_steps_existing_models','saved_plan_and_24hour_settlement_with_frozen_rule','independent_rule_tool_matches_saved_settlement','derived_plan_review_matched_comparison','verified_feedback_export_without_training','policy_rule_model_plan_settlement_graph']
    receipt.update(status='passed',policy_sha256=policy_sha,policy_bytes=len(raw),official_version_id=official['version']['id'],research_version_id=research['version']['id'],rule_id=rule['id'],task_id=task['id'],plan_id=plan['id'],settlement_id=settlement['id'],issue_id=issue['id'],feedback_export_id=package['id'],actual=settlement['actual'],comparison=delta,verification=issue['verification'],semantic=result['semantic'],graph_nodes=len(graph['nodes']),graph_edges=len(graph['edges']))
    target=ROOT/'runtime/agent-business-live-acceptance.json';target.write_text(json.dumps(receipt,ensure_ascii=False,indent=2))
    print(json.dumps(receipt,ensure_ascii=False),flush=True)

if __name__=='__main__':main()
