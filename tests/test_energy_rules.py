"""Rule behavior uses declared software fixtures, not official-market evidence."""
import json
import os
import sqlite3
import unittest
from unittest.mock import patch

from tests import test_energy_workflow as fixtures
from cecep_console import energy_rules as rules
from cecep_console.energy_store import opened, encoded, ident, now
from cecep_console.energy_workflow import mutate
from cecep_console.knowledge_core import Access, upload, publish
from cecep_console.storage import Store


class RulesTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.EnergyFlow();self.f.setUp();self.actor=self.f.actor;self.access=Access(principal=self.actor)
        self.scope={k:self.f.body[k] for k in ('source_id','day','cutoff','mode','context_key')}
        self.env=patch.dict(os.environ,{'CECEP_ENERGY_KNOWLEDGE_DB_PATH':str(self.f.root/'knowledge.sqlite3'),'CECEP_KNOWLEDGE_ROOT':str(self.f.root/'originals'),'CECEP_KNOWLEDGE_EMBED_BACKEND':'','CECEP_KNOWLEDGE_EMBED_MODEL':''});self.env.start()
    def tearDown(self):self.env.stop();self.f.tearDown()
    def rule_body(self,**kw):
        return {'source_id':self.f.sid,'name':'原输入范围技术检查','kind':'technical_check','program':'context_eligibility','definition':{'market':'CAISO','stage':'intraday','purpose':'核对当前研究输入','reason':'只检查明确范围和输入，不作市场收益承诺'},**kw}
    def rule(self,**kw):return rules.register_rule(self.f.db,self.rule_body(**kw),self.actor,ident('register'),self.access)['rule_id']
    def parameter(self,value,unit):return {'value':value,'unit':unit,'basis':'显式软件测试研究假设，不是真实场站数据'}
    def material(self,*,official=False,text='仅用于项目要求；功率、价格和复盘由工具核对。',market='CAISO',qualification=None):
        with Store(self.f.root/'knowledge.sqlite3') as s:
            s.initialize();meta={'title':'显式测试原件，非真实官方资料','issuer':'软件夹具','document_number':'','source_url':'','published_at':None,'effective_from':'2024-01-01','effective_to':None,'region':'NP15','market':market,'scope':'energy_project','authority':'official' if official else 'unverified','environment':'research','visibility':'internal'}
            uploaded=upload(s,meta,'fixture.txt',text.encode(),self.actor,'测试资料权限与角色，不代表正式市场依据','upload-'+str(official)+market,self.access)
            vid=uploaded['version']['id']
            for step in ('submit','approve','publish'):publish(s,vid,step,self.actor,'软件夹具技术核验','publish-'+vid+step,self.access,confirmed=True)
            clause=s.db.execute('SELECT clause_id FROM knowledge_clause WHERE version_id=?',(vid,)).fetchone()[0]
        oid=ident('document' if official else 'project_document')
        with opened(self.f.db,write=True) as c:
            if official:
                if qualification:qualification={**qualification,'clause_id':clause}
                c.execute('INSERT INTO energy_document VALUES(?,?,?,?,?,?,?)',(oid,self.f.sid,vid,'official_rule',market,None,encoded({'qualification':qualification} if qualification else {})))
            else:c.execute('INSERT INTO energy_project_document VALUES(?,?,?,?,?)',(oid,self.f.sid,vid,'显式项目测试资料',encoded({'role':'project_requirement','official_market_rule':False})))
        return oid,vid,clause

    def test_empty_official_rules_do_not_block_technical_receipt(self):
        result=rules.execute(self.f.db,self.scope,self.actor,'technical-only',self.access)
        self.assertEqual(result['report']['execution']['state'],'succeeded');self.assertFalse(result['report']['formal_money']['available'])
        self.assertEqual(rules.execute(self.f.db,self.scope,self.actor,'technical-only',self.access)['receipt_id'],result['receipt_id'])
        self.assertFalse(result['report']['declaration']['performed']);self.assertEqual(result['report']['participation']['state'],'unknown')

    def test_short_chinese_query_matches_continuous_authorized_text(self):
        self.material(official=True,text='已有光伏功率预测与电价预测用于量价研究，输入与实绩分别保存。')
        body={**self.scope,'question':'光伏 功率 电价','roles':['official_market_rule']}
        result=rules.search_knowledge(self.f.db,body,self.access)
        self.assertTrue(result['facts']);self.assertTrue(result['role_filter_applied_before_ranking'])
        self.assertTrue(all(f['role']=='official_market_rule' for f in result['facts']))
        with self.assertRaises(ValueError):rules.search_knowledge(self.f.db,{**body,'roles':['project_requirement']},self.access)

    def test_parameters_empty_start_block_only_calculation(self):
        report=rules.preview(self.f.db,{**self.scope,'program':'power_to_energy'},self.access)
        self.assertEqual(report['execution']['state'],'blocked');self.assertEqual(report['execution']['outputs'],[])
        names=' '.join(x['name'] for x in report['applicability']['checks']);self.assertIn('功率',names);self.assertNotIn('power_mw',names)
        with self.assertRaises(ValueError):rules.preview(self.f.db,{**self.scope,'inputs':{'fee':self.parameter(5,'USD')}},self.access)

    def test_known_formula_units_explicit_basis_and_negative_price(self):
        body={**self.scope,'program':'gross_value_reference','inputs':{'energy_mwh':self.parameter(2,'MWh'),'price_usd_mwh':self.parameter(-5,'USD/MWh')}}
        report=rules.execute(self.f.db,body,self.actor,'negative-price',self.access)['report']
        self.assertEqual(report['execution']['outputs'][0]['value'],-10);self.assertIsNone(report['formal_money']['net_revenue'])
        for item in ({'value':2,'unit':'MWh'},{'value':float('inf'),'unit':'MWh','basis':'研究假设'},{'value':float('nan'),'unit':'MWh','basis':'研究假设'},{'value':True,'unit':'MWh','basis':'研究假设'}):
            with self.assertRaises(ValueError):rules.preview(self.f.db,{**body,'inputs':{**body['inputs'],'energy_mwh':item}},self.access)
        bad=rules.preview(self.f.db,{**body,'inputs':{**body['inputs'],'energy_mwh':self.parameter(2,'MW')}},self.access)
        self.assertEqual(bad['execution']['state'],'blocked')

    def test_selected_interval_is_saved_and_duration_is_verified(self):
        body={**self.scope,'program':'power_to_energy','selected_start':'2025-01-01T04:00:00Z','inputs':{'power_mw':self.parameter(10,'MW'),'duration_h':self.parameter(1,'h')}}
        result=rules.execute(self.f.db,body,self.actor,'chosen-hour',self.access)
        self.assertEqual(result['report']['scope']['selected_start'],'2025-01-01T04:00:00+00:00');self.assertEqual(rules.evidence_facts(result)[1]['start'],result['report']['scope']['selected_start'])
        self.assertIn('已核对',result['report']['execution']['formula'])
        with self.assertRaises(ValueError):rules.preview(self.f.db,{**body,'inputs':{**body['inputs'],'duration_h':self.parameter(2,'h')}},self.access)
        with self.assertRaises(ValueError):rules.preview(self.f.db,{**self.scope,'selected_start':'2025-01-02T00:00:00Z'},self.access)

    def test_declaration_and_quote_remain_research_with_unknown_participation(self):
        pid=self.f.plan()
        for program in ('declaration_reference','quote_reference'):
            report=rules.preview(self.f.db,{**self.scope,'program':program,'plan_id':pid},self.access)
            self.assertEqual(report['execution']['state'],'succeeded');self.assertEqual(len(report['execution']['points']),24)
            self.assertEqual(report['participation']['state'],'unknown');self.assertFalse(report['declaration']['performed'])
        strict=self.f.scope('2025-01-01','strict')
        strict={k:strict[k] for k in self.scope}
        report=rules.preview(self.f.db,{**strict,'program':'power_to_energy','inputs':{'power_mw':self.parameter(10,'MW'),'duration_h':self.parameter(1,'h')}},self.access)
        self.assertEqual(report['execution']['state'],'succeeded');self.assertFalse(report['input_qualification']['strict_operational'])
        check=rules.preview(self.f.db,strict,self.access)
        self.assertEqual(check['execution']['state'],'blocked');self.assertTrue(any(x['state']=='missing' for x in check['applicability']['checks']))

    def test_rule_scope_validity_required_inputs_and_unknown_program(self):
        d=self.rule_body();d['definition']={**d['definition'],'stage':'day_ahead','valid_from':'2026-01-01','subject_types':['发电企业'],'required_inputs':[{'key':'declared_capacity','name':'已核验容量','unit':'MW'}]}
        rid=rules.register_rule(self.f.db,d,self.actor,'not-applicable-rule',self.access)['rule_id']
        report=rules.preview(self.f.db,{**self.scope,'rule_id':rid},self.access)
        self.assertEqual(report['applicability']['state'],'not_applicable');self.assertEqual(report['execution']['state'],'blocked')
        self.assertTrue(any(x['state']=='missing' for x in report['applicability']['checks']))
        with self.assertRaises(ValueError):rules.preview(self.f.db,{**self.scope,'program':'eval(anything)'},self.access)
        with self.assertRaises(ValueError):rules.preview(self.f.db,{**self.scope,'actor':'forged'},self.access)

    def test_project_material_cannot_be_promoted_to_official_rule(self):
        oid,_,_=self.material()
        with self.assertRaisesRegex(ValueError,'项目材料'):
            rules.classify_knowledge(self.f.db,{'source_id':self.f.sid,'project_document_id':oid,'role':'official_market_rule','reason':'不能通过分类冒充官方'},self.actor,'bad-role',self.access)
        with self.assertRaises(ValueError):self.rule(kind='official_rule',project_document_id=oid)
        with self.assertRaises(ValueError):rules.classify_knowledge(self.f.db,{'source_id':self.f.sid,'project_document_id':oid,'role':'project_requirement','reason':'开发材料禁止进入业务分类'},self.actor,'forbidden-role',self.access)


    def test_official_document_other_market_and_missing_qualification(self):
        oid,_,clause=self.material(official=True,market='浙江')
        definition={**self.rule_body()['definition'],'clause_id':clause,'valid_from':'2024-01-01','subject_types':['发电企业']}
        with self.assertRaisesRegex(ValueError,'CAISO'):self.rule(kind='official_rule',document_id=oid,definition=definition)
        # A separate valid market source still does not manufacture participation.
        oid,_,clause=self.material(official=True,market='CAISO',text='测试电厂作为发电企业，不具备当前报价资格。')
        definition={**definition,'clause_id':clause}
        rid=self.rule(kind='official_rule',document_id=oid,definition=definition)
        report=rules.preview(self.f.db,{**self.scope,'rule_id':rid,'subject':{'name':'测试电厂','type':'发电企业','document_id':oid,'clause_id':clause}},self.access)
        self.assertEqual(report['participation']['state'],'unknown');self.assertEqual(report['applicability']['state'],'missing_conditions')

    def test_role_filter_is_applied_before_ranking_and_scope(self):
        self.material(official=True,text='显式业务资料夹具：光伏量价方案与复盘说明。')
        found=rules.search_knowledge(self.f.db,{**self.scope,'question':'光伏量价方案','roles':['official_market_rule']},self.access)
        self.assertTrue(found['role_filter_applied_before_ranking']);self.assertTrue(found['facts'])
        empty=rules.search_knowledge(self.f.db,{**self.scope,'question':'光伏量价方案','roles':['research_reference']},self.access)
        self.assertEqual(empty['facts'],[])

    def test_withdrawn_document_does_not_clear_other_checks(self):
        oid,vid,_=self.material(official=True)
        with Store(self.f.root/'knowledge.sqlite3') as store:publish(store,vid,'withdraw',self.actor,'测试撤回资料','withdraw-test-doc',self.access,confirmed=True)
        listing=rules.catalog(self.f.db,self.f.sid,access=self.access)
        self.assertEqual(len(listing['programs']),5);self.assertFalse(listing['documents'][0]['usable']);self.assertIn('撤回',listing['documents'][0]['state'])
        self.assertEqual(rules.preview(self.f.db,self.scope,self.access)['execution']['state'],'succeeded')
        with self.assertRaises(ValueError):rules.classify_knowledge(self.f.db,{'source_id':self.f.sid,'document_id':oid,'role':'official_market_rule','reason':'撤回资料不可新增采用'},self.actor,'withdrawn-role',self.access)

    def test_withdrawal_impacts_only_actual_plan_use_and_preserves_archive(self):
        rid=self.rule();pid=self.f.plan();unused=self.f.plan(key='unrelated-plan')
        check=rules.execute(self.f.db,{**self.scope,'rule_id':rid},self.actor,'used-rule-receipt',self.access)
        rules.bind_to_plan(self.f.db,check['receipt_id'],pid,self.actor,'adopt-rule','明确采用此技术核对回执',self.access)
        mutate(self.f.db,'archive',pid,{**self.f.body,'confirmed':True,'reason':'固定研究方案用于规则影响测试'},self.actor,'archive-rule-plan')
        mutate(self.f.db,'review',pid,{**self.f.body,'observed_until':'2025-01-02T00:00:00Z'},self.actor,'review-rule-plan')
        review=self.f.details(pid)['reviews'][0]['id']
        mutate(self.f.db,'confirm_review',review,{**self.f.body,'confirmed':True,'kind':'uncertain','reason':'软件测试共同样本确认','text':'测试研究经验仍需观察'},self.actor,'case-rule-plan')
        before=self.f.details(pid)
        result=rules.withdraw_rule(self.f.db,rid,{'source_id':self.f.sid,'reason':'测试规则变更影响链'},self.actor,'withdraw-rule',self.access)
        impacts=rules.list_impacts(self.f.db,self.f.sid,access=self.access)
        self.assertEqual(impacts['total'],2);self.assertTrue(all(x['plan_id']==pid for x in impacts['items']));self.assertFalse(any(x['plan_id']==unused for x in impacts['items']))
        self.assertEqual(self.f.details(pid),before)
        for item in impacts['items']:rules.resolve_impact(self.f.db,item['id'],{'source_id':self.f.sid,'decision':'acknowledged','reason':'已看到需复核的具体范围'},self.actor,'ack-'+item['id'],self.access)
        self.assertTrue(all(x['state']=='acknowledged' for x in rules.list_impacts(self.f.db,self.f.sid,access=self.access)['items']))
        self.assertEqual(rules.preview(self.f.db,{**self.scope,'rule_id':rid},self.access)['execution']['state'],'blocked')
        self.assertEqual(rules.get_receipt(self.f.db,check['receipt_id'],self.access)['report']['execution']['state'],'succeeded')
        self.assertEqual(rules.withdraw_rule(self.f.db,rid,{'source_id':self.f.sid,'reason':'测试规则变更影响链'},self.actor,'withdraw-rule',self.access)['event_id'],result['event_id'])

    def test_post_archive_check_is_independent_and_cannot_append_old_basis(self):
        pid=self.f.plan();mutate(self.f.db,'archive',pid,{**self.f.body,'confirmed':True,'reason':'先固定原方案再追加独立检查'},self.actor,'archive-first')
        before=self.f.details(pid);r=rules.execute(self.f.db,{**self.scope,'plan_id':pid},self.actor,'post-archive-check',self.access)
        self.assertEqual(r['report']['snapshot_kind'],'independent_post_archive_check');self.assertEqual(self.f.details(pid),before)
        with self.assertRaisesRegex(ValueError,'归档后'):rules.bind_to_plan(self.f.db,r['receipt_id'],pid,self.actor,'forbid-append','不得修改旧归档依据',self.access)

    def test_withdrawn_rule_cannot_be_adopted_later_using_an_old_receipt(self):
        rule=self.rule();receipt=rules.execute(self.f.db,{**self.scope,'rule_id':rule},self.actor,'before-withdraw',self.access)
        rules.withdraw_rule(self.f.db,rule,{'source_id':self.f.sid,'reason':'旧规则撤回后不再新增采用'},self.actor,'withdraw-before-bind',self.access)
        pid=self.f.plan()
        with self.assertRaisesRegex(ValueError,'不能新增采用'):
            rules.bind_to_plan(self.f.db,receipt['receipt_id'],pid,self.actor,'late-adoption','尝试关联撤回前保存的回执',self.access)
        self.assertEqual(rules.get_receipt(self.f.db,receipt['receipt_id'],self.access)['used_by_plans'],[])
        self.assertEqual(rules.list_impacts(self.f.db,self.f.sid,access=self.access)['total'],0)

    def test_formal_rule_withdrawal_or_supersession_requires_publisher(self):
        oid,_,clause=self.material(official=True)
        definition={**self.rule_body()['definition'],'clause_id':clause}
        rid=self.rule(kind='official_rule',document_id=oid,definition=definition)
        editor=Access(principal=self.actor,roles=('reader','editor'))
        with self.assertRaises(PermissionError):
            rules.withdraw_rule(self.f.db,rid,{'source_id':self.f.sid,'reason':'编辑权限不能撤回正式规则'},self.actor,'editor-withdraw',editor)
        with self.assertRaises(PermissionError):
            rules.register_rule(self.f.db,self.rule_body(parent_id=rid,name='尝试用技术版本替代正式版本'),self.actor,'editor-supersede',editor)
        with opened(self.f.db) as c:self.assertEqual(c.execute('SELECT count(*) FROM energy_rule_event WHERE rule_id=?',(rid,)).fetchone()[0],0)

    def test_qualification_uses_reviewed_structured_conclusion_and_keeps_reference(self):
        q={'subject_name':'测试电厂','subject_type':'发电企业','market':'CAISO','stage':'intraday','valid_from':'2024-01-01','valid_until':None,'reviewed_by':'显式软件测试审核人','reviewed_at':now(),'review_state':'verified','decision':'not_eligible'}
        oid,_,clause=self.material(official=True,qualification=q)
        definition={**self.rule_body()['definition'],'clause_id':clause,'valid_from':'2024-01-01','subject_types':['发电企业']}
        rid=self.rule(kind='official_rule',program='quote_reference',document_id=oid,definition=definition)
        pid=self.f.plan()
        report=rules.preview(self.f.db,{**self.scope,'plan_id':pid,'rule_id':rid,'subject':{'name':'测试电厂','type':'发电企业','document_id':oid,'clause_id':clause}},self.access)
        self.assertEqual(report['participation']['state'],'not_eligible');self.assertEqual(report['applicability']['state'],'not_applicable')
        self.assertEqual(report['execution']['state'],'succeeded');self.assertFalse(report['formal_money']['available'])
        self.assertEqual(len(report['execution']['points']),24)

    def test_rule_change_tracks_real_manual_descendants(self):
        rid=self.rule();pid=self.f.plan()
        receipt=rules.execute(self.f.db,{**self.scope,'rule_id':rid},self.actor,'ancestor-check',self.access)
        rules.bind_to_plan(self.f.db,receipt['receipt_id'],pid,self.actor,'ancestor-use','原研究版本采用此技术核对',self.access)
        point=self.f.details(pid)['points'][2]
        child=mutate(self.f.db,'revise',pid,{**self.f.body,'reason':'人工调整后另存版本','changes':[{'start':point['start'],'pv':point['pv']+1}]},self.actor,'manual-descendant')['plan_id']
        rules.withdraw_rule(self.f.db,rid,{'source_id':self.f.sid,'reason':'原参考规则需重新核对'},self.actor,'ancestor-withdraw',self.access)
        impacts=rules.list_impacts(self.f.db,self.f.sid,access=self.access)['items']
        self.assertEqual({x['plan_id'] for x in impacts},{pid,child})
        self.assertTrue(any(x['plan_id']==child and '原版本' in x['reason'] for x in impacts))

    def test_receipt_relationships_are_actual_edges(self):
        body={**self.scope,'program':'power_to_energy','inputs':{'power_mw':self.parameter(2,'MW'),'duration_h':self.parameter(1,'h')}}
        receipt=rules.execute(self.f.db,body,self.actor,'graph-receipt',self.access)
        graph=rules.relationships(self.f.db,receipt['receipt_id'],self.access)
        self.assertFalse(graph['inferred_relations']);self.assertTrue(any(x['relation']=='确定性输出' for x in graph['edges']))

    def test_versions_search_pagination_and_append_only(self):
        rid=self.rule();revised=self.rule(parent_id=rid,name='新的技术条件检查')
        self.assertEqual(rules.catalog(self.f.db,self.f.sid,query='新的',page=999,access=self.access)['page'],0)
        self.assertEqual(rules.catalog(self.f.db,self.f.sid,query='新的',access=self.access)['total'],1)
        self.assertEqual(rules.preview(self.f.db,{**self.scope,'rule_id':rid},self.access)['applicability']['state'],'not_applicable')
        with opened(self.f.db,write=True) as c:
            with self.assertRaises(sqlite3.IntegrityError):c.execute('UPDATE energy_rule_version SET name=? WHERE id=?',('不允许覆盖',revised))

    def test_permission_and_stale_scope_are_server_checked(self):
        with self.assertRaises(PermissionError):rules.preview(self.f.db,self.scope,Access(principal='reader',visibilities=('public',),roles=('reader',)))
        with self.assertRaises(PermissionError):rules.execute(self.f.db,self.scope,'forged-user','wrong-actor',self.access)
        with self.assertRaises(PermissionError):rules.execute(self.f.db,self.scope,self.actor,'reader-write',Access(principal=self.actor,roles=('reader',)))
        with self.assertRaises(ValueError):rules.preview(self.f.db,{**self.scope,'context_key':'stale'},self.access)
        with self.assertRaises(ValueError):rules.preview(self.f.db,{**self.scope,'day':'2025-01-02'},self.access)

    def test_document_permission_filters_rule_catalog_and_saved_receipt(self):
        oid,_,_=self.material(official=True);rid=self.rule(document_id=oid)
        receipt=rules.execute(self.f.db,{**self.scope,'rule_id':rid},self.actor,'private-receipt',self.access)
        restricted=Access(principal='different-scope',scopes=('another_project',))
        listing=rules.catalog(self.f.db,self.f.sid,access=restricted)
        self.assertEqual(listing['documents'],[]);self.assertEqual(listing['rules'],[])
        with self.assertRaises(PermissionError):rules.get_receipt(self.f.db,receipt['receipt_id'],restricted)


if __name__=='__main__':unittest.main()
