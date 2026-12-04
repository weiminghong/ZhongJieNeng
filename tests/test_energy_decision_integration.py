"""Declared software-only workflow across rules, candidates and descendant reviews."""
import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch

from tests import test_energy_workflow as fixtures
from cecep_console import energy_comparisons as comparisons, energy_rules as rules, energy_strategies as strategies
from cecep_console.energy_store import digest, encoded, ident, opened
from cecep_console.energy_workflow import create_plan, mutate
from cecep_console.knowledge_core import Access, publish, upload
from cecep_console.storage import Store


class DecisionIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.EnergyFlow();self.f.setUp();self.actor='test:isolated-decision-integration';self.access=Access(principal=self.actor)
        self.env=patch.dict(os.environ,{'CECEP_ENERGY_KNOWLEDGE_DB_PATH':str(self.f.root/'knowledge.sqlite3'),'CECEP_KNOWLEDGE_ROOT':str(self.f.root/'originals'),'CECEP_KNOWLEDGE_EMBED_BACKEND':'','CECEP_KNOWLEDGE_EMBED_MODEL':''});self.env.start()
    def tearDown(self):self.env.stop();self.f.tearDown()

    def material(self):
        with Store(self.f.root/'knowledge.sqlite3') as store:
            store.initialize()
            metadata={'title':'显式软件集成测试资料，非企业或官方依据','issuer':'软件测试夹具','document_number':'','source_url':'','published_at':None,'effective_from':'2024-01-01','effective_to':None,'region':'NP15','market':'CAISO','scope':'energy_project','authority':'unverified','environment':'research','visibility':'internal'}
            source=upload(store,metadata,'explicit-fixture.txt','软件测试要求：固定来源、小时和预测版本；研究估算电量为明确功率乘原始区间时长，不执行申报、不计算净收益。'.encode(),self.actor,'只证明软件资料绑定与规则执行链','decision-doc-upload',self.access)
            vid=source['version']['id']
            for step in ('submit','approve','publish'):
                publish(store,vid,step,self.actor,'显式夹具技术核验，不是企业业务确认','decision-doc-'+step,self.access,confirmed=True)
            clause=store.db.execute('SELECT clause_id FROM knowledge_clause WHERE version_id=?',(vid,)).fetchone()[0]
        oid=ident('project_document')
        with opened(self.f.db,write=True) as c:
            c.execute('INSERT INTO energy_project_document VALUES(?,?,?,?,?)',(oid,self.f.sid,vid,metadata['title'],encoded({'role':'project_requirement','official_market_rule':False})))
        return oid,clause

    def stored_plan(self,pid):
        with opened(self.f.db) as c:
            row=c.execute('SELECT points_json,runs_json,evidence_json,analysis_json FROM energy_plan WHERE id=?',(pid,)).fetchone()
            return dict(row)

    def test_rule_comparison_manual_archive_review_and_descendant_impact(self):
        document,clause=self.material();body=dict(self.f.body,reason='显式软件集成验收初始研究方案')
        with opened(self.f.db) as c:
            original_predictions=[tuple(x) for x in c.execute('SELECT * FROM energy_prediction ORDER BY run_id,start_at')]
        original=create_plan(self.f.db,body,self.actor,'integration-create',llm=False)['plan_id']
        self.assertEqual(create_plan(self.f.db,body,self.actor,'integration-create',llm=False)['plan_id'],original)
        original_bytes=self.stored_plan(original);p=self.f.details(original);point=p['points'][2]
        scope={k:body[k] for k in ('source_id','day','cutoff','mode','context_key')}
        scope.update(plan_id=original,bundle_id=p['bundle_id'])
        rule_body={'source_id':self.f.sid,'name':'显式原区间研究电量程序','kind':'technical_check','program':'power_to_energy','project_document_id':document,
                   'definition':{'market':'CAISO','stage':'intraday','purpose':'核对固定原区间的研究估算电量','reason':'软件夹具原文支持已登记公式，不能当作官方市场核算','clause_id':clause}}
        rule=rules.register_rule(self.f.db,rule_body,self.actor,'integration-rule',self.access)['rule_id']
        self.assertEqual(rules.register_rule(self.f.db,rule_body,self.actor,'integration-rule',self.access)['rule_id'],rule)
        check_body={**scope,'rule_id':rule,'selected_start':point['start'],'inputs':{'power_mw':{'value':point['model_pv'],'unit':'MW','basis':'显式固定方案同点模型参考，不是企业实测'},'duration_h':{'value':1,'unit':'h','basis':'显式原始小时区间时长'}}}
        receipt=rules.execute(self.f.db,check_body,self.actor,'integration-execute',self.access)
        self.assertEqual(receipt['report']['execution']['state'],'succeeded');self.assertEqual(receipt['report']['execution']['outputs'][0]['value'],point['model_pv'])
        self.assertEqual(rules.execute(self.f.db,check_body,self.actor,'integration-execute',self.access)['receipt_id'],receipt['receipt_id'])
        binding=rules.bind_to_plan(self.f.db,receipt['receipt_id'],original,self.actor,'integration-bind','显式采用此同点研究计算回执',self.access)
        self.assertEqual(rules.bind_to_plan(self.f.db,receipt['receipt_id'],original,self.actor,'integration-bind','显式采用此同点研究计算回执',self.access),binding)
        saved_receipt=rules.get_receipt(self.f.db,receipt['receipt_id'],self.access)
        strategy_body={'source_id':self.f.sid,'name':'显式固定参考研究候选','origin':'research_reference','purpose':'intraday','program':'identity_reference','parameters':{},'project_document_id':document,
                       'definition':{'objective':'按原文要求保留固定参考作软件比较','decision_variables':['pv','price'],'triggers':['固定相同来源与原始小时'],'constraints':['不冒充企业A或最优交易'],'missing':['企业原预测和原策略未提供'],'next_actions':['人工核对后另存研究版本']},
                       'basis':{'kind':'document','description':'软件夹具原文要求保留固定参考，并非正式经营策略','section':clause}}
        strategy=strategies.register_strategy(self.f.db,strategy_body,self.actor,'integration-strategy')['strategy_id']
        comparison_body={**scope,'candidate_strategy_ids':[strategy],'observed_until':'2025-01-01T12:00:00Z','reason':'固定原方案技术候选和逐组缺项'}
        first_preview=comparisons.preview(self.f.db,comparison_body)
        first=comparisons.capture(self.f.db,{**comparison_body,'preview_hash':first_preview['snapshot_hash']},self.actor,'integration-comparison-original')
        self.assertTrue(first['candidates']);self.assertTrue(all(g['status']=='missing' for g in first['groups']));self.assertIsNone(first['money']['value'])
        self.assertEqual(comparisons.capture(self.f.db,{**comparison_body,'preview_hash':first_preview['snapshot_hash']},self.actor,'integration-comparison-original')['id'],first['id'])
        immutable_comparison=comparisons.get(self.f.db,first['id'])
        changes={**body,'reason':'显式软件验收人工功率参考另存','changes':[{'start':point['start'],'pv':point['pv']+1}]}
        child=mutate(self.f.db,'revise',original,changes,self.actor,'integration-child')['plan_id']
        self.assertEqual(mutate(self.f.db,'revise',original,changes,self.actor,'integration-child')['plan_id'],child)
        child_point=self.f.details(child)['points'][5]
        second_change={**body,'reason':'显式软件验收人工价格参考另存','changes':[{'start':child_point['start'],'price':child_point['price']+2}]}
        descendant=mutate(self.f.db,'revise',child,second_change,self.actor,'integration-descendant')['plan_id']
        self.assertEqual(self.stored_plan(original),original_bytes)
        p=self.f.details(descendant);self.assertEqual(p['parent_id'],child);self.assertEqual(self.f.details(child)['parent_id'],original)
        later_body={**comparison_body,'plan_id':descendant,'reason':'固定人工后代版本和真实研究C参考'}
        later=comparisons.capture(self.f.db,later_body,self.actor,'integration-comparison-descendant')
        self.assertEqual([g['status'] for g in later['groups']],['missing','missing','available'])
        archive_body={**body,'confirmed':True,'reason':'显式软件隔离归档，不是生产业务确认'}
        mutate(self.f.db,'archive',descendant,archive_body,self.actor,'integration-archive')
        mutate(self.f.db,'archive',descendant,archive_body,self.actor,'integration-archive')
        reviewed=mutate(self.f.db,'review',descendant,{**body,'observed_until':'2025-01-01T12:00:00Z'},self.actor,'integration-review')['review_id']
        confirm_body={**body,'confirmed':True,'kind':'uncertain','reason':'仅记录软件夹具共同样本的研究意见','text':'本夹具人工变更不证明策略有效，后续仍需核对适用范围。'}
        mutate(self.f.db,'confirm_review',reviewed,confirm_body,self.actor,'integration-experience')
        mutate(self.f.db,'confirm_review',reviewed,confirm_body,self.actor,'integration-experience')
        # A read-only inspection of another plan creates no adoption edge.
        unrelated=create_plan(self.f.db,body,self.actor,'integration-unrelated',llm=False)['plan_id']
        rules.execute(self.f.db,{**scope,'plan_id':unrelated,'bundle_id':self.f.details(unrelated)['bundle_id'],'rule_id':rule,'selected_start':point['start'],'inputs':check_body['inputs']},self.actor,'integration-unbound-inspection',self.access)
        before=self.f.details(descendant);archive_hash=before['archive']['snapshot_hash']
        self.assertEqual(archive_hash,digest({k:before[k] for k in ('points','runs','evidence','analysis')}))
        experience=before['reviews'][0]['experience'];self.assertEqual(experience['kind'],'uncertain')
        with opened(self.f.db) as c:
            self.assertEqual(c.execute('SELECT count(*) FROM energy_rule_plan_use WHERE plan_id=?',(descendant,)).fetchone()[0],0)
            self.assertEqual(c.execute('SELECT count(*) FROM energy_rule_plan_use WHERE plan_id=?',(original,)).fetchone()[0],1)
        withdraw_body={'source_id':self.f.sid,'reason':'显式软件测试原规则撤回，核对后代影响链'}
        changed=rules.withdraw_rule(self.f.db,rule,withdraw_body,self.actor,'integration-withdraw',self.access)
        self.assertEqual(rules.withdraw_rule(self.f.db,rule,withdraw_body,self.actor,'integration-withdraw',self.access)['event_id'],changed['event_id'])
        impacts=rules.list_impacts(self.f.db,self.f.sid,access=self.access)
        self.assertEqual(impacts['total'],4);self.assertEqual({i['plan_id'] for i in impacts['items']},{original,child,descendant})
        self.assertTrue(any(i['plan_id']==descendant and i['experience_id']==experience['id'] for i in impacts['items']))
        graph=rules.relationships(self.f.db,receipt['receipt_id'],self.access)
        self.assertEqual(graph['impact_total'],4)
        self.assertFalse(graph['inferred_relations']);self.assertFalse(graph['impact_graph_truncated'])
        self.assertEqual(sum(n['kind']=='review_task' for n in graph['nodes']),4)
        self.assertTrue(any(e['relation']=='关联原复盘经验' for e in graph['edges']))
        for impact in impacts['items']:
            note={'source_id':self.f.sid,'decision':'reviewed','reason':'显式核对影响关系，原归档和经验原文不变'}
            result=rules.resolve_impact(self.f.db,impact['id'],note,self.actor,'integration-review-impact-'+impact['id'],self.access)
            self.assertEqual(rules.resolve_impact(self.f.db,impact['id'],note,self.actor,'integration-review-impact-'+impact['id'],self.access),result)
        self.assertTrue(all(i['state']=='reviewed' for i in rules.list_impacts(self.f.db,self.f.sid,access=self.access)['items']))
        self.assertEqual(rules.get_receipt(self.f.db,receipt['receipt_id'],self.access),saved_receipt)
        self.assertEqual(rules.preview(self.f.db,check_body,self.access)['applicability']['state'],'not_applicable')
        self.assertEqual(comparisons.get(self.f.db,first['id']),immutable_comparison)
        self.assertEqual(self.f.details(descendant),before);self.assertEqual(self.stored_plan(original),original_bytes)
        with opened(self.f.db) as c:
            self.assertEqual([tuple(x) for x in c.execute('SELECT * FROM energy_prediction ORDER BY run_id,start_at')],original_predictions)
            self.assertEqual(c.execute('SELECT count(*) FROM energy_rule_impact_action').fetchone()[0],4)
            self.assertEqual(c.execute('SELECT count(*) FROM energy_rule_event WHERE rule_id=?',(rule,)).fetchone()[0],1)
            self.assertEqual(c.execute('SELECT count(*) FROM energy_experience').fetchone()[0],1)
            self.assertFalse(c.execute('PRAGMA foreign_key_check').fetchall())
        output=os.environ.get('CECEP_DECISION_INTEGRATION_RECEIPT')
        if output:
            target=Path(output).resolve();self.assertTrue(target.is_relative_to((Path.cwd()/'runtime').resolve()));target.parent.mkdir(parents=True,exist_ok=True)
            target.write_text(json.dumps({'production':False,'data':'explicit_software_fixture','status':'passed','plan_chain':[original,child,descendant],'rule_id':rule,'receipt_id':receipt['receipt_id'],'comparison_ids':[first['id'],later['id']],'review_id':reviewed,'experience_id':experience['id'],'impact_count':4,'archive_hash_preserved':archive_hash,'prediction_rows_unchanged':len(original_predictions),'checks':['explicit_receipt_adoption','recursive_parent_dependency','uncertain_experience_impact','unbound_plan_excluded','idempotent_writes','old_comparison_receipt_archive_and_predictions_preserved']},ensure_ascii=False,indent=2),encoding='utf-8')


if __name__=='__main__':unittest.main()
