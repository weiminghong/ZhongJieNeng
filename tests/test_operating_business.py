"""Isolated synthetic hand calculations. Never inserts artificial trades into GB10."""
import base64,copy,csv,io,json,os,tempfile,unittest
from pathlib import Path
from datetime import datetime,timedelta,timezone
from unittest.mock import patch
from fastapi.testclient import TestClient
from cecep_console.storage import Store
from cecep_console import knowledge_core as kb,operating_store as op,operating_rules as rules,operating_settlement as calc,operating_imports as imports
from cecep_console.operating_settlement import Calculate
from cecep_console.api import create_app

class OperatingTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.base=Path(self.tmp.name)
        self.env=patch.dict(os.environ,CECEP_DB_PATH=str(self.base/'db.sqlite3'),CECEP_KNOWLEDGE_ROOT=str(self.base/'knowledge'),CECEP_OPERATING_ROOT=str(self.base/'originals'),CECEP_KNOWLEDGE_ACCESS_JSON='',CECEP_KNOWLEDGE_EMBED_BACKEND='',CECEP_KNOWLEDGE_EMBED_MODEL='',CECEP_ML_WORKER='0',CECEP_AGENT_WORKER='0')
        self.env.start();self.s=Store();self.s.initialize();self.a=kb.Access();self.n=0
        meta=dict(title='明确合成算例条例',issuer='单元测试',document_number='SYNTHETIC',source_url='',published_at='2024-01-01T00:00:00Z',effective_from='2024-01-01',effective_to=None,region='浙江',market='全部',scope='*',authority='unverified',environment='synthetic',visibility='public')
        doc=kb.upload(self.s,meta,'synthetic.txt','这是明确合成的工具测试说明；非正式政策。'.encode(),'测试人','合成算例',self.key(),self.a)
        for action in ['submit','approve','publish']:doc=kb.publish(self.s,doc['version']['id'],action,'测试人','明确合成算例',self.key(),self.a,True)
        self.cid=doc['clauses'][0]['id']
        self.profile=self.save('profile',dict(name='合成业务验算场站',station='合成光伏',region='浙江',market_subject='合成主体',dispatch_unit='合成单元',price_node='合成节点',meter_point='合成表计',measurement_boundary='合成上网边界',capacity_mw='100',available_capacity_mw='80',participation='bidder',day_ahead_settlement='yes',effective_from='2024-01-01',effective_to='2030-12-31',qualification_basis='仅供隔离测试，不具备真实资格'))
        op.decide(self.s,self.profile,'check',self.a,'测试人','核对明确合成测试画像',True)
        self.day='2026-01-01';self.period=dict(period_start=self.day,period_end=self.day)
    def tearDown(self):self.s.close();self.env.stop();self.tmp.cleanup()
    def key(self):self.n+=1;return 'op-test-'+str(self.n)
    def save(self,kind,payload,check=False,parent=None):
        p=dict(source_ref='synthetic://independent-test-'+self.key(),**payload)
        if kind!='profile':p=dict(self.period if hasattr(self,'period') else {},**p)
        result=op.create(self.s,kind,p,None if kind=='profile' else self.profile,'synthetic',self.a,'测试人','独立合成算例',self.key(),parent_id=parent)
        if check:op.decide(self.s,result['id'],'check',self.a,'测试人','核对明确合成原始值',True)
        return result['id']
    def rule(self,tool,parameters,input,expected):
        oid=self.save('rule',dict(name='合成测试'+tool,period_start='2024-01-01',period_end='2030-12-31',region='浙江',market='通用',subject_type='光伏',tool=tool,clause_ids=[self.cid],parameters=parameters,applicability_basis='明确合成测试适用',exceptions='仅供隔离手算测试',example_source='explicit_test',example_input=input,expected=expected))
        result=rules.test_rule(self.s,oid,self.a,'测试人','对照独立手算预期');self.assertTrue(result['passed'],result)
        op.decide(self.s,oid,'check',self.a,'测试人','核对条款与样例',True);op.decide(self.s,oid,'approve',self.a,'测试人','仅启用合成测试规则',True);return oid
    def hourly(self,values):
        start=datetime.fromisoformat(self.day+'T00:00:00+08:00')
        return [dict(start=(start+timedelta(hours=i)).isoformat(),end=(start+timedelta(hours=i+1)).isoformat(),**values) for i in range(24)]
    def inputs(self):
        da=self.save('clearing',dict(name='合成日前出清',stage='day_ahead',node='合成节点',price_type='合成日前节点价',result_ref='synthetic-da',finality='final',tax_basis='inclusive',rows=self.hourly(dict(quantity_mwh='8',price_yuan_mwh='100'))),True)
        rt=self.save('clearing',dict(name='合成实时出清',stage='real_time',node='合成节点',price_type='合成实时节点价',result_ref='synthetic-rt',finality='final',tax_basis='inclusive',rows=self.hourly(dict(quantity_mwh='10',price_yuan_mwh='120'))),True)
        meter=self.save('meter',dict(name='合成结算计量',meter_point='合成表计',boundary='合成上网边界',multiplier='1',loss_factor='1',values_basis='settlement_energy',energy_direction='export',finality='final',rows=self.hourly(dict(export_mwh='10',import_mwh='0'))),True)
        contract=self.save('contract',dict(name='合成正式成交，仅测试',counterparty='合成对手方',product='energy',price_basis='energy_only',price_yuan_mwh='110',reference_price_type='合成合同参考价',node='合成节点',tax_basis='inclusive',confirmation_ref='synthetic-trade',rows=self.hourly(dict(quantity_mwh='8'))),True)
        ref=self.save('reference',dict(name='合成独立参考价格',reference_type='合成合同参考价',node='合成节点',price_yuan_mwh='100',tax_basis='inclusive',finality='final'),True)
        return [da,rt,meter,contract,ref]
    def rounding(self):return self.rule('rounding_v1',dict(quantity_places=3,price_places=3,amount_places=2,interval_minutes=60,rounding='ROUND_HALF_UP'),dict(quantity='10.1234',price='100.1234'),dict(amount='1013.55'))
    def body(self,ids,ruleids,**scopes):
        scope={k:'not_applicable' for k in calc.COMPONENTS};scope.update(scopes)
        return Calculate(profile_id=self.profile,**self.period,data_ids=ids,rule_ids=ruleids,scopes=scope,scope_basis={k:'明确合成情景无此项' for k in scope},tax_basis='inclusive')
    def test_independent_spot_contract_bill_and_append_only(self):
        ids=self.inputs();roundid=self.rounding();spot=self.rule('spot_energy_v1',dict(method='da_rt_difference'),dict(da_mwh='8',actual_mwh='10',da_price='100',rt_price='120'),dict(amount='1040'))
        contract=self.rule('contract_difference_v1',dict(reference_type='合成合同参考价'),dict(quantity_mwh='8',energy_price='110',reference_price='100'),dict(amount='80'))
        body=self.body(ids,[roundid,spot,contract],spot_energy='applicable',contract_difference='applicable')
        result=calc.calculate(self.s,body,self.a,'测试人','独立全日手算：24960+1920=26880',self.key());p=op.get(self.s,result['id'],self.a)['payload']
        self.assertEqual(p['total_yuan'],'26880.00');self.assertTrue(p['complete']);self.assertEqual(p['components'][1]['amount_yuan'],'24960.00')
        bill=self.save('bill',dict(name='合成独立账单',bill_ref='synthetic-bill',meter_id=ids[2],tax_basis='inclusive',finality='final',rows=[dict(line_ref='a',component='spot_energy',amount_yuan='24960',origin_period='2026-01'),dict(line_ref='b',component='contract_difference',amount_yuan='1920',origin_period='2026-01')]),True)
        reconciled=calc.reconcile(self.s,result['id'],bill,self.a,'测试人','核对独立合成账单',self.key());r=op.get(self.s,reconciled['id'],self.a)['payload'];self.assertTrue(r['matched']);self.assertTrue(r['can_close'])
        closed=op.decide(self.s,reconciled['id'],'close',self.a,'测试人','仅测试库归档',True);self.assertEqual(closed['state'],'closed')
        with self.assertRaises(Exception):self.s.db.execute("UPDATE op_record SET name='rewrite' WHERE record_id=?",(ids[0],))
        self.s.db.rollback();self.assertEqual(self.s.db.execute('PRAGMA foreign_key_check').fetchall(),[])

    def test_policy_readiness_is_read_only_and_one_rule_is_not_whole_chain(self):
        from cecep_console.policy_readiness import report
        from cecep_console.operating_workflow import readiness
        self.rounding()
        before=self.s.db.total_changes
        r=report(self.s,self.a,self.profile,self.day,self.day)
        self.assertTrue(next(c for c in r['coverage'] if c['tool']=='rounding_v1')['usable'])
        self.assertFalse(next(c for c in r['coverage'] if c['tool']=='spot_energy_v1')['usable'])
        state=readiness(self.s,self.profile,self.a,self.day,self.day)
        self.assertFalse(state['stages'][1]['ready'])
        self.assertTrue(next(m for m in r['materials'] if m['kind']=='bill')['count']==0)
        self.assertEqual(before,self.s.db.total_changes)
        with TestClient(create_app()) as c:
            response=c.get('/api/v1/operations/policy-readiness',params=dict(profile_id=self.profile,period_start=self.day,period_end=self.day))
            self.assertEqual(response.status_code,200,response.text)
            self.assertEqual(len(response.json()['coverage']),8)
            self.assertEqual(c.get('/api/v1/operations/policy-readiness',params=dict(period_start='2026-02-01',period_end='2026-01-01')).status_code,400)

    def test_official_mechanism_precision_and_negative_difference(self):
        params=dict(reference_type='explicit isolated test',official_precision=True)
        inputs=dict(actual_export_mwh='100',ratio='0.333349',mechanism_price='415.3',market_reference='300',annual_limit_mwh='1000',prior_settled_mwh='0')
        self.assertEqual(rules.evaluate('mechanism_monthly_v1',params,inputs),dict(quantity='33.33',amount='3842.949'))
        inputs.update(annual_limit_mwh='40',prior_settled_mwh='39',market_reference='500')
        self.assertEqual(rules.evaluate('mechanism_monthly_v1',params,inputs),dict(quantity='1',amount='-84.7'))

    def test_only_reviewed_shared_official_definition_binds_actual_profile(self):
        from cecep_console.policy_verification import record,catalog,phase_bindings,retrieval_conflicts
        meta=dict(title='隔离测试的官方来源声明夹具',issuer='仅限测试',document_number='TEST',source_url='https://example.gov.test/unit-fixture',published_at='2024-01-01T00:00:00Z',effective_from='2024-01-01',effective_to=None,region='浙江',market='全部',scope='*',authority='official',environment='research',visibility='internal')
        doc=kb.upload(self.s,meta,'fixture.txt','这是隔离测试的条款，不是真实政策。'.encode(),'测试人','接口夹具',self.key(),self.a)
        for action in ['submit','approve','publish']:doc=kb.publish(self.s,doc['version']['id'],action,'测试人','接口夹具',self.key(),self.a,True)
        cid=doc['clauses'][0]['id'];payload=dict(name='隔离测试共享规则',source_ref='explicit isolated unit fixture',period_start='2024-01-01',period_end='2030-12-31',region='浙江',market='绿电',subject_type='光伏',tool='green_value_v1',clause_ids=[cid],parameters=dict(period_basis='calendar_month',allocation='minimum_of_three'),applicability_basis='只验证隔离库规则绑定',exceptions='无真实业务效力',example_source='explicit_test',example_input=dict(contract_mwh='100',remaining_export_mwh='120',buyer_consumption_mwh='80',environment_price='5'),expected=dict(amount='400',quantity='80'))
        oid=op.create(self.s,'rule',payload,None,'public_reference',self.a,'测试人','接口夹具',self.key())['id']
        rules.test_rule(self.s,oid,self.a,'测试人','手算');op.decide(self.s,oid,'check',self.a,'测试人','手算',True);op.decide(self.s,oid,'approve',self.a,'测试人','手算',True)
        obj=op.get(self.s,oid,self.a)
        self.assertFalse(rules.shared_official(self.s,obj,'actual_declared',self.a))
        actual_payload=copy.deepcopy(op.get(self.s,self.profile,self.a)['payload']);actual_payload['name']='仅供隔离测试的实际资料声明'
        actual_profile=op.create(self.s,'profile',actual_payload,None,'actual_declared',self.a,'测试人','仅验证来源隔离约束',self.key())['id']
        with self.assertRaises(Exception),self.s.db:
            target=op.add(self.s,'calculation',dict(name='隔离关联测试'),actual_profile,'actual_declared',self.a,'测试人','不得引用未经核验定义')
            self.s.db.execute('INSERT INTO op_link VALUES(?,?,?)',(target,oid,'calculation_input'))
        record(self.s,doc['version']['id'],cid,'executable','明确隔离接口算例',['核算'],self.a,oid)
        self.assertTrue(rules.shared_official(self.s,obj,'actual_declared',self.a));self.assertFalse(rules.shared_official(self.s,obj,'synthetic',self.a))
        with self.s.db:
            target=op.add(self.s,'calculation',dict(name='隔离关联测试'),actual_profile,'actual_declared',self.a,'测试人','可引用已核验定义')
            self.s.db.execute('INSERT INTO op_link VALUES(?,?,?)',(target,oid,'calculation_input'))
        self.assertTrue(self.s.db.execute('SELECT 1 FROM op_link WHERE source_id=? AND target_id=?',(target,oid)).fetchone())
        r=catalog(self.s,self.a);self.assertEqual(r['total'],1);self.assertEqual(r['versions'][0]['source_url'],meta['source_url'])
        self.assertEqual(len(phase_bindings(self.s,dict(source_kind='actual_declared',payload=dict(region='浙江')),self.day,self.day,self.a,'核算')),1)
        with self.assertRaises(Exception):self.s.db.execute("DELETE FROM policy_clause_review")
        self.s.db.rollback()
        previous_cutoff=op.now()
        record(self.s,doc['version']['id'],cid,'conflict','发现新差异须撤销共享资格',['核算'],self.a)
        self.assertFalse(rules.shared_official(self.s,obj,'actual_declared',self.a))
        self.assertEqual(retrieval_conflicts(self.s,[cid],self.a,previous_cutoff),[])
        self.assertEqual(len(retrieval_conflicts(self.s,[cid],self.a)),1)

    def test_batch_preview_atomic_commit_and_internal_reference(self):
        meter=dict(kind='meter',profile_id=self.profile,source_kind='synthetic',key='local-meter',actor='测试人',reason='合成原件验收',metadata=dict(name='合成批次计量',source_ref='synthetic://batch-meter',**self.period,meter_point='合成表计',boundary='合成上网边界',multiplier='1',loss_factor='1',values_basis='settlement_energy',energy_direction='export',finality='final',rows=self.hourly(dict(export_mwh='10',import_mwh='0'))))
        bill=dict(kind='bill',profile_id=self.profile,source_kind='synthetic',key='local-bill',actor='测试人',reason='合成原件验收',metadata=dict(name='合成批次账单',source_ref='synthetic://batch-bill',**self.period,meter_id='batch:local-meter',bill_ref='synthetic-batch',tax_basis='inclusive',finality='final',rows=[dict(line_ref='a',component='spot_energy',amount_yuan='100',origin_period='2026-01')]))
        body=dict(items=[meter,bill],actor='测试人',reason='隔离合成批次验收',key=self.key());before=self.s.db.execute('SELECT count(*) FROM op_record').fetchone()[0]
        with TestClient(create_app()) as c:
            p=c.post('/api/v1/operations/batch-preview',json=body);self.assertEqual(p.status_code,200,p.text);self.assertTrue(p.json()['valid'],p.text)
            self.assertEqual(self.s.db.execute('SELECT count(*) FROM op_record').fetchone()[0],before)
            body.update(preview_hash=p.json()['preview_hash'],confirmed=True)
            saved=c.post('/api/v1/operations/batch-imports',json=body);self.assertEqual(saved.status_code,200,saved.text);r=saved.json();self.assertEqual(r['count'],2)
            self.assertEqual(c.post('/api/v1/operations/batch-imports',json=body).json(),r)
            self.assertEqual(op.get(self.s,r['records'][1]['id'],self.a)['payload']['meter_id'],r['records'][0]['id'])
            self.assertTrue(all(op.get(self.s,x['id'],self.a)['state']=='draft' for x in r['records']))
            invalid=copy.deepcopy(body);invalid['key']=self.key();invalid['items'][1]['metadata']['meter_id']='batch:not-found'
            invalid_preview=c.post('/api/v1/operations/batch-preview',json=invalid);self.assertFalse(invalid_preview.json()['valid'])
            self.assertEqual(c.post('/api/v1/operations/batch-imports',json=invalid).status_code,400)
            self.assertEqual(self.s.db.execute('SELECT count(*) FROM op_record').fetchone()[0],before+3)

    def test_batch_invalid_fields_do_not_echo_secret_or_partly_save(self):
        body=dict(items=[dict(kind='meter',profile_id=self.profile,source_kind='synthetic',key='bad-meter',actor='测试人',reason='隔离测试',metadata=dict(name='无效隔离测试',source_ref='https://user:never-echo-unit-secret@example.test/private',**self.period))],actor='测试人',reason='隔离校验',key=self.key())
        before=self.s.db.execute('SELECT count(*) FROM op_record').fetchone()[0]
        with TestClient(create_app()) as c:
            r=c.post('/api/v1/operations/batch-preview',json=body);self.assertEqual(r.status_code,200,r.text);self.assertFalse(r.json()['valid']);self.assertNotIn('never-echo-unit-secret',r.text)
        self.assertEqual(self.s.db.execute('SELECT count(*) FROM op_record').fetchone()[0],before)

    def test_withdrawn_rule_blocks_new_reconciliation_review_and_closing(self):
        ids=self.inputs();rounding=self.rounding()
        spot=self.rule('spot_energy_v1',dict(method='da_rt_difference'),dict(da_mwh='8',actual_mwh='10',da_price='100',rt_price='120'),dict(amount='1040'))
        result=calc.calculate(self.s,self.body(ids,[rounding,spot],spot_energy='applicable'),self.a,'测试人','先保存有效规则核算',self.key())
        bill=self.save('bill',dict(name='合成独立核对账单',bill_ref='synthetic-withdraw-test',meter_id=ids[2],tax_basis='inclusive',finality='final',rows=[dict(line_ref='a',component='spot_energy',amount_yuan='24960',origin_period='2026-01')]),True)
        matched=calc.reconcile(self.s,result['id'],bill,self.a,'测试人','撤回前匹配',self.key())
        op.decide(self.s,spot,'withdraw',self.a,'测试人','规则撤回后不能再作为核验依据',True)
        with self.assertRaisesRegex(ValueError,'依据已失效'):
            calc.reconcile(self.s,result['id'],bill,self.a,'测试人','必须拦截新对账',self.key())
        with self.assertRaisesRegex(ValueError,'依据已失效'):
            op.decide(self.s,matched['id'],'close',self.a,'测试人','必须拦截关账',True)
        self.assertTrue(op.get(self.s,result['id'],self.a)['payload']['complete'])

    def test_rule_full_period_and_market_are_checked_at_execution(self):
        from cecep_console.operating_workflow import readiness
        rid=self.rounding();profile=op.get(self.s,self.profile,self.a)
        # A one-day source record cannot satisfy a two-day readiness check.
        self.inputs()
        state=readiness(self.s,self.profile,self.a,self.day,'2026-01-02')
        self.assertFalse(state['stages'][4]['ready'])
        with self.assertRaisesRegex(ValueError,'全部业务期间'):
            rules.usable(self.s,rid,profile,self.day,self.a,period_end='2031-01-01')
        original=kb.get_clause(self.s,self.cid,self.a)
        with patch('cecep_console.operating_rules.get_clause',return_value=dict(original,market='绿电')):
            obj=copy.deepcopy(op.get(self.s,rid,self.a));obj['payload']['market']='现货'
            real_get=op.get
            def selected(*args,**kwargs):return obj if args[1]==rid else real_get(*args,**kwargs)
            with patch('cecep_console.operating_rules.ledger.get',side_effect=selected),self.assertRaisesRegex(ValueError,'市场'):
                rules.usable(self.s,rid,profile,self.day,self.a)
    def test_missing_inputs_not_applicable_and_research_rules_are_not_defaults(self):
        body=self.body([],[],spot_energy='applicable',mechanism_difference='unknown')
        p=calc.compute(self.s,body,self.a);self.assertFalse(p['complete']);self.assertIsNone(p['total_yuan']);self.assertIsNone(p['available_subtotal'])
        self.assertTrue(next(c for c in p['components'] if c['component']=='spot_energy')['missing'])
        with self.assertRaises(Exception):Calculate(profile_id=self.profile,**self.period,data_ids=[],rule_ids=[],scopes={},scope_basis={},tax_basis='inclusive')
        rule=op.get(self.s,self.rounding(),self.a)['payload']
        with self.assertRaisesRegex(ValueError,'官方'):rules.validate_definition(self.s,rule,'actual_declared',self.a)
    def test_rights_reservations_are_serial_and_not_double_counted(self):
        right=self.save('right',dict(name='合成绿色电能额度',right_type='green_energy',unit='MWh',granted_quantity='100',used_quantity='10',eligibility_ref='synthetic-right'),True)
        first=self.save('reservation',dict(name='合成在途一',right_id=right,quantity='70',purpose='合成测试'),True)
        second=self.save('reservation',dict(name='合成在途二',right_id=right,quantity='30',purpose='合成测试'))
        with self.assertRaisesRegex(ValueError,'不足'):op.decide(self.s,second,'check',self.a,'测试人','不得超占',True)
        use=self.save('right_use',dict(name='合成履约',right_id=right,reservation_id=first,quantity='40',confirmation_ref='synthetic-delivery'),True)
        b=op.right_balance(self.s,op.get(self.s,right,self.a),self.a);self.assertEqual(b['confirmed_delivery'],'40');self.assertEqual(b['in_transit'],'30');self.assertEqual(b['available'],'20')
        with self.assertRaisesRegex(ValueError,'关联'):op.decide(self.s,right,'withdraw',self.a,'测试人','不能撤销已使用额度',True)
    def test_duplicate_and_meter_revision_keep_old_snapshots(self):
        ids=self.inputs();old=op.get(self.s,ids[2],self.a);payload=copy.deepcopy(old['payload']);payload['name']='合成计量修订';payload['correction_ref']='synthetic-correction';payload['rows'][0]['export_mwh']='11'
        duplicate=op.create(self.s,'meter',payload,self.profile,'synthetic',self.a,'测试人','重复批次',self.key())['id']
        with self.assertRaisesRegex(ValueError,'已有有效版本'):op.decide(self.s,duplicate,'check',self.a,'测试人','不得重复',True)
        revision=op.create(self.s,'meter',payload,self.profile,'synthetic',self.a,'测试人','明确修订',self.key(),parent_id=ids[2])['id'];op.decide(self.s,revision,'check',self.a,'测试人','确认修订',True)
        self.assertEqual(op.get(self.s,ids[2],self.a)['state'],'withdrawn');self.assertEqual(op.get(self.s,ids[2],self.a)['payload']['rows'][0]['export_mwh'],'10')
    def test_http_preview_commit_acl_and_no_fake_submission(self):
        body=dict(kind='meter',profile_id=self.profile,source_kind='synthetic',metadata=dict(source_ref='synthetic file',name='合成文件计量',**self.period,meter_point='合成表计',boundary='合成上网边界',multiplier='1',loss_factor='1',values_basis='settlement_energy',energy_direction='export',finality='final'),filename='meter.csv',actor='测试人',reason='验收真实导入协议',key=self.key())
        stream=io.StringIO();writer=csv.writer(stream);writer.writerow(imports.HEADERS['meter']);writer.writerow(['2026-01-01T00:00:00+08:00','2026-01-01T01:00:00+08:00','10','0']);body['content_base64']=base64.b64encode(stream.getvalue().encode()).decode()
        before=self.s.db.execute('SELECT count(*) FROM op_record').fetchone()[0]
        with TestClient(create_app()) as c:
            preview=c.post('/api/v1/operations/preview',json=body);self.assertEqual(preview.status_code,200,preview.text);self.assertTrue(preview.json()['valid'])
            self.assertEqual(self.s.db.execute('SELECT count(*) FROM op_record').fetchone()[0],before)
            denied=c.post('/api/v1/operations/imports',json=body);self.assertEqual(denied.status_code,400)
            body.update(preview_hash=preview.json()['preview_hash'],confirmed=True);saved=c.post('/api/v1/operations/imports',json=body);self.assertEqual(saved.status_code,200,saved.text)
            self.assertEqual(saved.json()['id'],c.post('/api/v1/operations/imports',json=body).json()['id'])
            original=c.get('/api/v1/operations/records/'+saved.json()['id']+'/original');self.assertEqual(original.content,stream.getvalue().encode())
            wrong=dict(body,metadata=dict(body['metadata'],name='改内容'));self.assertEqual(c.post('/api/v1/operations/imports',json=wrong).status_code,400)
        with patch.dict(os.environ,CECEP_KNOWLEDGE_ACCESS_JSON=json.dumps({'private-test-token':dict(principal='test',roles=['reader'],visibilities=['internal'],scopes=['market:zhejiang'],environments=['synthetic'])})),TestClient(create_app()) as c:
            self.assertEqual(c.get('/api/v1/operations/catalog').status_code,403)
            self.assertEqual(c.get('/api/v1/operations/catalog',headers={'x-knowledge-token':'private-test-token'}).status_code,200)
            self.assertEqual(c.post('/api/v1/operations/preview',json=body,headers={'x-knowledge-token':'private-test-token'}).status_code,403)
    def test_xlsx_parser_rejects_formulas_and_empty_templates(self):
        from openpyxl import Workbook
        b=Workbook();w=b.active;w.append(list(imports.HEADERS['meter']));w.append(['2026-01-01T00:00:00+08:00','2026-01-01T01:00:00+08:00','=1+1',0]);stream=io.BytesIO();b.save(stream)
        with self.assertRaisesRegex(ValueError,'公式'):imports.read('meter.xlsx',stream.getvalue())
        with self.assertRaisesRegex(ValueError,'表头'):imports.read('empty.csv',imports.template('meter').encode())

    def test_monthly_mechanism_cap_and_no_daily_approximation(self):
        self.day='2026-02-01';self.period=dict(period_start='2026-02-01',period_end='2026-02-28')
        meter=self.save('meter',dict(name='合成月度计量',meter_point='合成表计',boundary='合成上网边界',multiplier='1',loss_factor='1',values_basis='settlement_energy',energy_direction='export',finality='final',rows=[dict(start='2026-02-01T00:00:00+08:00',end='2026-03-01T00:00:00+08:00',export_mwh='2800',import_mwh='0')]),True)
        right=self.save('right',dict(name='合成年度机制资格',right_type='mechanism',unit='MWh',granted_quantity='1000',used_quantity='900',eligibility_ref='synthetic-mechanism',mechanism_price='100',mechanism_ratio='0.5',annual_limit_mwh='1000',prior_settled_mwh='900'),True)
        ref=self.save('reference',dict(name='合成月度参考',reference_type='合成光伏官方月度均价',node='合成节点',price_yuan_mwh='80',tax_basis='inclusive',finality='final'),True)
        mechanism=self.rule('mechanism_monthly_v1',dict(reference_type='合成光伏官方月度均价'),dict(actual_export_mwh='2800',ratio='0.5',mechanism_price='100',market_reference='80',annual_limit_mwh='1000',prior_settled_mwh='900'),dict(quantity='100',amount='2000'))
        p=calc.compute(self.s,self.body([meter,right,ref],[self.rounding(),mechanism],mechanism_difference='applicable'),self.a)
        self.assertEqual(p['total_yuan'],'2000.00');self.assertEqual(p['components'][0]['trace'][0]['mechanism_mwh'],'100')
        b=self.body([meter,right,ref],[self.rounding(),mechanism],mechanism_difference='applicable');b.period_end=b.period_start
        with self.assertRaisesRegex(ValueError,'跨核算边界'):calc.compute(self.s,b,self.a)
    def test_real_formulas_negative_prices_and_false_samples_do_not_publish(self):
        out=rules.evaluate('spot_energy_v1',dict(method='da_rt_difference'),dict(da_mwh='8',actual_mwh='10',da_price='-100',rt_price='-120'))
        self.assertEqual(out['amount'],'-1040')
        green=rules.evaluate('green_value_v1',dict(allocation='minimum_of_three',period_basis='calendar_month'),dict(contract_mwh='100',remaining_export_mwh='120',buyer_consumption_mwh='80',environment_price='5'))
        self.assertEqual(green,dict(quantity='80',amount='400'))
        bad=self.save('rule',dict(name='合成错误手算',region='浙江',market='现货',subject_type='光伏',tool='spot_energy_v1',clause_ids=[self.cid],parameters=dict(method='da_rt_difference'),applicability_basis='合成',exceptions='合成',example_source='explicit_test',example_input=dict(da_mwh='8',actual_mwh='10',da_price='100',rt_price='120'),expected=dict(amount='999')))
        self.assertFalse(rules.test_rule(self.s,bad,self.a,'测试人','故意错误预期')['passed']);op.decide(self.s,bad,'check',self.a,'测试人','只核对资料不启用',True)
        with self.assertRaisesRegex(ValueError,'算例'):op.decide(self.s,bad,'approve',self.a,'测试人','不能放宽',True)
    def test_bound_workflow_scan_waiting_data_and_current_access(self):
        from cecep_console import operating_tasks as tasks
        scan=tasks.create(self.s,tasks.TaskSpec(profile_id=self.profile,task_type='readiness_scan',period_start=self.day,period_end=self.day),self.a,'测试人','实际运行盘点',self.key())
        tasks.execute(self.s,scan['id']);obj=op.get(self.s,scan['id'],self.a);self.assertEqual(obj['state'],'completed')
        statuses=[e['detail'].get('step_status') for e in obj['history'] if e['detail'].get('step_status')];self.assertIn('skipped',statuses)
        waiting=tasks.create(self.s,tasks.TaskSpec(profile_id=self.profile,task_type='calculate_and_reconcile',period_start=self.day,period_end=self.day,calculation=self.body([],[],spot_energy='applicable')),self.a,'测试人','缺项不得假成功',self.key())
        tasks.execute(self.s,waiting['id']);obj=op.get(self.s,waiting['id'],self.a);self.assertEqual(obj['state'],'waiting_data');output=obj['history'][-1]['detail']['outputs'];self.assertIsNone(op.get(self.s,output['calculation_id'],self.a)['payload']['total_yuan'])
        revoked=tasks.create(self.s,tasks.TaskSpec(profile_id=self.profile,task_type='readiness_scan',period_start=self.day,period_end=self.day),self.a,'测试人','权限失效',self.key())
        with patch.dict(os.environ,CECEP_KNOWLEDGE_ACCESS_JSON='{}'):tasks.execute(self.s,revoked['id'])
        self.assertEqual(op.raw(self.s,revoked['id'])['state'],'waiting_permission')
    def test_verified_bill_review_and_replayed_http_decisions(self):
        with TestClient(create_app()) as c:
            obj=self.save('right',dict(name='合成独立权益',right_type='green_energy',unit='MWh',granted_quantity='100',used_quantity='0',eligibility_ref='synthetic-unique'))
            command=dict(action='check',record_id=obj,actor='测试人',reason='核对原件',key=self.key(),confirmed=True)
            first=c.post('/api/v1/operations/commands',json=command);self.assertEqual(first.status_code,200,first.text)
            again=c.post('/api/v1/operations/commands',json=command);self.assertEqual(again.status_code,200,again.text)
            self.assertEqual(len(op.get(self.s,obj,self.a)['history']),2)
            self.assertEqual(c.post('/api/v1/operations/commands',json=dict(command,reason='换依据')).status_code,400)
    def test_cross_profile_references_and_unsafe_backfill_are_rejected(self):
        other=self.save('profile',dict(name='另一个合成画像',station='另一个合成站',effective_from='2024-01-01'))
        right=self.save('right',dict(name='合成权益',right_type='green_energy',unit='MWh',granted_quantity='5',used_quantity='0',eligibility_ref='synthetic-only'),True)
        with self.assertRaisesRegex(ValueError,'当前经营画像'):op.create(self.s,'reservation',dict(source_ref='synthetic',name='跨画像不得绑定',**self.period,right_id=right,quantity='1',purpose='合成测试'),other,'synthetic',self.a,'测试人','跨范围',self.key())
        with self.assertRaisesRegex(ValueError,'重复乘'):self.save('meter',dict(name='重复折算',meter_point='合成表计',boundary='合成上网边界',multiplier='100',loss_factor='1',values_basis='settlement_energy',energy_direction='export',finality='final',rows=self.hourly(dict(export_mwh='10',import_mwh='0'))))

    def test_external_assessment_and_multiple_bill_lines_do_not_claim_independent_formula(self):
        ids=self.inputs()[:3];precision=self.rounding();spot=self.rule('spot_energy_v1',dict(method='da_rt_difference'),dict(da_mwh='8',actual_mwh='10',da_price='100',rt_price='120'),dict(amount='1040'))
        fee_rule=self.rule('assessed_fee_v1',dict(component='other_fee'),dict(amount='-120'),dict(amount='-120'))
        fee=self.save('assessment',dict(name='合成独立费用依据',component='other_fee',amount_yuan='-120',assessment_ref='synthetic-fee',formula_status='external_assessed',rule_id=fee_rule,finality='final'),True)
        result=calc.calculate(self.s,self.body(ids+[fee],[precision,spot,fee_rule],spot_energy='applicable',other_fee='applicable'),self.a,'测试人','先核对依据金额，不冒充公式复算',self.key())
        p=op.get(self.s,result['id'],self.a)['payload'];self.assertEqual(p['total_yuan'],'24840.00');self.assertFalse(p['independently_calculated'])
        bill=self.save('bill',dict(name='合成多行账单',bill_ref='synthetic-multiline',tax_basis='inclusive',finality='final',rows=[dict(line_ref='a',component='spot_energy',amount_yuan='12000',origin_period='2026-01'),dict(line_ref='b',component='spot_energy',amount_yuan='12960',origin_period='2026-01'),dict(line_ref='c',component='other_fee',amount_yuan='-120',origin_period='2026-01')]),True)
        result=calc.reconcile(self.s,result['id'],bill,self.a,'测试人','对照多行原账单',self.key());p=op.get(self.s,result['id'],self.a)['payload'];self.assertTrue(p['matched']);self.assertFalse(p['can_close'])
        self.assertEqual(len(next(x for x in p['components'] if x['component']=='spot_energy')['bill_lines']),2)
        with self.assertRaisesRegex(ValueError,'完整'):op.decide(self.s,result['id'],'close',self.a,'测试人','不得假归档',True)
    def test_existing_model_inference_uses_exact_weights_and_never_submits_training(self):
        import numpy as np
        from tests import test_multitask_learning as fixtures
        from cecep_console import learning as ml,public_data,task_catalog as tc,operating_workflow as flow
        f=fixtures.MultitaskLearningTests();f.setUp()
        try:
            store=f.s;_,ids=f.train('pv_day_ahead_reference');model=ml.get_object(store,ids[0],'model');m=model['payload'];day='2024-02-26'
            meta=dict(title='明确合成预测接口算例',issuer='隔离测试',document_number='SYNTHETIC-MODEL',source_url='',published_at='2024-01-01T00:00:00Z',effective_from='2024-01-01',effective_to=None,region='浙江',market='全部',scope='*',authority='unverified',environment='synthetic',visibility='public')
            doc=kb.upload(store,meta,'model.txt','明确合成预测规格，非官方规则。'.encode(),'测试人','隔离接口验算','model-doc',self.a)
            for action in ['submit','approve','publish']:doc=kb.publish(store,doc['version']['id'],action,'测试人','合成测试','model-doc-'+action,self.a,True)
            profile_payload=copy.deepcopy(op.get(self.s,self.profile,self.a)['payload']);profile=op.create(store,'profile',profile_payload,None,'synthetic',self.a,'测试人','隔离合成画像','model-profile')['id'];op.decide(store,profile,'check',self.a,'测试人','核对合成',True)
            payload=dict(source_ref='synthetic model contract',name='合成96点规格',period_start='2024-01-01',period_end='2030-12-31',region='浙江',market='现货',subject_type='光伏',tool='forecast_contract_v1',clause_ids=[doc['clauses'][0]['id']],parameters=dict(interval_minutes=15,point_count=96,unit='MW'),applicability_basis='明确合成接口',exceptions='仅测试',example_source='explicit_test',example_input=dict(intervals=96,interval_minutes=15,unit='MW'),expected=dict(passed=True))
            rule=op.create(store,'rule',payload,profile,'synthetic',self.a,'测试人','合成规格','model-rule')['id'];rules.test_rule(store,rule,self.a,'测试人','实际执行');op.decide(store,rule,'check',self.a,'测试人','已核',True);op.decide(store,rule,'approve',self.a,'测试人','测试用途',True)
            days=public_data.dataset()[2];start=datetime.fromisoformat(day+'T00:00:00+08:00');rows=[]
            for i in range(96):
                values=tc.features(days,day,i,'pv_day_ahead_reference');rows.append(dict(start=(start+timedelta(minutes=i*15)).isoformat(),end=(start+timedelta(minutes=(i+1)*15)).isoformat(),features=[float(v) if np.isfinite(v) else None for v in values]))
            body=dict(source_ref='synthetic generated fixture inputs',name='合成模型输入',period_start=day,period_end=day,available_at='2024-02-25T08:00:00+08:00',time_basis='provided_time',model_id=model['id'],cutoff_at='2024-02-25T09:00:00+08:00',feature_names=m['policy']['features'],feature_basis='来自明确合成fixture，与既有模型真实合同一致',rows=rows)
            input_id=op.create(store,'model_input',body,profile,'synthetic',self.a,'测试人','冻结输入','model-input')['id'];op.decide(store,input_id,'check',self.a,'测试人','核对特征来源',True)
            jobs=store.db.execute('SELECT count(*) FROM ml_job').fetchone()[0]
            result=flow.infer(store,input_id,rule,self.a,'测试人','直接调用已有权重','model-infer');again=flow.infer(store,input_id,rule,self.a,'测试人','直接调用已有权重','model-infer');self.assertEqual(result['id'],again['id'])
            forecast=op.get(store,result['id'],self.a)['payload'];self.assertEqual(len(forecast['rows']),96);self.assertEqual(store.db.execute('SELECT count(*) FROM ml_job').fetchone()[0],jobs)
            data=dict(x=np.array([[np.nan if v is None else v for v in r['features']] for r in rows]),days=np.array([day]*96),slots=np.arange(96),y=np.full(96,np.nan))
            np.testing.assert_array_equal([r['value'] for r in forecast['rows']],ml.predict_payload(m,data))
            technical=flow.infer(store,input_id,None,self.a,'测试人','仅依现有模型技术规格推理，不虚构政策','model-infer-technical')
            technical_payload=op.get(store,technical['id'],self.a)['payload']
            self.assertFalse(technical_payload['technical_contract']['official_reporting_rule_bound'])
            np.testing.assert_array_equal([r['value'] for r in technical_payload['rows']],[r['value'] for r in forecast['rows']])
            altered=dict(body,name='合成事后到达输入',available_at='2024-02-26T01:00:00+08:00')
            late=op.create(store,'model_input',altered,profile,'synthetic',self.a,'测试人','检验时点','late-input')['id'];op.decide(store,late,'check',self.a,'测试人','数据可留存但不能事前调用',True)
            with self.assertRaisesRegex(ValueError,'尚不可用'):flow.infer(store,late,rule,self.a,'测试人','不得偷看','late-infer')
            from tests.operating_fixture import exercise
            from cecep_console.operating_tasks import execute
            with TestClient(create_app()) as client:chain=exercise(client,model,rows,day)
            execute(store,chain['records']['task']);self.assertEqual(op.raw(store,chain['records']['task'])['state'],'completed')
            self.assertEqual(store.db.execute('SELECT count(*) FROM ml_job').fetchone()[0],jobs)

        finally:f.tearDown()

    def test_profile_revision_preserves_stable_ownership_and_explicit_date_version(self):
        from cecep_console.operating_workflow import profile_gaps
        old=op.get(self.s,self.profile,self.a);p=copy.deepcopy(old['payload']);p.update(name='合成画像改名二版',effective_from='2026-02-01',available_capacity_mw='70')
        revision=op.create(self.s,'profile',p,None,'synthetic',self.a,'测试人','合成配置变更',self.key(),parent_id=self.profile)['id'];op.decide(self.s,revision,'check',self.a,'测试人','确认合成配置',True)
        right=op.create(self.s,'right',dict(source_ref='synthetic',name='修订后合成权益',period_start='2026-02-01',period_end='2026-02-28',right_type='green_energy',unit='MWh',granted_quantity='10',used_quantity='0',eligibility_ref='synthetic-revised-right'),revision,'synthetic',self.a,'测试人','修订后绑定',self.key())['id']
        obj=op.get(self.s,right,self.a,profile_id=self.profile);self.assertEqual(obj['profile_id'],self.profile);self.assertEqual(obj['profile_version_id'],revision)
        self.assertIn(right,[o['record_id'] for o in op.records(self.s,self.a,revision)])
        self.assertEqual(op.display(self.s,op.get(self.s,revision,self.a))['version'],2)
        self.assertIn('较新',','.join(profile_gaps(old,'2026-02-02',self.s)))
        self.assertNotIn('较新',','.join(profile_gaps(old,'2026-01-01',self.s)))


    def test_receipt_cannot_turn_export_or_wrong_time_into_actual_submission(self):
        # Synthetic persisted bid is sufficient for an isolated provenance check.
        with self.s.db:
            bid=op.add(self.s,'bid',dict(name='合成回执关联检查',**self.period),self.profile,'synthetic',self.a,'测试人','只校验提交与回执关系',state='approved')
        export=self.save('submission',dict(name='合成文件准备',bid_id=bid,channel='file_export'))
        receipt=dict(name='合成回执',submission_id=export,result='sealed',platform_ref='synthetic-receipt',received_at='2025-12-31T10:02:00+08:00',effective_submission=True,message='隔离关系检查')
        with self.assertRaisesRegex(ValueError,'文件准备'):self.save('receipt',receipt)
        submission=self.save('submission',dict(name='合成真实提交假设',bid_id=bid,channel='platform_record',submitted_at='2025-12-31T10:00:00+08:00',platform_ref='synthetic-submission'))
        receipt.update(submission_id=submission,received_at='2025-12-31T09:59:00+08:00')
        with self.assertRaisesRegex(ValueError,'早于'):self.save('receipt',receipt)
        receipt.update(received_at='2025-12-31T10:02:00+08:00',result='rejected')
        with self.assertRaisesRegex(ValueError,'采用版本'):self.save('receipt',receipt)
        receipt.update(result='accepted');self.save('receipt',receipt)


    def test_policy_graph_includes_operating_rules_with_permission_and_knowledge_time(self):
        oid=self.rounding();version=self.s.db.execute('SELECT version_id FROM knowledge_clause WHERE clause_id=?',(self.cid,)).fetchone()[0]
        graph=kb.graph(self.s,self.a,version_id=version)
        self.assertIn(oid,{n['id'] for n in graph['nodes']})
        self.assertTrue(any(e['source']==oid and e['target']==self.cid for e in graph['edges']))
        public=kb.Access(visibilities=('public',),roles=('reader',))
        hidden=kb.graph(self.s,public,version_id=version)
        self.assertNotIn(oid,{n['id'] for n in hidden['nodes']})
        before=kb.graph(self.s,self.a,version_id=version,knowledge_at='2024-01-01T00:00:00Z')
        self.assertNotIn(oid,{n['id'] for n in before['nodes']})
