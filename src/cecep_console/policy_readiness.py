"""Read-only policy applicability and business dependency evidence. No inferred rules."""
from datetime import date
from . import operating_store as ledger, operating_rules as rules
from .knowledge_core import get_version, get_clause

STAGES={
    'forecast_contract_v1':('预测','预测点数、粒度和单位','模型真实输入快照与已核对预测规格'),
    'bid_constraints_v1':('申报','报价范围、段数、曲线及时限','市场参与身份、可用容量、合同权益、实际申报及平台回执'),
    'spot_energy_v1':('结算','日前/实时或月度参考价的结算路径','正式出清、独立结算计量和节点价格'),
    'contract_difference_v1':('结算','合同电能差价','真实合同成交、分解曲线和指定参考价格'),
    'green_value_v1':('结算','绿色权益电量与环境价值','绿电合同、权益余额、履约分配和买方实际用电'),
    'mechanism_monthly_v1':('结算','月度机制差价及年度限额','机制资格、价格、比例、年度限额与完整月度计量'),
    'rounding_v1':('结算与复核','电量、电价、金额精度','适用的官方精度及舍入依据'),
    'assessed_fee_v1':('结算与复核','官方费用勾稽（尚非独立复算）','官方有符号费用明细、对应期间及独立账单'),
}
MATERIALS=[
    ('profile','经营底账','核对市场主体、参与方式、节点、计量边界、容量与有效期','profile'),
    ('model_input','预测输入','与现有权重的特征合同一致；区域公开数据不冒充场站输入','forecast'),
    ('contract','合同成交与分解','真实成交确认、价格口径、时段分解及修订','rights'),
    ('right','权益与机制资格','真实资格、年度额度、已用量与互斥分配依据','rights'),
    ('submission','实际申报内容','交易平台实际采用的申报版本','submission'),
    ('receipt','平台回执','受理或封存结果、实际采用版本及例外通知','submission'),
    ('clearing','市场出清','日前/实时正式结果、节点、原生粒度和修订','actuals'),
    ('meter','结算计量','独立计量、倍率、损耗、边界及最终版本','actuals'),
    ('reference','结算参考价格','适用期间、节点与官方口径，不自动拿行情替代','actuals'),
    ('assessment','官方费用依据','有符号费用及原始依据；不默认零费用','actuals'),
    ('bill','独立官方账单','正式分项、账期、含税口径、临时与修订关系','settlement'),
]


def report(store,access,profile_id=None,period_start=None,period_end=None):
    ledger.permission(access,'reader',ledger.profile_root(store,profile_id) if profile_id else None)
    start=period_start or date.today().isoformat();end=period_end or start
    if end<start:raise ValueError('业务止日不能早于起日')
    profile=ledger.get(store,profile_id,access,'profile') if profile_id else None
    records=ledger.records(store,access,profile_id) if profile else []
    documents=[];seen_sources=set()
    for row in store.db.execute('SELECT version_id FROM knowledge_version ORDER BY rowid DESC'):
        try:v=get_version(store,row[0],access)
        except (ValueError,PermissionError):continue
        # Business applicability is evaluated below; an accessible archive remains visible.
        if v['authority']!='official':continue
        source_key=(v['document_number'],v['source_url'])
        if source_key in seen_sources:continue
        seen_sources.add(source_key)
        gaps=[]
        if v['parse_status']!='ready':gaps.append('全文尚未完整识别，不能发布为可执行依据')
        if v['state']!='published':gaps.append('该版本尚未审核发布或已撤回')
        if not v['effective_from']<=start<=end<=(v['effective_to'] or '9999-12-31'):gaps.append('所选期间不在该版本声明有效期内')
        documents.append(dict(id=v['id'],name=v['title'],issuer=v['issuer'],source_url=v['source_url'],document_number=v['document_number'],region=v['region'],version=v['version'],parse_status=v['parse_status'],state=v['state'],effective_from=v['effective_from'],effective_to=v['effective_to'],missing=gaps))
    cards=[]
    for o in records:
        if o['kind']!='rule':continue
        p=o['payload'];missing=[];citations=[]
        try:rules.usable(store,o['record_id'],profile,start,access,period_end=end)
        except (ValueError,PermissionError) as exc:missing.append(str(exc))
        for cid in p['clause_ids']:
            c=get_clause(store,cid,access,require_published=False)
            citations.append(dict(title=c['document_title'],heading=c['heading'],text=c['text'],citation=c['citation']))
        linked=[]
        for r in store.db.execute('SELECT source_id FROM op_link WHERE target_id=?',(o['record_id'],)):
            try:used=ledger.get(store,r[0],access)
            except (ValueError,PermissionError):continue
            linked.append(dict(id=used['record_id'],name=used['name'],kind_name=ledger.NAMES[used['kind']]))
        cards.append(dict(id=o['record_id'],name=o['name'],tool=p['tool'],tool_name=rules.TOOL_NAMES[p['tool']],state_name=ledger.STATES[o['state']],usable=not missing,missing=missing,citations=citations,used_by=linked,impact=STAGES[p['tool']][1]))
    coverage=[]
    for tool,(stage,impact,required) in STAGES.items():
        found=[c for c in cards if c['tool']==tool and c['usable']]
        coverage.append(dict(tool=tool,name=rules.TOOL_NAMES[tool],stage=stage,impact=impact,required=required,usable=len(found)==1,missing=[] if len(found)==1 else ['未选择经营画像，尚不能判定适用性'] if not profile else ['缺少唯一适用且已审核的规则'] if not found else ['存在多份适用规则，业务操作须明确选择唯一版本'],rule_ids=[c['id'] for c in found]))
    materials=[]
    for kind,name,requirement,section in MATERIALS:
        found=[o for o in records if o['kind']==kind and (not o['payload'].get('period_start') or o['payload']['period_start']<=end and start<=o['payload']['period_end'])]
        checked=[o for o in found if o['state']=='checked']
        materials.append(dict(kind=kind,name=name,requirement=requirement,section=section,count=len(found),checked_count=len(checked),status='尚未收录' if not found else '已有资料待核' if not checked else '已核对目录，计算时仍校验完整期间与关联'))
    return dict(period_start=start,period_end=end,documents=documents,rules=cards,coverage=coverage,materials=materials,
                notice='已入库原文、已审核规则、已绑定业务事实分别核验。公开历史数据可完成研究链，不包含真实合同、平台结果或账单；未收录不表示不适用。规则影响的是规格、约束及核算，不改变现有模型权重。')
