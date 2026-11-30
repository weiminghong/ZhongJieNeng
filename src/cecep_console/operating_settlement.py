"""Version-frozen multi-component estimates and independent bill reconciliation."""
from datetime import date,datetime,timedelta
from decimal import Decimal
import calendar,json
from pydantic import Field,model_validator
from .operating_types import Typed
from .operating_workflow import COMPONENTS,profile_gaps
from . import operating_store as ledger,operating_rules as tools
from .storage import digest,encoded
from .serving import now

D=Decimal
class Calculate(Typed):
    profile_id: str
    period_start: date
    period_end: date
    data_ids: list[str]=Field(default_factory=list,max_length=300)
    rule_ids: list[str]=Field(default_factory=list,max_length=30)
    scopes: dict[str,str]
    scope_basis: dict[str,str]
    tax_basis: str
    @model_validator(mode='after')
    def scope(self):
        if self.period_end<self.period_start:raise ValueError('核算期间结束不能早于开始')
        if set(self.scopes)!=set(COMPONENTS) or set(self.scopes.values())-{'applicable','not_applicable','unknown'}:raise ValueError('须逐项声明七个分项为适用、不适用或待核')
        if self.tax_basis not in {'inclusive','exclusive'}:raise ValueError('须明确核算价款含税或不含税')
        for k,v in self.scopes.items():
            if v=='not_applicable' and not self.scope_basis.get(k,'').strip():raise ValueError('不适用分项须有确认依据，不能以未导入资料代替')
        if len(set(self.data_ids))!=len(self.data_ids) or len(set(self.rule_ids))!=len(self.rule_ids):raise ValueError('同一输入不能重复计入核算')
        return self


def _bounds(start,end):
    return (datetime.fromisoformat(start+'T00:00:00+08:00').astimezone(timedelta_timezone()).isoformat(timespec='microseconds').replace('+00:00','Z'),datetime.fromisoformat((date.fromisoformat(end)+timedelta(days=1)).isoformat()+'T00:00:00+08:00').astimezone(timedelta_timezone()).isoformat(timespec='microseconds').replace('+00:00','Z'))
def timedelta_timezone():
    from datetime import timezone
    return timezone.utc

def _rows(objs,start,end,kind):
    low,high=_bounds(start,end);result={};owners={}
    for obj in objs:
        for row in obj['payload'].get('rows',[]):
            a,b=row.get('start'),row.get('end')
            if not a or b<=low or a>=high:continue
            if a<low or b>high:raise ValueError('原生时段跨核算边界，缺少获准的分配依据，不自动摊分')
            key=(a,b)
            if key in result:raise ValueError('所选'+kind+'批次时段重叠或混选了修订版本')
            result[key]=row;owners[key]=obj
    ordered=sorted(result)
    for a,b in zip(ordered,ordered[1:]):
        if b[0]<a[1]:raise ValueError('所选'+kind+'批次存在交叉重叠')
    return result,owners

def _full(rows,start,end):
    low,high=_bounds(start,end);keys=sorted(rows)
    return bool(keys) and keys[0][0]==low and keys[-1][1]==high and all(a[1]==b[0] for a,b in zip(keys,keys[1:]))

def compute(store,b,access):
    p=b.model_dump(mode='json');profile=ledger.get(store,b.profile_id,access,'profile');base=profile_gaps(profile,p['period_start'],store)
    if not profile['payload']['effective_from']<=p['period_end']<=(profile['payload'].get('effective_to') or '9999-12-31'):base.append('画像有效期不覆盖完整核算期间')
    facts=[]
    for oid in p['data_ids']:
        obj=ledger.get(store,oid,access,profile_id=b.profile_id)
        if obj['source_kind']!=profile['source_kind']:raise ValueError('核算数据用途与画像不一致')
        if obj['kind'] not in {'contract','right','right_use','clearing','meter','reference','assessment','receipt','submission'}:raise ValueError('所选记录不是可用于核算的独立业务事实')
        if obj['state']!='checked':base.append(obj['name']+'未核验或已经失效')
        if obj['payload'].get('available_at') and obj['payload']['available_at']>now():base.append(obj['name']+'尚未到声明可用时点')
        facts.append(obj)
    selected=[]
    for oid in p['rule_ids']:
        try:
            rule=tools.usable(store,oid,profile,p['period_start'],access,period_end=p['period_end'])
            if rule['payload']['period_end']<p['period_end']:raise ValueError('规则有效期不能覆盖全部核算区间')
            selected.append(rule)
        except (ValueError,PermissionError) as e:base.append(str(e))
    def items(k):return [o for o in facts if o['kind']==k]
    def rule(tool):
        found=[o for o in selected if o['payload']['tool']==tool]
        if len(found)!=1:raise ValueError('缺少唯一审核启用的'+tools.TOOL_NAMES[tool]+'规则')
        return found[0]['payload']
    rounding=None
    try:rounding=rule('rounding_v1')['parameters']
    except ValueError as e:base.append(str(e))
    def q(v):return tools.quantize(v,rounding['quantity_places'])
    def price(v):return tools.quantize(v,rounding['price_places'])
    def money(v):return tools.quantize(v,rounding['amount_places'])
    meters,meter_owners=_rows(items('meter'),p['period_start'],p['period_end'],'计量')
    meter_values={}
    for key,row in meters.items():
        obj=meter_owners[key];m=obj['payload']
        if m['meter_point']!=profile['payload']['meter_point'] or m['boundary']!=profile['payload']['measurement_boundary']:base.append('计量点或边界与画像不一致')
        value=D(row['export_mwh'])-(D(row['import_mwh']) if m['energy_direction']=='net_export' else D(0))
        meter_values[key]=value*D(m['multiplier'])*D(m['loss_factor'])
    for obj in facts:
        z=obj['payload']
        if z.get('tax_basis') and z['tax_basis']!=p['tax_basis']:base.append('所选资料含税口径不一致')
        if obj['kind'] in {'clearing','contract','reference'} and z.get('node')!=profile['payload']['price_node']:base.append('价格/合约节点与画像不一致，需先提供合法映射')
    final=all(o['payload'].get('finality','final')=='final' for o in facts)
    full_meter=_full(meters,p['period_start'],p['period_end'])
    results=[];mechanism_quantity=None;all_traces=[];independent=True
    def reference(kind,key=None):
        candidates=[]
        for obj in items('reference'):
            r=obj['payload']
            if r['reference_type']!=kind:continue
            if not r['period_start']<=p['period_start']<=p['period_end']<=r['period_end']:continue
            if key and r.get('rows'):
                vals=[x['price_yuan_mwh'] for x in r['rows'] if (x['start'],x['end'])==key]
                if len(vals)==1:candidates.append(vals[0])
            elif r.get('price_yuan_mwh') is not None:candidates.append(r['price_yuan_mwh'])
        if len(candidates)!=1:raise ValueError('缺少唯一对应期间和口径的参考价：'+kind)
        return D(candidates[0])
    def apply(name,fn):
        nonlocal independent
        scope=p['scopes'][name];res=dict(component=name,name=COMPONENTS[name],scope=scope,scope_basis=p['scope_basis'].get(name,''),status='blocked',amount_yuan=None,missing=[],warnings=[],trace=[])
        if scope=='unknown':res['missing']=['适用性尚未核对']
        elif scope=='not_applicable':res.update(status='not_applicable',missing=[])
        elif base:res['missing']=list(dict.fromkeys(base))
        else:
            try:
                amount,trace,notes,indep=fn();res.update(status='ready',amount_yuan=str(money(amount)),trace=trace,warnings=notes);independent=independent and indep
            except (ValueError,KeyError) as e:res['missing']=[str(e)]
        results.append(res)
    def mechanism():
        nonlocal mechanism_quantity
        r=rule('mechanism_monthly_v1');start=date.fromisoformat(p['period_start']);end=date.fromisoformat(p['period_end'])
        if start.day!=1 or start.year!=end.year or start.month!=end.month or end.day!=calendar.monthrange(start.year,start.month)[1]:raise ValueError('机制差价按完整月度核算；不能将某日或缺口电量当整月')
        if not full_meter:raise ValueError('机制差价缺少完整月度计量')
        rights=[o for o in items('right') if o['payload']['right_type']=='mechanism']
        if len(rights)!=1:raise ValueError('缺少唯一真实机制资格及年度余额')
        z=rights[0]['payload']
        if r['parameters'].get('official_precision') and not z.get('annual_limit_basis'):
            raise ValueError('存量年度上限在方案第5页与细则第12—13页存在表述差异，须提供本项目已核准年度限额依据；不能擅自选择公式')
        if not z['period_start']<=p['period_start']<=p['period_end']<=z['period_end']:raise ValueError('机制资格有效期未覆盖本期')
        needed=['mechanism_price','mechanism_ratio','annual_limit_mwh','prior_settled_mwh']
        if any(z.get(k) is None for k in needed):raise ValueError('机制价、比例、年度限额或前期已结算额缺失；不套默认值')
        actual=q(sum(meter_values.values(),D(0)));ref=price(reference(r['parameters']['reference_type']))
        if actual<0:raise ValueError('月度机制上网电量为负，须先核验计量及适用口径')
        output=tools.evaluate('mechanism_monthly_v1',r['parameters'],dict(actual_export_mwh=actual,ratio=z['mechanism_ratio'],mechanism_price=price(z['mechanism_price']),market_reference=ref,annual_limit_mwh=z['annual_limit_mwh'],prior_settled_mwh=z['prior_settled_mwh']))
        mechanism_quantity=D(output['quantity'])
        return D(output['amount']),[dict(method='机制电量按比例及年度剩余额核验后乘机制与官方参考价差',actual_mwh=str(actual),mechanism_mwh=str(mechanism_quantity),reference_price=str(ref),mechanism_price=str(price(z['mechanism_price'])))],[],True
    apply('mechanism_difference',mechanism)
    def spot():
        r=rule('spot_energy_v1');method=r['parameters']['method'];traces=[]
        if not full_meter:raise ValueError('现货分项缺少完整计量区间，不能以功率预测代替')
        if method=='monthly_reference':
            if profile['payload']['participation']!='price_taker' or profile['payload']['day_ahead_settlement']!='no':raise ValueError('月度参考价路径与画像参与方式不匹配')
            start=date.fromisoformat(p['period_start']);end=date.fromisoformat(p['period_end'])
            if start.day!=1 or start.month!=end.month or start.year!=end.year or end.day!=calendar.monthrange(start.year,start.month)[1]:raise ValueError('月度参考价核算需要完整自然月')
            actual=q(sum(meter_values.values(),D(0)));ref=price(reference(r['parameters']['reference_type']))
            return actual*ref,[dict(actual_mwh=str(actual),price=str(ref),method='实际月度计量乘已核准参考价')],[],True
        da,_=_rows([o for o in items('clearing') if o['payload']['stage']=='day_ahead'],p['period_start'],p['period_end'],'日前出清')
        rt,_=_rows([o for o in items('clearing') if o['payload']['stage']=='real_time'],p['period_start'],p['period_end'],'实时出清')
        if set(meters)!=set(rt):raise ValueError('实时出清价格和计量网格/覆盖不一致，不自动插值补齐')
        if method=='da_rt_difference':
            if profile['payload']['day_ahead_settlement']!='yes':raise ValueError('尚未明确本期参与日前结算')
            if set(meters)!=set(da):raise ValueError('缺少与计量逐段一致的正式日前出清，不以申报量代替')
        elif profile['payload']['day_ahead_settlement']!='no':raise ValueError('实时单独结算路径与画像不一致')
        total=D(0)
        for key,actual in sorted(meter_values.items()):
            minutes=(datetime.fromisoformat(key[1].replace('Z','+00:00'))-datetime.fromisoformat(key[0].replace('Z','+00:00'))).total_seconds()/60
            if minutes!=rounding['interval_minutes']:raise ValueError('计量与精度规则的结算时间粒度不一致')
            d=da.get(key,{});quantity=q(d.get('quantity_mwh',0)) if method=='da_rt_difference' else D(0);dp=price(d.get('price_yuan_mwh',0)) if method=='da_rt_difference' else D(0);a=q(actual);rp=price(rt[key]['price_yuan_mwh'])
            value=money(a*rp if method=='real_time_only' else quantity*dp+(a-quantity)*rp);total+=value
            traces.append(dict(start=key[0],end=key[1],day_ahead_mwh=str(quantity),actual_mwh=str(a),day_ahead_price=str(dp),real_time_price=str(rp),amount=str(value)))
        return total,traces,[],True
    apply('spot_energy',spot)
    def contract():
        r=rule('contract_difference_v1');contracts=items('contract');total=D(0);traces=[]
        if not contracts:raise ValueError('缺少真实合同成交与分解曲线')
        if p['scopes']['mechanism_difference']!='not_applicable':raise ValueError('同时适用或未核机制权益时，缺少已核准电量互斥分配工具；合同分项不重复试算')
        for obj in contracts:
            z=obj['payload']
            if z['reference_price_type']!=r['parameters']['reference_type']:raise ValueError('合约参考价类型与规则不一致')
            rows,_=_rows([obj],p['period_start'],p['period_end'],'合同分解')
            if not _full(rows,p['period_start'],p['period_end']):raise ValueError('合同交割曲线未覆盖完整核算期间')
            energy=D(z['price_yuan_mwh'])-(D(z['environment_price_yuan_mwh']) if z['price_basis']=='overall_and_environment' else D(0))
            for key,row in sorted(rows.items()):
                ref=price(reference(z['reference_price_type'],key));quantity=q(row['quantity_mwh']);value=money(quantity*(price(energy)-ref));total+=value
                if row.get('reference_price') is not None and price(row['reference_price'])!=ref:raise ValueError('合约文件内参考价与独立参考价格记录不一致')
                traces.append(dict(contract=obj['name'],start=key[0],end=key[1],quantity=str(quantity),energy_price=str(price(energy)),reference_price=str(ref),amount=str(value)))
        return total,traces,[],True
    apply('contract_difference',contract)
    def green():
        r=rule('green_value_v1')
        a=date.fromisoformat(p['period_start']);z=date.fromisoformat(p['period_end'])
        if a.day!=1 or a.year!=z.year or a.month!=z.month or z.day!=calendar.monthrange(a.year,a.month)[1]:raise ValueError('本工具三者取小规则仅核准完整自然月，日内估算不能冒充本期权益结算')
        if not full_meter:raise ValueError('绿色权益分项缺少完整计量期间')
        if p['scopes']['mechanism_difference']=='unknown' or p['scopes']['mechanism_difference']=='applicable' and mechanism_quantity is None:raise ValueError('机制电量未确认，不能重复分配绿色权益')
        contracts=[o for o in items('contract') if o['payload']['product']=='green'];uses=items('right_use');total=D(0);trace=[]
        if not contracts:raise ValueError('缺少真实绿电合同和环境价值')
        if len(contracts)>1:raise ValueError('多份绿电合同争用上网权益时，缺少已核准的分配顺序与工具；不按页面选择顺序分配')
        remaining=q(sum(meter_values.values(),D(0)))-(mechanism_quantity or D(0));allocated=D(0)
        for c in contracts:
            matching=[u for u in uses if u['payload']['contract_id']==c['record_id']]
            if len(matching)!=1:raise ValueError('缺少唯一该合同本期绿色权益履约分配记录')
            u=matching[0]['payload'];right=next((o for o in items('right') if o['record_id']==u['right_id']),None)
            if right is None or right['payload']['right_type']!='green_energy' or right['payload']['unit']!='MWh':raise ValueError('缺少对应已核对的绿电能源权益余额；证书数量不能直接当MWh')
            if u['period_start']!=p['period_start'] or u['period_end']!=p['period_end'] or u['buyer_consumption_mwh'] is None:raise ValueError('履约期间或买方实际用电量缺失')
            rows,_=_rows([c],p['period_start'],p['period_end'],'绿电合同')
            quantity=q(sum((D(x['quantity_mwh']) for x in rows.values()),D(0)))
            output=tools.evaluate('green_value_v1',r['parameters'],dict(contract_mwh=quantity,remaining_export_mwh=max(D(0),remaining-allocated),buyer_consumption_mwh=u['buyer_consumption_mwh'],environment_price=price(c['payload']['environment_price_yuan_mwh'])))
            green_quantity=D(output['quantity'])
            if q(u['quantity'])!=green_quantity:raise ValueError('正式履约分配量与所选三者取小口径不一致，须复核而非自动改写')
            if D(right['payload']['used_quantity'])+green_quantity>D(right['payload']['granted_quantity']):raise ValueError('绿色权益余额不足')
            allocated+=green_quantity;value=money(D(output['amount']));total+=value;trace.append(dict(contract=c['name'],quantity=str(green_quantity),amount=str(value),method='按合同、扣除机制后的上网量和买方实际用量核验权益'))
        return total,trace,[],True
    apply('green_value',green)
    for comp in ['deviation_recovery','allocation','other_fee']:
        def fee(comp=comp):
            rs=[o for o in selected if o['payload']['tool']=='assessed_fee_v1' and o['payload']['parameters']['component']==comp]
            if len(rs)!=1:raise ValueError('缺少对应费用依据勾稽规则')
            inputs=[o for o in items('assessment') if o['payload']['component']==comp and o['payload']['period_start']==p['period_start'] and o['payload']['period_end']==p['period_end']]
            if not inputs:raise ValueError('缺少独立官方费用依据；不套用线性研究罚款')
            if any(o['payload'].get('rule_id') and o['payload']['rule_id']!=rs[0]['record_id'] for o in inputs):raise ValueError('费用原件所绑定规则与本次选择不一致，须明确核对版本')
            return sum((D(o['payload']['amount_yuan']) for o in inputs),D(0)),[dict(source=o['name'],amount=o['payload']['amount_yuan']) for o in inputs],['仅核对独立发布费用金额；本地费用公式尚未独立复算，不能冒称已验证政策计算'],False
        apply(comp,fee)
    ready=all(r['status'] in {'ready','not_applicable'} for r in results) and any(r['status']=='ready' for r in results)
    subtotal=sum((D(r['amount_yuan']) for r in results if r['amount_yuan'] is not None),D(0))
    clauses=list(dict.fromkeys(cid for r in selected for cid in r['payload']['clause_ids']))
    from .policy_verification import phase_bindings
    return dict(policy_evidence=phase_bindings(store,profile,p['period_start'],p['period_end'],access,'核算'),name=p['period_start']+'至'+p['period_end']+' · 分项核算',profile_id=b.profile_id,period_start=p['period_start'],period_end=p['period_end'],tax_basis=p['tax_basis'],scopes=p['scopes'],scope_basis=p['scope_basis'],data_ids=p['data_ids'],rule_ids=p['rule_ids'],clause_ids=clauses,components=results,available_subtotal=str(subtotal) if any(r['amount_yuan'] is not None for r in results) else None,total_yuan=str(subtotal) if ready else None,complete=ready,final_inputs=final,independently_calculated=ready and independent,contains_external_assessments=not independent,source_kind=profile['source_kind'],input_versions=[dict(id=o['record_id'],name=o['name'],kind=o['kind'],state=o['state'],payload_hash=digest(o['payload'])) for o in facts],rule_snapshots=[r['payload'] for r in selected],profile_snapshot=profile['payload'],notice='完整暂算仍须对照独立官方账单；缺失、不适用和零值分别保存。原资料、规则和历史核算不被修订覆盖。')


def calculate(store,body,access,actor,reason,key):
    ledger.permission(access,'editor',ledger.profile_root(store,body.profile_id));fingerprint=digest(dict(action='calculate',body=body.model_dump(mode='json'),actor=actor,reason=reason,principal=access.principal))
    store.db.execute('BEGIN IMMEDIATE')
    try:
        prior=store.db.execute('SELECT * FROM op_request WHERE request_key=?',(key,)).fetchone()
        if prior:
            if prior['request_hash']!=fingerprint:raise ValueError('提交标记已用于另一业务请求')
            result=json.loads(prior['response_json']);ledger.get(store,result['id'],access);store.db.rollback();return result
        payload=compute(store,body,access);profile=ledger.get(store,body.profile_id,access,'profile');oid=ledger.add(store,'calculation',payload,body.profile_id,profile['source_kind'],access,actor,reason,state='completed')
        for target in body.data_ids+body.rule_ids:store.db.execute('INSERT INTO op_link VALUES(?,?,?)',(oid,target,'calculation_input'))
        result=dict(id=oid,name=payload['name'],state='completed');store.db.execute('INSERT INTO op_request VALUES(?,?,?,?,?)',(key,fingerprint,access.principal,encoded(result),now()));store.db.commit()
    except Exception:store.db.rollback();raise
    return result


def validate_current_inputs(store,calculation,access):
    """Old snapshots stay readable; new review/closing must recheck revoked inputs."""
    p=calculation['payload']
    profile=ledger.get(store,calculation['profile_version_id'] or calculation['profile_id'],access,'profile')
    gaps=profile_gaps(profile,p['period_start'],store)+profile_gaps(profile,p['period_end'],store)
    for oid in p['data_ids']:
        if ledger.get(store,oid,access)['state']!='checked':gaps.append('核算来源已撤回或修订，请重新核算对账')
    for oid in p['rule_ids']:
        try:tools.usable(store,oid,profile,p['period_start'],access,period_end=p['period_end'])
        except (ValueError,PermissionError) as exc:gaps.append(str(exc))
    if gaps:raise ValueError('本次核验依据已失效或待核：'+'；'.join(dict.fromkeys(gaps)))


def reconcile(store,calculation_id,bill_id,access,actor,reason,key):
    ledger.permission(access,'editor');calc=ledger.get(store,calculation_id,access,'calculation');bill=ledger.get(store,bill_id,access,'bill',calc['profile_id']);c,b=calc['payload'],bill['payload']
    validate_current_inputs(store,calc,access)
    if b.get('meter_id') and b['meter_id'] not in c['data_ids']:raise ValueError('账单绑定的计量版本不属于所选核算')
    if bill['state']!='checked':raise ValueError('官方账单须先核对来源和版本')
    if calc['source_kind']!=bill['source_kind'] or any(c[k]!=b[k] for k in ['period_start','period_end','tax_basis']):raise ValueError('账单与核算的用途、期间或税价口径不一致')
    fingerprint=digest(dict(action='reconcile',calc=calculation_id,bill=bill_id,actor=actor,reason=reason,principal=access.principal))
    store.db.execute('BEGIN IMMEDIATE')
    try:
        prior=store.db.execute('SELECT * FROM op_request WHERE request_key=?',(key,)).fetchone()
        if prior:
            if prior['request_hash']!=fingerprint:raise ValueError('提交标记已经绑定其他对账')
            result=json.loads(prior['response_json']);ledger.get(store,result['id'],access);store.db.rollback();return result
        results=[];source_shared=False;bill_hash=None
        if bill['original_id']:bill_hash=store.db.execute('SELECT sha256 FROM op_original WHERE original_id=?',(bill['original_id'],)).fetchone()[0]
        for oid in c['data_ids']:
            source=ledger.get(store,oid,access)
            if source['payload'].get('source_ref')==b.get('source_ref'):source_shared=True
            if source['original_id'] and bill_hash==store.db.execute('SELECT sha256 FROM op_original WHERE original_id=?',(source['original_id'],)).fetchone()[0]:source_shared=True
        invoice={}
        for row in b['rows']:invoice.setdefault(row['component'],[]).append(row)
        for line in c['components']:
            bill_lines=invoice.get(line['component'],[]);row=bill_lines[0] if bill_lines else None;actual=sum((D(x['amount_yuan']) for x in bill_lines),D(0)) if bill_lines else None;expected=D(line['amount_yuan']) if line['amount_yuan'] is not None else (D(0) if line['status']=='not_applicable' else None)
            status='matched' if actual is not None and expected is not None and actual==expected else 'not_applicable' if row is None and line['status']=='not_applicable' else 'missing' if actual is None or expected is None else 'difference'
            if any(x['origin_period']!=b['period_start'][:7] for x in bill_lines):status='cross_period'
            results.append(dict(component=line['component'],name=line['name'],status=status,calculated=str(expected) if expected is not None else None,billed=str(actual) if actual is not None else None,delta=str(actual-expected) if actual is not None and expected is not None else None,line_ref=row['line_ref'] if row else None,origin_period=row['origin_period'] if row else None,bill_lines=bill_lines))
        matched=all(r['status'] in {'matched','not_applicable'} for r in results)
        can_close=matched and c['complete'] and c['final_inputs'] and b['finality']=='final' and c['independently_calculated'] and not source_shared
        payload=dict(name=b['name']+' · 对账',period_start=b['period_start'],period_end=b['period_end'],calculation_id=calculation_id,bill_id=bill_id,components=results,matched=matched,can_close=can_close,shared_original=source_shared,clause_ids=c['clause_ids'],notice='匹配不代表来源已独立核准。缺项、临时数据、跨期调整、同源比对或未独立复算的费用不能自动关账。正式外部财务系统未连接。')
        oid=ledger.add(store,'reconciliation',payload,calc['profile_version_id'] or calc['profile_id'],calc['source_kind'],access,actor,reason,state='completed')
        for target in [calculation_id,bill_id]:store.db.execute('INSERT INTO op_link VALUES(?,?,?)',(oid,target,'reconciliation_input'))
        result=dict(id=oid,name=payload['name'],state='completed');store.db.execute('INSERT INTO op_request VALUES(?,?,?,?,?)',(key,fingerprint,access.principal,encoded(result),now()));store.db.commit()
    except Exception:store.db.rollback();raise
    return result
