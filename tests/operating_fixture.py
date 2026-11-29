"""Explicit synthetic operating fixtures for isolated test databases only."""
import base64,csv,io
from datetime import datetime,timedelta
from cecep_console import operating_imports as imports
from cecep_console.storage import encoded


def exercise(client,model,input_rows,day):
    n=0;actor='技术验收（隔离合成样件）';reason='仅在隔离库验算，不是真实场站、交易、权益或账单';records={}
    def key():
        nonlocal n;n+=1;return 'isolated-chain-'+str(n)
    def api(path,body=None):
        response=client.get(path) if body is None else client.post(path,json=body)
        if response.status_code!=200:raise AssertionError(path+': '+response.text[:1400])
        return response.json()
    def command(action,record_id=None,**args):return api('/api/v1/operations/commands',dict(action=action,record_id=record_id,actor=actor,reason=reason,key=key(),confirmed=True,**args))
    def put(kind,metadata,rows=None):
        metadata=dict(source_ref='synthetic://isolated-original/'+key(),**metadata)
        if kind!='profile':metadata={**dict(period_start=day,period_end=day),**metadata}
        body=dict(kind=kind,profile_id=None if kind=='profile' else records['profile'],source_kind='synthetic',metadata=metadata,actor=actor,reason=reason,key=key())
        if rows is not None:
            columns=imports.columns(kind,model if kind=='model_input' else None);buffer=io.StringIO();writer=csv.writer(buffer);writer.writerow(columns)
            for row in rows:
                values=[]
                for label,k in columns.items():
                    v=row['features'][model['payload']['policy']['features'].index(k)] if kind=='model_input' and k not in {'start','end'} else row.get(k)
                    if kind=='bill' and k=='component':v={v:k for k,v in imports.COMPONENT_LABELS.items()}[v]
                    values.append('' if v is None else v)
                writer.writerow(values)
            body.update(filename=kind+'.csv',content_base64=base64.b64encode(buffer.getvalue().encode()).decode())
        preview=api('/api/v1/operations/preview',body)
        if not preview['valid']:raise AssertionError(preview)
        body.update(preview_hash=preview['preview_hash'],confirmed=True);saved=api('/api/v1/operations/imports',body)
        # A repeat of the same imported request must not duplicate a trade or amount.
        assert api('/api/v1/operations/imports',body)['id']==saved['id']
        return saved['id']
    def checked(kind,payload,rows=None):
        oid=put(kind,payload,rows);command('check',oid);return oid
    doc=api('/api/v1/knowledge/documents',dict(title='明确合成的业务接口验算说明',filename='synthetic-operating.txt',content_base64=base64.b64encode('本文件仅为隔离软件验算。小时现货采用日前基准和实时差量，普通合约采用独立参考价差，边界和精度均为合成测试设定，不能作为浙江正式政策。'.encode()).decode(),issuer='隔离测试',document_number='SYNTHETIC-ONLY',source_url='',published_at='2024-01-01T00:00:00Z',effective_from='2024-01-01',region='浙江',market='全部',scope='*',authority='unverified',environment='synthetic',visibility='internal',actor=actor,reason=reason,key=key()))
    for action in ['submit','approve','publish']:doc=api('/api/v1/knowledge/publication-commands',dict(version_id=doc['version']['id'],action=action,actor=actor,reason=reason,key=key(),confirmed=True))
    clause=doc['clauses'][0]['id']
    records['profile']=checked('profile',dict(name='隔离合成业务场景，非实际场站',station='明确合成资产',market_subject='合成主体',dispatch_unit='合成调度单元',price_node='合成节点',meter_point='合成计量点',measurement_boundary='合成上网边界',capacity_mw='100000',available_capacity_mw='100000',participation='bidder',day_ahead_settlement='yes',effective_from='2024-01-01',effective_to='2030-12-31',qualification_basis='明确合成场景，不具备任何实际资格'))
    def rule(tool,params,input,expected):
        oid=put('rule',dict(name='合成接口算例 · '+tool,period_start='2024-01-01',period_end='2030-12-31',region='浙江',market='通用',subject_type='光伏',tool=tool,clause_ids=[clause],parameters=params,applicability_basis='明确合成接口测试',exceptions='只用于本隔离库',example_source='explicit_test',example_input=input,expected=expected))
        assert command('test_rule',oid)['passed'];command('check',oid);command('approve',oid);return oid
    forecast_rule=rule('forecast_contract_v1',dict(interval_minutes=15,point_count=96,unit='MW'),dict(intervals=96,interval_minutes=15,unit='MW'),dict(passed=True))
    bid_rule=rule('bid_constraints_v1',dict(min_price='-100',max_price='1000',max_segments=1,point_count=24,interval_minutes=60,price_order='nondecreasing',deadline_offset_days=-1,deadline_local='12:00'),dict(price='100',segments=1),dict(passed=True))
    precision=rule('rounding_v1',dict(quantity_places=3,price_places=3,amount_places=2,interval_minutes=60,rounding='ROUND_HALF_UP'),dict(quantity='10.1234',price='100.1234'),dict(amount='1013.55'))
    spot=rule('spot_energy_v1',dict(method='da_rt_difference'),dict(da_mwh='8',actual_mwh='10',da_price='100',rt_price='120'),dict(amount='1040'))
    contract_rule=rule('contract_difference_v1',dict(reference_type='合成独立参考价'),dict(quantity_mwh='8',energy_price='110',reference_price='100'),dict(amount='80'))
    start=datetime.fromisoformat(day+'T00:00:00+08:00')
    def hourly(**values):return [dict(start=(start+timedelta(hours=i)).isoformat(),end=(start+timedelta(hours=i+1)).isoformat(),**values) for i in range(24)]
    records['contract']=checked('contract',dict(name='明确合成普通电能成交',counterparty='合成对手方',product='energy',price_basis='energy_only',price_yuan_mwh='110',reference_price_type='合成独立参考价',node='合成节点',tax_basis='inclusive',confirmation_ref='synthetic-contract-confirmation'),hourly(quantity_mwh='8'))
    records['reference']=checked('reference',dict(name='合成独立参考价格',reference_type='合成独立参考价',node='合成节点',price_yuan_mwh='100',tax_basis='inclusive',finality='final'))
    records['right']=checked('right',dict(name='合成证书库存，非本次电能收入',right_type='certificate',unit='certificate',granted_quantity='100',used_quantity='10',eligibility_ref='synthetic-certificate-only'))
    records['reservation']=checked('reservation',dict(name='合成证书在途',right_id=records['right'],quantity='20',purpose='合成证书交割待确认'))
    records['right_use']=checked('right_use',dict(name='合成证书部分履约',right_id=records['right'],reservation_id=records['reservation'],quantity='5',confirmation_ref='synthetic-certificate-delivery'))
    cutoff=(start-timedelta(days=1)).replace(hour=9).isoformat();known=(start-timedelta(days=1)).replace(hour=8).isoformat()
    records['input']=checked('model_input',dict(name='既有权重的隔离接口输入',model_id=model['id'],cutoff_at=cutoff,available_at=known,time_basis='provided_time',feature_basis='使用已选来源的既有特征构造；本次时点为明确合成验算假设，不证明历史真实到达时间'),input_rows)
    records['forecast']=command('infer',input_id=records['input'],rule_id=forecast_rule)['id']
    records['bid']=checked('bid',dict(name='明确合成报价，申报量与出清不同',forecast_id=records['forecast'],contract_ids=[records['contract']],reservation_ids=[],rule_ids=[bid_rule],offer_type='draft',contract_scope='bound',contract_basis='合成普通电能成交',rights_scope='none_confirmed',rights_basis='本合成电能报价不使用证书权益',assumption='9MWh为合成申报，后续8MWh出清是独立合成外部结果，不是本系统推演'),hourly(quantity_mwh='9',price_yuan_mwh='100',segment='1'))
    command('approve',records['bid'])
    records['export']=checked('submission',dict(name='合成文件准备，不代表真实发送',bid_id=records['bid'],channel='file_export'))
    export=client.get('/api/v1/operations/records/'+records['export']+'/export');assert export.status_code==200 and '未发送平台' in export.content.decode('utf-8-sig')
    submitted=(start-timedelta(days=1)).replace(hour=10).isoformat();received=(start-timedelta(days=1)).replace(hour=10,minute=2).isoformat()
    records['submission']=checked('submission',dict(name='明确合成的实际提交记录',bid_id=records['bid'],channel='platform_record',submitted_at=submitted,platform_ref='synthetic-platform-submission'))
    records['receipt']=checked('receipt',dict(name='明确合成平台封存回执',submission_id=records['submission'],result='sealed',platform_ref='synthetic-sealed-receipt',received_at=received,effective_submission=True,message='明确合成，平台假设采用本测试版本，无任何网络提交'))
    records['da']=checked('clearing',dict(name='合成日前出清，非官方实际发布',stage='day_ahead',node='合成节点',price_type='合成日前价',result_ref='synthetic-da-result',submission_id=records['submission'],finality='final',tax_basis='inclusive'),hourly(quantity_mwh='8',price_yuan_mwh='100'))
    records['rt']=checked('clearing',dict(name='合成实时出清',stage='real_time',node='合成节点',price_type='合成实时价',result_ref='synthetic-rt-result',finality='final',tax_basis='inclusive'),hourly(quantity_mwh='10',price_yuan_mwh='120'))
    records['meter']=checked('meter',dict(name='合成独立结算计量',meter_point='合成计量点',boundary='合成上网边界',multiplier='1',loss_factor='1',values_basis='settlement_energy',energy_direction='export',finality='final'),hourly(export_mwh='10',import_mwh='0'))
    scopes={k:'not_applicable' for k in imports.COMPONENT_LABELS.values()};scopes.update(spot_energy='applicable',contract_difference='applicable')
    calculation=dict(profile_id=records['profile'],period_start=day,period_end=day,data_ids=[records[k] for k in ['contract','reference','da','rt','meter']],rule_ids=[precision,spot,contract_rule],scopes=scopes,scope_basis={k:'本隔离情景已明确，不是实际业务适用判断' for k in scopes},tax_basis='inclusive')
    records['calculation']=command('calculate',calculation=calculation)['id']
    c=api('/api/v1/operations/records/'+records['calculation'])['payload'];assert c['complete'] and c['total_yuan']=='26880.00'
    records['bill']=checked('bill',dict(name='合成独立原始账单',bill_ref='synthetic-bill-reference',meter_id=records['meter'],tax_basis='inclusive',finality='final'),[dict(line_ref='spot-a',component='spot_energy',amount_yuan='12000',origin_period=day[:7],source_component_name='合成现货一'),dict(line_ref='spot-b',component='spot_energy',amount_yuan='12960',origin_period=day[:7],source_component_name='合成现货二'),dict(line_ref='contract',component='contract_difference',amount_yuan='1920',origin_period=day[:7],source_component_name='合成合同差价')])
    records['reconciliation']=command('reconcile',calculation_id=records['calculation'],bill_id=records['bill'])['id']
    r=api('/api/v1/operations/records/'+records['reconciliation'])['payload'];assert r['matched'] and r['can_close']
    records['review']=put('review',dict(name='合成对账问题核验',target_id=records['calculation'],category='settlement',evidence='已从独立合成计量及出清逐项计算，与独立手算账单比较；不证明实际收益',comparison_id=records['reconciliation']))
    verification=command('verify_review',records['review']);assert verification['matched']
    command('close',records['reconciliation'])
    balance=api('/api/v1/operations/records/'+records['right'])['balance'];assert balance['available']=='70' and balance['in_transit']=='15'
    records['task']=command('start_workflow',workflow=dict(profile_id=records['profile'],task_type='calculate_and_reconcile',period_start=day,period_end=day,calculation=calculation,bill_id=records['bill']))['id']
    return dict(records=records,expected_total='26880.00',calculation=c,verification=verification,balance=balance,forecast=api('/api/v1/operations/records/'+records['forecast'])['payload'],notice='除传入的现有模型权重/模型特征外，所有经营身份、规则、交易、出清、计量、权益及账单均为明确合成的隔离软件样件。')
