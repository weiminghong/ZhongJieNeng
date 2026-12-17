"""Immutable report facts, generated instances, and append-only human review."""
from copy import deepcopy
import json
from .energy_store import opened, digest, action

SECTIONS={'prediction':'预测与修正','adoption':'方案与人工调整','risk':'风险与处置','settlement':'执行与结算','improvement':'问题与改进','experience':'可留存经验'}
FIELDS={'conclusion':'复盘结论','cause':'原因分析','action':'改进建议','condition':'适用条件','verification':'后续验证'}
KINDS=('period_instance_revision_v1','period_instance_review_v1')

def number(value):
    return '—' if value is None else format(value,'.5g') if isinstance(value,(int,float)) else str(value)

def amount(value):
    return '待核' if value is None else f'{value:,.2f}'

def candidates(body):
    """Only facts and field names are deterministic; no invented narrative."""
    result=[]
    def add(key,section,title,facts,refs):
        result.append({'id':key,'section':section,'title':title,'facts':facts,'evidence':refs,'fields':{k:'' for k in FIELDS}})
    labels={'power_day':'日前功率','power_revision':'日内功率修正','power_adoption':'功率人工采用','price_revision':'实时价格修正','price_adoption':'价格人工采用','day_price':'日前电价','spread':'日前—实时价差'}
    labels.update(power_adoption='功率采用值与模型对照',price_adoption='价格采用值与模型对照',
                  power_manual='功率人工修改效果',price_manual='价格人工修改效果',price_anchor='出清价自动换锚效果')
    diagnostics=body.get('forecast_diagnostics') or {}
    feedback=body.get('feedback') or {}
    model=feedback.get('model');strategy=feedback.get('strategy')
    if model:
        add('feedback-power','improvement','日内功率组合候选',[
            {'label':'同点复算','text':str(model['count'])+' 段，原模型与日前源预报等权组合'},
            {'label':'原模型 / 候选误差','text':number(model['before'])+' / '+number(model['after'])+' MW'},
            {'label':'候选状态','text':'可申请后续试用' if model['eligible'] else '仅观察，未满足样本或退化保护'}],['report-scope'])
    if strategy:
        add('feedback-strategy','improvement','报价策略复算',[
            {'label':'共同区间','text':str(strategy['count'])+' 段，固定受理假设'},
            {'label':'回放首位','text':strategy['name']},
            {'label':'相对已选方案','text':amount(strategy['change'])+' 美元，未发生实际交易'},
            {'label':'最差单段变化','text':amount(strategy.get('worst_change'))+' 美元'},
            {'label':'退化时段','text':number(strategy.get('regressed_hours'))},
            {'label':'候选状态','text':'待人工复核' if strategy['eligible'] else '原策略保留'}],['report-scope'])
    seen=set()
    for value in body.get('strategy_evaluations',[]):
        if value['id'] in seen:continue
        seen.add(value['id'])
        if value.get('replay_protocol')!='paired_public_energy_v2':
            add('legacy-strategy-'+value['id'],'settlement','旧版策略需重新回放',[
                {'label':'原口径','text':'旧版将负功率按零计算，原回执仅供查阅，本期未据此计算差额。'}],['report-scope'])
            continue
        add('global-strategy-'+value['id'],'settlement','申报前策略共同样本回放',[
            {'label':'共同区间','text':str(value['count'])+' 个'},
            {'label':'现行 / 功率 / 协同','text':' / '.join(number(value['totals'][k]) for k in ('baseline','power_only','coupled'))+' '+value['currency']},
            {'label':'分步增量','text':'；'.join({'power':'功率分步增量','price_strategy':'电价策略增量','total':'总差额'}[k]+' '+number(v) for k,v in value['differences'].items())},
            {'label':'适用范围','text':value['qualification']}],['report-scope'])
        result[-1]['facts'].extend([
            {'label':'可比电量','text':number(value['actual_quantity'])+' MWh'},
            {'label':'剔除负功率','text':str(sum('raw_power' in x for x in value['excluded']))+' 段'},
            {'label':'每兆瓦时增量','text':number(value['per_mwh_change']['difference'])+' '+value['currency']+'/MWh'}])
        if value['deviation_terms']:
            result[-1]['facts'].append({'label':'三组偏差扣款','text':' / '.join(number(value['breakdown'][k]['deviation_cost']) for k in ('baseline','power_only','coupled'))+' '+value['currency']})
    for key,v in body.get('metrics',{}).items():
        if not v.get('count'):continue
        facts=[{'label':'共同样本','text':str(v['count'])+' 小时'}]
        if key.endswith('_manual') or key=='price_anchor':
            auto=key=='price_anchor'
            facts.extend([{'label':('原模型' if auto else '人工调整前')+'平均绝对误差','text':number(v['before_mae'])+' '+v['unit']},
                          {'label':('自动换锚后' if auto else '人工调整后')+'平均绝对误差','text':number(v['after_mae'])+' '+v['unit']},
                          {'label':'误差变化','text':number(v['change'])+' '+v['unit']}])
        elif 'revision' in key or 'adoption' in key:
            facts.extend([{'label':'原模型平均绝对误差' if 'adoption' in key else '日前基线平均绝对误差','text':number(v.get('before_mae'))+' '+v.get('unit','')},
                {'label':'全部采用平均绝对误差' if 'adoption' in key else '日内修正平均绝对误差','text':number(v.get('after_mae'))+' '+v.get('unit','')},
                {'label':'误差变化','text':number(v.get('change'))+' '+v.get('unit','')}])
        else:facts.append({'label':'平均绝对误差','text':number(v.get('before_mae'))+' '+v.get('unit','')})
        add('metric-'+key,'adoption' if key.endswith(('_manual','_adoption','_anchor')) else 'prediction',labels.get(key,'预测分项'),facts,['report-'+key])
        from .energy_report_judgement import assess
        if key in ('power_day','day_price','spread'):
            result[-1]['facts'].append({'label':'结论范围','text':'单项误差，仅核对本期原始预测与实绩，未比较另一模型'})
            continue
        judgement=assess(v);result[-1]['judgement']=judgement
        result[-1]['facts']+=[{'label':'指标判断','text':judgement['name']},{'label':'结论范围','text':judgement['scope']}]
    events=diagnostics.get('events',{})
    scoring=diagnostics.get('scoring',{})
    market=diagnostics.get('market') or {}
    if market:
        quality=market['radiation']
        facts=[{'label':'总、直、散辐射核对','text':f"一致 {quality['passed']} 段，异常 {quality['failed']} 段，缺项 {quality['missing']} 段"},
               {'label':'价差与两价不符','text':str(market['spread_conflicts'])+' 段，冲突不计入方向评分'},
               {'label':'资料时标','text':'已揭示再分析背景，辐射按时间戳前一小时归属，非场站预报'}]
        add('market-quality','improvement','观测质量与异常排查',facts,['report-scope'])
        facts=[]
        for k,name in [('renewable_gap','风光出力'),('net_gap','净负荷')]:
            s=market['supply'][k]
            if s['count']:facts.append({'label':name+'相对日前源预报','text':str(s['count'])+' 段，均差 '+number(s['mean'])+' MW，平均绝对偏差 '+number(s['mae'])+' MW'})
        if market['parts_count']:
            terms=market['price_parts']
            facts.append({'label':'实时减日前 · '+str(market['parts_count'])+' 段均值','text':'、'.join(
                label+' '+number(terms[k]) for k,label in [('energy','能量'),('congestion','阻塞'),('loss','网损'),('unallocated','未分解')])+' 美元/MWh'})
        if facts:
            facts.append({'label':'解释范围','text':'同点市场分项与系统偏差，不据此判断因果'})
            add('market-drivers','prediction','供需偏差与价差分解',facts,['report-scope'])
        if market['weather_effects']:
            facts=[{'label':r['name']+' · '+str(r['count'])+' 段','text':number(r['before'])+' → '+number(r['after'])+' '+r['unit']+
                    ('，降幅 '+number(r['reduction']*100)+'%' if r['reduction'] is not None else '，基准为零')} for r in market['weather_effects']]
            facts.append({'label':'比较口径','text':'相邻小时云量分组，同目标下日前与日内平均绝对误差，样本仅作诊断'})
            add('market-weather','prediction','云量变化与日内修正',facts,['report-scope'])
            from .energy_report_judgement import weather_statement
            result[-1]['metric_statement']=weather_statement(market['weather_effects'])
    trace=diagnostics.get('trace') or {}
    if trace.get('count'):
        facts=[{'label':label,'text':str(trace[k])+' / '+str(trace['count'])+' 段'} for k,label in
               [('original','执行单据齐全'),('calculated','分项可复算'),('closed','对账销项'),('rule','适用条款与计算回执'),('complete','条款至销项完整关联')]]
        facts.append({'label':'范围','text':'本轮已采用且已结束的方案时段，声明记录不作现场验收依据'})
        add('market-trace','settlement','规则与执行依据覆盖',facts,['report-scope'])
    for i,d in enumerate(scoring.get('direction',[])):
        if not d['count'] and not d['neutral']:continue
        add('direction-'+str(i),'prediction',d['name']+'方向核对',[
            {'label':'方向命中','text':f"{d['matches']} / {d['count']} 段，中性排除 {d['neutral']} 段"},
            {'label':'预测实时高 / 低于日前','text':f"{d['positive']} / {d['negative']} 段"},
            {'label':'实际实时高 / 低于日前','text':f"{d['actual_positive']} / {d['actual_negative']} 段"},
            {'label':'适用范围','text':'仅本批同点方向，不能推断现场表现' if d['minimum_met'] else '未达最少样本数，不判定整体方向能力'}],['report-scope'])
        from .energy_report_judgement import direction_statement
        result[-1]['metric_statement']=direction_statement(d)
    if scoring.get('joint'):
        add('joint-coverage','prediction','量价同点区间覆盖',[
            {'label':x['name'],'text':f"{x['covered']} / {x['count']} 段，"+(
                '未设目标或样本不足' if x['target_met'] is None else '当前样本达到研究目标' if x['target_met'] else '当前样本低于研究目标')}
            for x in scoring['joint']]+[{'label':'解释','text':'两条边际区间同时覆盖的经验频率，未做联合概率校准'}],['report-scope'])
    for section,key,title in [('prediction','price_events','日前关键价格时段'),('risk','risk_events','量价组合风险核对')]:
        records=[r for r in events.get(key,[]) if r['count']]
        if records:
            facts=[{'label':r['name'],'text':f"共同 {r['count']} 段，命中 {r['hit']}，误报 {r['false_alarm']}，漏报 {r['missed']}，正确未报 {r['correct_negative']}"} for r in records]
            if section=='risk':facts.append({'label':'判断依据','text':events['basis']})
            else:facts.append({'label':'高价、低价、相邻时段变幅','text':' / '.join(number(r['threshold']) for r in events[key])+' 美元/MWh'})
            add('event-'+key,section,title,facts,['report-scope'])
    for r in (diagnostics.get('monitor') or {}).get('groups',[]):
        add('monitor-'+str(r['revision'])+'-'+r.get('target','legacy')+'-'+str(r.get('batch',0)),'risk',r['name']+'监测反馈',[
            {'label':'条件版本','text':f"第{r['revision']}版，阈值 {number(r['threshold'])} {r['unit']}"},
            {'label':'机会','text':f"已核 {r['reviewed']}，待核 {r['unreviewed']}，缺共同样本 {r['unavailable']}，其中冷却抑制 {r['cooldown']}"},
            {'label':'人工判断','text':'、'.join(name+' '+str(r['feedback_counts'][k]) for k,name in [('confirmed','命中'),('false_alarm','误报'),('missed','漏报'),('correct_negative','正确未报')])}],['report-scope'])
        if r.get('case_counts'):
            result[-1]['facts'].append({'label':'处置进展','text':'、'.join(
                label+' '+str(r['case_counts'][k]) for k,label in [('pending','待接单'),('claimed','处理中'),('escalated','已升级'),('resolved','已解除')])})
    grouped={}
    for r in body.get('risk_records',[]):grouped.setdefault(r['name'],[]).append(r)
    for i,(name,rows) in enumerate(grouped.items()):
        add('risk-'+str(i),'risk',name,[{'label':'触发记录','text':str(len(rows))+' 项'},
            {'label':'触发依据','text':rows[0].get('text','')},
            {'label':'已登记处理','text':str(sum(bool(r.get('handling')) for r in rows))+' 项'},
            {'label':'对应时段','text':'、'.join((r.get('start') or '范围条件').replace('T',' ')[:16] for r in rows)}],['report-scope'])
    for i,item in enumerate(body.get('business_plans',[])):
        if item.get('adopted_starts')==[]:
            # A replacement keeps the previous receipt in evidence, not in current totals.
            continue
        draft=item['archive'].get('draft')
        from .energy_performance import contributions
        for j,term in enumerate(contributions(item)):
            add(f'contract-result-{i}-{j}','settlement',term['name']+'履约与差额',[
                {'label':'本次分解','text':number(term['quantity'])+' MWh'},
                {'label':'合同差额','text':amount(term['difference'])+' '+term['currency']},
                {'label':'对账状态','text':'已复核销项' if term['closed'] else '核对中'}],['report-scope'])
        paid=item.get('performance')
        if paid:
            facts=[{'label':k,'text':amount(paid[key])+' '+paid['currency']} for key,k in
                   [('recovery','回收'),('penalty','考核'),('adjustment','补退'),('receivable','本版应收'),('paid','累计实收'),('balance','未结差额')]]
            if paid['green']:
                carry=paid['green']['carry_mwh']
                facts.append({'label':'绿证核销','text':str(paid['green']['count'])+' 张，'+('结转 '+number(carry)+' MWh' if carry else '无结转')})
            add(f'payment-{i}','settlement','收付与权益核销',facts,['report-scope'])
            result[-1]['settlement_check']={'balanced':paid['matched'],'carry':paid['green']['carry_mwh'] if paid['green'] else None}
        review=item.get('reconciliation')
        if review:
            add('reconciliation-'+review['id'],'settlement','执行对账与差异处理',[
                {'label':'采用版本','text':'量价第'+str(item['plan_version'])+'版'},
                {'label':'对账范围','text':str(len(review['rows']))+' 个原生区间'},
                {'label':'待处理事项','text':str(review['open_count'])+' 项'},
                {'label':'核对结果','text':'；'.join(x['name']+('：'+x.get('reason','') if x['state']=='acknowledged' else '：待处理') for x in review['issues']) or '声明数据无未处理差异'},
                {'label':'经营资格','text':'研究核对记录；尚非正式结算'}],['report-business-'+str(i)] if i<6 else ['report-scope'])
            result[-1]['facts']+=[{'label':'销项状态','text':'原件或核算已改变，须重新核对' if item.get('reconciliation_stale') else '已复核销项' if review.get('status')=='closed' else '尚未完成复核销项'},
                                  {'label':'补正追踪','text':str(len(review.get('resolved_history',[])))+' 项原差异已由新原件或重算消除'}]
        for calculation in item.get('calculations',[])[:3]:
            currency_name='人民币' if calculation.get('currency')=='CNY' else '美元'
            totals=calculation['totals'];phase={'expected':'方案预估','observed':'已揭示研究核对','execution':'执行原件核对'}[calculation['phase']]
            add('calculation-'+calculation['id'],'settlement',phase,[
                {'label':'固定版本','text':'量价第'+str(item['plan_version'])+'版 / 业务第'+str(draft['revision'])+'版'},
                {'label':'完整区间','text':str(totals['covered'])+' / '+str(totals['expected'])},
                {'label':'研究毛额','text':amount(totals['gross'])+' '+currency_name},
                {'label':'明确费用','text':amount(totals['cost'])+' '+currency_name},
                {'label':'扣除已填费用后参考','text':amount(totals['net_reference'])+' '+currency_name},
                {'label':'口径','text':'研究程序分列日前、实时偏差与合同差额；正式规则及原件核验仍待齐备'}],
                ['report-business-'+str(i)] if i<6 else ['report-scope'])
        for value in item.get('strategy_evaluations',[])[:3]:
            if value['id'] in seen or value.get('replay_protocol')!='paired_public_energy_v2':continue
            seen.add(value['id'])
            add('strategy-'+value['id'],'settlement','冻结策略同样本回放',[
                {'label':'共同区间','text':str(value['count'])+' 个'},
                {'label':'现行 / 功率 / 协同','text':' / '.join(number(value['totals'][k]) for k in ('baseline','power_only','coupled'))+' '+value['currency']},
                {'label':'总差额','text':number(value['differences']['total'])+' '+value['currency']},
                {'label':'成交假设与范围','text':value['qualification']}],['report-business-'+str(i)] if i<6 else ['report-scope'])
        for value in item.get('value_comparisons',[])[:3]:
            currency='人民币' if value.get('currency')=='CNY' else '美元'
            labels={'day_ahead':'日前分项','real_time_difference':'实时偏差','contract_difference':'合同分项','green_attribute':'环境属性','fees':'费用'}
            add('value-'+value['id'],'settlement','同样本价值比较',[
                {'label':'共同区间','text':str(value['count'])+' 个'},
                {'label':'原版 / 候选','text':number(value['before'])+' / '+number(value['after'])+' '+currency},
                {'label':'绝对差额','text':number(value['difference'])+' '+currency},
                {'label':'差额分项','text':'；'.join(labels[k]+' '+number(v)+' '+currency for k,v in value['attribution'].items())},
                {'label':'适用口径','text':'同实绩、同价格的账本差额，不等于因果收益或正式净收益'}],['report-business-'+str(i)] if i<6 else ['report-scope'])
        comparisons=item.get('comparisons',[])
        if comparisons:
            obj=draft['body']['object_name'] if draft else item.get('execution_context',{}).get('object_name') or '固定采用方案'
            facts=[{'label':'采用版本','text':'量价第'+str(item['plan_version'])+'版'},{'label':'区间数量','text':str(len(comparisons))+' 个，逐时原值保存在本报告固定依据'}]
            for key,label in [('planned_quantity','计划申报量'),('submitted_quantity','登记申报量'),('day_ahead_cleared_quantity','日前出清量'),('metered_quantity','登记计量')]:
                values=[r[key] for r in comparisons if r.get(key) is not None]
                facts.append({'label':label,'text':(number(sum(values))+' MWh') if len(values)==len(comparisons) else '缺项；可核对 '+str(len(values))+' / '+str(len(comparisons))+' 个区间'})
            facts.append({'label':'核验状态','text':'登记原件与研究核对；不计算正式净额'})
            add('business-'+str(i),'settlement',obj+'执行对照',facts,['report-business-'+str(i)] if i<6 else ['report-scope'])
            continue
        if draft is None:
            add('business-'+str(i),'settlement',item.get('execution_context',{}).get('object_name') or '固定采用方案',[
                {'label':'采用版本','text':'量价第'+str(item['plan_version'])+'版'},
                {'label':'经营草案','text':'采用时未登记独立合同与申报草案'},
                {'label':'执行原件','text':str(len(item.get('executions',[])))+' 份'}],['report-business-'+str(i)] if i<6 else ['report-scope'])
            continue
        b=draft['body'];contract=draft.get('contract') or {}
        add('business-'+str(i),'settlement',b.get('object_name') or '固定业务方案',[
            {'label':'方案版本','text':'量价第'+str(item['plan_version'])+'版 / 业务第'+str(draft['revision'])+'版'},
            {'label':'合同','text':(contract.get('contract_details') or {}).get('name') or '未关联'},
            {'label':'执行原件','text':str(len(item.get('executions',[])))+' 份'},
            {'label':'草案覆盖','text':str(len(b.get('rows',[])))+' 个时段'},
            {'label':'生效时段','text':str(len(item.get('adopted_starts',[])))+' 个时段'}],['report-business-'+str(i)] if i<6 else ['report-scope'])
    for i,r in enumerate(body.get('business_records',[])):
        values=r.get('values',{});units=(r.get('contract_details') or {})
        facts=[{'label':'业务对象','text':r['object_name']},{'label':'记录版本','text':'第'+str(r['version'])+'版'},
            {'label':'覆盖时段','text':r['start'].replace('T',' ')[:16]+' 至 '+r['end'].replace('T',' ')[:16]+' UTC'},
            {'label':'原件依据','text':r['basis']}]
        for key,label,unit in [('quantity','原件电量',units.get('quantity_unit','MWh')),('price','原件价格',str(values.get('currency',''))+'/'+units.get('price_unit','MWh')),('amount','原账单金额',str(values.get('currency','')))]:
            if key in values:facts.append({'label':label,'text':number(values[key])+' '+unit})
        if 'amount_basis' in values:facts.append({'label':'账单声明口径','text':{'net':'净额声明','gross':'毛额声明','undisclosed':'原件未说明'}.get(values['amount_basis'],'原件口径待核对')})
        add('record-'+str(i),'settlement',r['kind_name'],facts,['report-scope'])
    for section in SECTIONS:
        if any(x['section']==section for x in result):continue
        facts=[{'label':'配对范围','text':str(body.get('covered_hours',0))+' / '+str(body.get('expected_hours',0))+' 小时'}]
        if section=='adoption':facts=[{'label':'采用记录','text':'无整版归档对照，分组采用另计'}]
        if section=='risk':facts=[{'label':'风险记录','text':'本报告没有触发记录'}]
        if section=='settlement':facts=[{'label':'业务原件','text':'常规登记未匹配，分组原件按权限另列'}]
        if section=='improvement':facts.append({'label':'排除记录','text':str(len(body.get('excluded',[])))+' 项'})
        if section=='experience':facts.append({'label':'经验状态','text':'候选，尚待人工确认'})
        add(section+'-scope',section,SECTIONS[section],facts,['report-scope'])
    return result

def originals(report):
    body=report['body']
    if 'instances' in body:return deepcopy(body['instances'])
    items=candidates(body)
    for s in body.get('sections',[]):
        for i,item in enumerate(s.get('agent_items',[])):
            items.append({'id':'legacy-'+s['key']+'-'+str(i),'section':s['key'],'title':item['title'],
                'facts':[],'evidence':item.get('evidence',[]),'fields':{'conclusion':item['text'],'cause':'','action':''}})
    return items

def workspace(c,report):
    items=originals(report);byid={x['id']:x for x in items}
    original_fields={x['id']:x['fields'] for x in items}
    for item in items:item.update(revision=0,state='pending',review=None,history=[])
    sequence=0
    for row in c.execute('SELECT * FROM energy_action WHERE object_id=? AND kind IN (?,?) ORDER BY id',(report['id'],*KINDS)):
        sequence=row['id']
        d=json.loads(row['detail']);item=byid.get(d.get('item_id'))
        if not item:raise ValueError('复盘修订记录无法与原实例核对')
        if row['kind']==KINDS[0]:
            item.update(fields=d['fields'],revision=d['revision'],state='pending',review=None)
            item['history'].append({'revision':d['revision'],'fields':d['fields'],'reason':d['reason'],'at':row['at'],'operator_name':d['operator_name']})
        else:
            item.update(state=d['state'],review={'at':row['at'],'operator_name':d['operator_name'],'reason':d['reason']})
    for item in items:
        item['original_fields']=original_fields[item['id']]
        item['token']=digest({'report':report['content_hash'],'instance':item})
    archive=c.execute("SELECT detail FROM energy_action WHERE kind='period_instance_archive_v1' AND object_id=? ORDER BY id DESC LIMIT 1",(report['id'],)).fetchone()
    if archive:
        fixed=json.loads(archive['detail'])
        if fixed['instances']!=items:raise ValueError('归档实例与原审核版本不一致')
    elif report.get('archive'):
        for item in items:item['state']='legacy_archived'
    approved=sum(x['state']=='approved' for x in items)
    return {'items':items,'hash':digest(items),'sequence':sequence,'approved':approved,'total':len(items),'can_archive':bool(items) and approved==len(items)}

def mutate(path,rid,payload,actor,key,access,*,operator_name):
    from . import energy_period_report as reports
    if set(payload)-{'item_id','expected_token','operation','fields','reason'}:raise ValueError('复盘修改字段不正确')
    if payload.get('operation') not in ('edit','approve','needs_info'):raise ValueError('请选择有效的本条操作')
    if not isinstance(key,str) or not 8<=len(key)<=160:raise ValueError('操作标记无效')
    with opened(path,write=True) as c:
        report=reports.detail(c,rid);reports.authorize(access,report['source_id'],True)
        if actor!=access.principal:raise PermissionError('审核身份不一致')
        for row in c.execute('SELECT actor,detail FROM energy_action WHERE object_id=? AND kind IN (?,?)',(rid,*KINDS)):
            saved=json.loads(row['detail'])
            if saved.get('request_key')==key:
                if row['actor']!=actor or saved['request']!=payload:raise ValueError('操作标记已用于其他内容')
                return {'saved':True,'instance_review':workspace(c,report)}
        if report['archive']:raise ValueError('报告已归档，请保留原版并生成新报告')
        if reports.report_evidence(c,report)['status']!='verified':raise ValueError('原报告依据无法核验，不能修订或审核')
        state=workspace(c,report);item=next((x for x in state['items'] if x['id']==payload.get('item_id')),None)
        if not item:raise ValueError('所选复盘实例不存在')
        if payload.get('expected_token')!=item['token']:raise ValueError('本条版本已变化，请核对最新保存内容；未保存文字仍可保留')
        reason=payload.get('reason','')
        if not isinstance(reason,str) or len(reason)>1200:raise ValueError('请填写有效理由')
        d={'item_id':item['id'],'request_key':key,'request':payload,'operator_name':operator_name,'reason':reason.strip()}
        if payload['operation']=='edit':
            fields=payload.get('fields')
            if not isinstance(fields,dict) or set(fields)!=set(item['fields']) or any(not isinstance(v,str) or len(v)>4000 for v in fields.values()):raise ValueError('只能修订本条已生成的分析字段；固定事实保持只读')
            fields={k:v.strip() for k,v in fields.items()}
            if any(item['fields'].get(k,'').strip() and not value for k,value in fields.items()):
                raise ValueError('已生成的分析字段不能清空，请说明缺项或保留原文')
            from .energy_report_judgement import validate,validate_claims
            validate_claims(report['body'],fields)
            validate(item,fields)
            if fields=={k:v.strip() for k,v in item['fields'].items()}:raise ValueError('没有修改内容，不另存版本')
            if not any(fields.values()) or len(reason.strip())<3:raise ValueError('请保留有效分析并填写至少三个字的修订理由')
            d.update(fields=fields,revision=item['revision']+1);kind=KINDS[0]
        else:
            if 'fields' in payload:raise ValueError('审核不能同时改写正文')
            if payload['operation']=='needs_info' and len(reason.strip())<3:raise ValueError('请填写至少三个字的补充要求')
            if payload['operation']=='approve' and report['body']['analysis'].get('status')=='provider_failed':raise ValueError('生成分析未完成，不能审核通过')
            if payload['operation']=='approve':
                from .energy_report_judgement import validate,validate_claims
                validate_claims(report['body'],item['fields'])
                validate(item,item['fields'])
            d['state']='approved' if payload['operation']=='approve' else 'needs_info';kind=KINDS[1]
        action(c,actor,kind,rid,d)
        return {'saved':True,'instance_review':workspace(c,report)}

def freeze(c,report,expected):
    state=workspace(c,report)
    if expected!=state['hash']:raise ValueError('逐条审核版本已变化，请核对后再归档')
    from .energy_report_judgement import validate_claims
    for item in state['items']:
        validate_claims(report['body'],item['fields'])
    if not state['can_archive']:raise ValueError('请先完成全部实例的逐条审核；需补充项不计为通过')
    return state
