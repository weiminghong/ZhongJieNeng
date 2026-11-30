"""Operating readiness, existing-weight inference and explicit binding validation."""
from datetime import date,datetime,timedelta
from decimal import Decimal
import json,math
import numpy as np
from . import operating_store as ledger,operating_rules as rules,learning as ml,task_catalog as tasks
from .serving import now
from .storage import digest,encoded

D=Decimal
COMPONENTS={'spot_energy':'现货电能','contract_difference':'合约电能差价','green_value':'绿色权益','mechanism_difference':'机制差价','deviation_recovery':'偏差收益回收','allocation':'分摊返还','other_fee':'其他费用'}


def profile_gaps(profile,day=None,store=None):
    p=profile['payload'];missing=[]
    for key,label in [('market_subject','市场注册主体'),('price_node','价格节点或官方结算参考点'),('meter_point','结算计量点'),('measurement_boundary','计量边界'),('qualification_basis','资格核对依据')]:
        if not p.get(key):missing.append('经营画像缺少'+label)
    if p['participation']=='unknown':missing.append('参与方式尚未核对')
    if p['day_ahead_settlement']=='unknown':missing.append('是否参与日前结算尚未核对')
    if p['participation']=='bidder' and not p['dispatch_unit']:missing.append('报量报价画像缺少调度单元')
    if p['capacity_mw'] is None:missing.append('登记容量尚未核对')
    if profile['state']!='checked':missing.append('经营画像资料尚未完成核对')
    if day and not p['effective_from']<=day<=(p.get('effective_to') or '9999-12-31'):missing.append('经营画像有效期不覆盖业务日')
    if day and store:
        root=ledger.profile_root(store,profile['record_id'])
        rows=store.db.execute("WITH RECURSIVE v(record_id) AS (SELECT record_id FROM op_record WHERE record_id=? UNION ALL SELECT r.record_id FROM op_record r JOIN v ON r.parent_id=v.record_id WHERE r.kind='profile') SELECT r.record_id FROM op_record r JOIN v USING(record_id) WHERE json_extract(r.payload_json,'$.effective_from')<=? AND COALESCE(json_extract(r.payload_json,'$.effective_to'),'9999-12-31')>=? AND (SELECT e.state FROM op_event e WHERE e.record_id=r.record_id ORDER BY e.rowid DESC LIMIT 1)='checked' ORDER BY json_extract(r.payload_json,'$.effective_from') DESC,r.rowid DESC LIMIT 1",(root,day,day)).fetchone()
        if rows and rows[0]!=profile['record_id']:missing.append('该业务日已有较新已核对画像，请明确选择对应版本，不自动替换历史参数')
    return missing


def validate_bid(store,obj,access):
    p=obj['payload'];profile=ledger.get(store,obj['profile_version_id'] or obj['profile_id'],access,'profile');q=profile['payload'];blockers=profile_gaps(profile,p['period_start'],store);notes=[]
    if q['participation']!='bidder':blockers.append('当前经营画像尚未明确适用报量报价路径')
    if not p.get('forecast_id'):blockers.append('缺少绑定的保存预测')
    else:
        f=ledger.get(store,p['forecast_id'],access,'forecast',obj['profile_id'])
        if f['payload'].get('task')!='pv_day_ahead_reference':blockers.append('报价须绑定光伏日前预测')
        if f['payload'].get('period_start')!=p['period_start'] or f['payload'].get('period_end')!=p['period_end']:blockers.append('预测与方案业务期间不一致')
    for scope,basis,ids,label in [('contract_scope','contract_basis','contract_ids','合同'),('rights_scope','rights_basis','reservation_ids','权益')]:
        if p.get(scope)=='unknown' or not p.get(basis):blockers.append(label+'适用情况及依据尚未核对')
        elif (p[scope]=='bound')!=bool(p.get(ids)):blockers.append(label+'范围声明与绑定记录不一致')
    for key,kind in [('contract_ids','contract'),('reservation_ids','reservation')]:
        for oid in p.get(key,[]):
            r=ledger.get(store,oid,access,kind,obj['profile_id'])
            if r['state'] not in {'checked','approved'}:blockers.append(ledger.NAMES[kind]+'未核对或已失效')
            if not r['payload']['period_start']<=p['period_start']<=p['period_end']<=r['payload']['period_end']:blockers.append(ledger.NAMES[kind]+'有效期间不覆盖方案')
    admitted=[]
    for oid in p['rule_ids']:
        try:admitted.append(rules.usable(store,oid,profile,p['period_start'],access,period_end=p['period_end']))
        except (ValueError,PermissionError) as e:blockers.append(str(e))
    bid_rules=[r for r in admitted if r['payload']['tool']=='bid_constraints_v1']
    if len(bid_rules)!=1:blockers.append('须且只能绑定一份适用报量报价约束规则')
    if q.get('available_capacity_mw') is None:blockers.append('缺少已核对可用容量')
    grouped={}
    for row in p['rows']:grouped.setdefault((row['start'],row['end']),[]).append(row)
    if bid_rules:
        params=bid_rules[0]['payload']['parameters']
        if len(grouped)!=params['point_count']:blockers.append('申报时段数量不符合所选规则')
        ordered=sorted(grouped)
        for a,b in zip(ordered,ordered[1:]):
            if a[1]!=b[0]:blockers.append('申报曲线存在缺口');break
        if ordered:
            first=datetime.fromisoformat(ordered[0][0].replace('Z','+00:00')).astimezone(ledger.TZ)
            last=datetime.fromisoformat(ordered[-1][1].replace('Z','+00:00')).astimezone(ledger.TZ)
            if first.strftime('%H:%M:%S')!='00:00:00' or first.date().isoformat()!=p['period_start'] or last.date().isoformat()!=(date.fromisoformat(p['period_end'])+timedelta(days=1)).isoformat() or last.strftime('%H:%M:%S')!='00:00:00':blockers.append('申报曲线未完整覆盖声明业务日')
        deadline_day=date.fromisoformat(p['period_start'])+timedelta(days=params['deadline_offset_days'])
        deadline=datetime.fromisoformat(deadline_day.isoformat()+'T'+params['deadline_local']+':00+08:00')
        if datetime.now(ledger.TZ)>deadline:notes.append('已超过所绑定常规时限；当前只作历史内容核验。实际采用内容和延期例外须以平台回执、正式通知核实，不由本工具假定。')
        for (start,end),rows in grouped.items():
            minutes=(datetime.fromisoformat(end.replace('Z','+00:00'))-datetime.fromisoformat(start.replace('Z','+00:00'))).total_seconds()/60
            if minutes!=params['interval_minutes']:blockers.append('申报时段粒度不符合规则');break
            if len(rows)>params['max_segments']:blockers.append('报价段数超过规则上限');break
            prices=[r['price_yuan_mwh'] for r in sorted(rows,key=lambda x:x['segment'])]
            if any(v is None or not D(params['min_price'])<=D(v)<=D(params['max_price']) for v in prices):blockers.append('报价缺失或超出原文约束');break
            if params['price_order']=='nondecreasing' and any(D(b)<D(a) for a,b in zip(prices,prices[1:])):blockers.append('报价段价格未按所选原文要求递增');break
            if params['price_order']=='nonincreasing' and any(D(b)>D(a) for a,b in zip(prices,prices[1:])):blockers.append('报价段价格未按所选原文要求递减');break
            if q.get('available_capacity_mw') is not None and sum((D(r['quantity_mwh']) for r in rows),D(0))>D(q['available_capacity_mw'])*D(str(minutes))/60:blockers.append('申报量超过所声明可用容量的期间电量');break
    from .policy_verification import phase_bindings
    return dict(policy_evidence=phase_bindings(store,profile,p['period_start'],p['period_end'],access,'方案'),blockers=list(dict.fromkeys(blockers)),notices=notes,passed=not blockers,formal_submission_connected=False,notice='本地方案内容核验，不向交易平台发送申报；可用容量和规则语义仍以所绑定资料为依据。')


def infer(store,input_id,rule_id,access,actor,reason,key):
    ledger.permission(access,'editor');source=ledger.get(store,input_id,access,'model_input');profile=ledger.get(store,source['profile_version_id'] or source['profile_id'],access,'profile');p=source['payload']
    if source['state']!='checked':raise ValueError('模型输入快照须先完成来源和特征核验')
    model=ml.get_object(store,p['model_id'],'model');m=model['payload'];task=m['task']
    if ml.job(store,m['job_id'])['state']!='succeeded':raise ValueError('既有模型未有真实成功退出记录')
    if p['period_start']!=p['period_end']:raise ValueError('现有模型输入适配器一次仅运行一个业务日')
    day=p['period_start']
    if date.fromisoformat(day)<=date.fromisoformat(m['selection_end'])+timedelta(days=1) or day<m['splits']['tune'][0]:raise ValueError('业务日不得早于既有模型训练和选参边界')
    if m['splits']['final_audit'][0]<=day<=m['splits']['final_audit'][1] and (ml.state(store,tasks.seal(model))['state']!='consumed' or ml.state(store,tasks.seal(model))['detail'].get('model_id')!=model['id']):raise ValueError('既有模型最终审计区间仍封存，本接口不启封或执行训练')
    expected_unit=tasks.spec(task)['display_unit']
    rows=p['rows'];rule=rules.usable(store,rule_id,profile,day,access,'forecast_contract_v1') if rule_id else None
    params=rule['payload']['parameters'] if rule else dict(unit=expected_unit,interval_minutes=60 if tasks.spec(task)['hourly'] else 15,point_count=len(rows) if tasks.spec(task)['intraday'] else len(tasks.slots(task)))
    if params['unit']!=expected_unit:raise ValueError('预测规格单位与既有模型任务不一致')
    if p['feature_names']!=m['policy']['features']:raise ValueError('所选模型的特征合同已经不匹配')
    if len(rows)!=params['point_count'] or (not tasks.spec(task)['intraday'] and len(rows)!=len(tasks.slots(task))):raise ValueError('输入点数与所选模型和规则不一致，不自动补点')
    ordered=sorted(rows,key=lambda r:r['start']);slots=[]
    for row in ordered:
        start=datetime.fromisoformat(row['start'].replace('Z','+00:00')).astimezone(ledger.TZ)
        end=datetime.fromisoformat(row['end'].replace('Z','+00:00')).astimezone(ledger.TZ)
        if (end-start).total_seconds()!=params['interval_minutes']*60:raise ValueError('模型输入时间粒度不匹配')
        if row['start']<=p['cutoff_at']:raise ValueError('模型预测目标必须在声明信息截止之后')
        if start.date().isoformat()!=day:raise ValueError('模型目标时段不属于声明业务日')
        slots.append(start.hour*4+start.minute//15+(3 if tasks.spec(task)['hourly'] else 0))
    expected_grid=tasks.slots(task)
    if tasks.spec(task)['intraday']:
        step=4 if tasks.spec(task)['hourly'] else 1
        if not slots or slots!=sorted(set(slots)) or any(x not in expected_grid for x in slots) or any(b-a!=step for a,b in zip(slots,slots[1:])):raise ValueError('未来滚动目标不符合既有模型网格')
    elif slots!=expected_grid:raise ValueError('目标时间网格与既有模型合同不一致')
    known=p.get('available_at') if p['time_basis'] in {'provided_time','verified_publication'} else source['created_at']
    if not known or known>p['cutoff_at']:raise ValueError('输入在所声明决策时点尚不可用，不能用事后资料冒充当时输入')
    fingerprint=digest(dict(input=input_id,rule=rule_id,actor=actor,reason=reason,principal=access.principal))
    prior=store.db.execute('SELECT * FROM op_request WHERE request_key=?',(key,)).fetchone()
    if prior:
        if prior['request_hash']!=fingerprint:raise ValueError('提交标记已绑定另一推理请求')
        result=json.loads(prior['response_json']);ledger.get(store,result['id'],access);return result
    data=dict(x=np.asarray([[np.nan if v is None else v for v in r['features']] for r in ordered],dtype=np.float64),days=np.array([day]*len(rows)),slots=np.array(slots),y=np.full(len(rows),np.nan))
    values=ml.predict_payload(m,data)
    if len(values)!=len(rows) or not np.isfinite(values).all():raise ValueError('既有模型未返回完整有效结果，未保存预测')
    payload=dict(name=p['name']+' · 预测结果',period_start=day,period_end=day,task=task,unit=expected_unit,model_id=model['id'],model_name=model['display_name'],input_id=input_id,rule_id=rule_id,cutoff_at=p['cutoff_at'],time_policy='provided_history' if p['time_basis']=='provided_time' else p['time_basis'],source_kind=source['source_kind'],clause_ids=rule['payload']['clause_ids'] if rule else [],technical_contract=dict(unit=expected_unit,expected_grid_points=len(tasks.slots(task)),provided_points=len(rows),interval_minutes=params['interval_minutes'],official_reporting_rule_bound=bool(rule)),rows=[dict(start=r['start'],end=r['end'],value=float(v)) for r,v in zip(ordered,values)],notice='复用已有权重实际推理；技术规格来自现有模型，不冒称官方报送要求。本接口未训练、未优化精度，也未证明场站生产精度。')
    from .policy_verification import phase_bindings
    payload['policy_evidence']=phase_bindings(store,profile,day,day,access,'预测')
    payload['quality_warnings']=[]
    missing_count=int(np.isnan(data['x']).sum())
    if missing_count:payload['quality_warnings'].append(f'输入有{missing_count}个缺失特征值，沿用该模型已有缺失处理，不证明这些原始数据已齐备。')
    if task.startswith('pv_') and (values<0).any():payload['quality_warnings'].append(f'既有模型返回{int((values<0).sum())}个负功率点，原值保留待复核，未静默截断；不能直接作为物理可发能力。')
    store.db.execute('BEGIN IMMEDIATE')
    try:
        existing=store.db.execute('SELECT * FROM op_request WHERE request_key=?',(key,)).fetchone()
        if existing:
            if existing['request_hash']!=fingerprint:raise ValueError('提交标记已绑定另一请求')
            store.db.rollback();return json.loads(existing['response_json'])
        oid=ledger.add(store,'forecast',payload,profile['record_id'],source['source_kind'],access,actor,reason,state='completed')
        for target,role in [(input_id,'input'),(rule_id,'rule')]:
            if target:store.db.execute('INSERT INTO op_link VALUES(?,?,?)',(oid,target,role))
        result=dict(id=oid,name=payload['name'],state='completed')
        store.db.execute('INSERT INTO op_request VALUES(?,?,?,?,?)',(key,fingerprint,access.principal,encoded(result),now()));store.db.commit()
    except Exception:store.db.rollback();raise
    return result


def readiness(store,profile_id,access,period_start=None,period_end=None):
    profile=ledger.get(store,profile_id,access,'profile');objects=ledger.records(store,access,profile_id)
    period_start=period_start or date.today().isoformat();period_end=period_end or period_start
    if period_end<period_start:raise ValueError('业务止日不能早于起日')
    if period_start and period_end:
        objects=[o for o in objects if not o['payload'].get('period_start') or o['payload']['period_start']<=period_end and period_start<=o['payload']['period_end']]
    checked=[o for o in objects if o['state'] in {'checked','approved','completed','closed'} and (not o['payload'].get('period_start') or o['payload']['period_start']<=period_start<=period_end<=o['payload']['period_end'])]
    def has(k):return any(o['kind']==k for o in checked)
    q=profile['payload'];gaps=list(dict.fromkeys(profile_gaps(profile,period_start,store)+profile_gaps(profile,period_end,store)));bid=next((o for o in objects if o['kind']=='bid'),None)
    good_receipts=[o for o in checked if o['kind']=='receipt' and o['payload']['result'] in {'accepted','sealed'} and o['payload']['effective_submission']]
    # A receipt is useful only with the same checked submission and approved bid.
    chain_receipts=[]
    for receipt in good_receipts:
        try:
            submission=ledger.get(store,receipt['payload']['submission_id'],access,'submission',profile_id)
            selected_bid=ledger.get(store,submission['payload']['bid_id'],access,'bid',profile_id)
            if submission['state']=='checked' and selected_bid['state']=='approved' and validate_bid(store,selected_bid,access)['passed']:
                chain_receipts.append(receipt)
        except (ValueError,PermissionError):continue
    good_receipts=chain_receipts
    clearing_stages={o['payload']['stage'] for o in checked if o['kind']=='clearing'}
    required=['real_time']+(['day_ahead'] if q['day_ahead_settlement']=='yes' else [])
    market_missing=[('日前出清' if stage=='day_ahead' else '实时出清')+'尚未核对' for stage in required if stage not in clearing_stages]
    if not has('meter'):market_missing.append('正式结算计量尚未核对')
    exempt=q['participation']=='price_taker' and bool(q['qualification_basis'])
    from .policy_readiness import report
    policy=report(store,access,profile_id,period_start,period_end)
    required_tools={'forecast_contract_v1','rounding_v1','spot_energy_v1'}
    if q['participation']=='bidder':required_tools.add('bid_constraints_v1')
    rule_gaps=[c['name']+'：'+'；'.join(c['missing']) for c in policy['coverage'] if c['tool'] in required_tools and not c['usable']]
    stages=[dict(name='经营底账',ready=not gaps,missing=gaps),dict(name='规则适用与核验',ready=not rule_gaps,missing=rule_gaps),dict(name='现有模型预测',ready=has('model_input') and has('forecast'),missing=[] if has('forecast') else ['缺少已核验输入和保存预测；不借用山东结果冒充本站']),dict(name='申报准备与回执',ready=bool(good_receipts) or exempt,missing=[] if good_receipts or exempt else ['缺少实际采用内容的受理/封存回执；未知或拒绝回执不算完成']),dict(name='出清与计量',ready=not market_missing,missing=market_missing),dict(name='合同与权益',ready=has('contract') or has('right'),missing=[] if has('contract') or has('right') else ['尚未接入，或尚未完成明确不适用声明；不能默认余额为零']),dict(name='分项核算与官方对账',ready=any(o['kind']=='reconciliation' and o['payload']['matched'] for o in checked),missing=[] if any(o['kind']=='reconciliation' and o['payload']['matched'] for o in checked) else ['缺少完整选定分项、独立官方账单或仍有差异'])]
    return dict(profile=ledger.display(store,profile),period_start=period_start,period_end=period_end,stages=stages,counts={k:sum(o['kind']==k for o in objects) for k in ledger.NAMES},overall='资料尚未齐备' if any(not s['ready'] for s in stages) else '本地资料链可核对',formal_submission_connected=False,identity_mode='verified' if access.verified else 'intranet_declared',policy=policy,notice='就绪卡按所选业务期间检查完整覆盖的资料目录及适用规则；完整网格、边界、规则及费用在各工具继续校验。正式外部申报未连接。',bid_validation=validate_bid(store,bid,access) if bid else None)


def verify_review(store,oid,access,actor,reason):
    ledger.permission(access,'reviewer');obj=ledger.get(store,oid,access,'review');p=obj['payload']
    if obj['state'] not in {'draft','checked','disputed'}:raise ValueError('当前复核记录不能重复验证')
    target=ledger.get(store,p['target_id'],access,profile_id=obj['profile_id'])
    comparison=ledger.get(store,p['comparison_id'],access,profile_id=obj['profile_id']) if p.get('comparison_id') else target
    if comparison['kind']!='reconciliation':raise ValueError('正式资料复核须选择实际保存的账单对账结果，不接受手填改善金额')
    from .operating_settlement import validate_current_inputs
    validate_current_inputs(store,ledger.get(store,comparison['payload']['calculation_id'],access,'calculation'),access)
    if ledger.get(store,comparison['payload']['bill_id'],access,'bill')['state']!='checked':raise ValueError('复核账单已撤回或修订，请重新对账')
    if target['kind']=='calculation' and comparison['payload']['calculation_id']!=target['record_id']:raise ValueError('对账记录不属于所复核的核算版本')
    if target['kind']=='reconciliation' and comparison['record_id']!=target['record_id']:raise ValueError('请选择目标对账本身作为事实依据')
    if target['kind'] not in {'calculation','reconciliation'}:raise ValueError('当前自动核验只支持分项核算与账单对账；其他根因请保留人工证据待核')
    c=comparison['payload'];result=dict(kind='bill_reconciliation',matched=c['matched'],can_close=c['can_close'],difference_count=sum(x['status'] not in {'matched','not_applicable'} for x in c['components']),comparison_name=comparison['name'],notice='只证明所选资料和对账差异的核验结果，不自动证明策略收益提升、因果诊断或训练标签资格。')
    with store.db:ledger.event(store,oid,'verified' if c['matched'] else 'disputed',access,actor,reason,verification=result)
    return result
