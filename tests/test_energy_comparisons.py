"""Fixed-object comparisons; numeric examples are declared software fixtures."""
import json
import sqlite3
import unittest

from tests import test_energy_workflow as fixtures
from tests.test_energy_strategies import strategy_body, enterprise_fixture
from cecep_console import energy_comparisons as comparisons, energy_strategies as strategies
from cecep_console.energy_store import opened, ident, now, encoded
from cecep_console.energy_workflow import mutate
from cecep_console.energy_context import bundle_context


class ComparisonTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.EnergyFlow();self.f.setUp();self.actor='test:comparison-author';self.pid=self.f.plan()
    def tearDown(self):self.f.tearDown()
    def body(self,pid=None,**changes):return {**self.f.body,'plan_id':pid or self.pid,**changes}
    def manual(self,pid=None):
        pid=pid or self.pid;p=self.f.details(pid);point=p['points'][2]
        return mutate(self.f.db,'revise',pid,{**self.f.body,'changes':[{'start':point['start'],'pv':point['pv']+1}],'reason':'显式测试人工参考另存'},self.actor,'manual-'+pid)['plan_id']
    def enterprise(self):
        forecast=enterprise_fixture(self.f);self.pid=self.f.plan(key='enterprise-new-plan')
        body=strategy_body(self.f,origin='enterprise',document_id='fixture-enterprise-policy',basis={'kind':'document','description':'显式企业软件夹具原策略依据'})
        strategy=strategies.register_strategy(self.f.db,body,self.actor,'enterprise-original-policy')['strategy_id']
        return forecast,strategy

    def test_missing_enterprise_groups_do_not_empty_real_technical_candidates(self):
        report=comparisons.preview(self.f.db,self.body())
        self.assertEqual([c['key'] for c in report['candidates']],['baseline','updated','current'])
        self.assertTrue(all(c['points'] for c in report['candidates']));self.assertTrue(all(g['status']=='missing' for g in report['groups']))
        self.assertFalse(report['money']['available']);self.assertIsNone(report['money']['value']);self.assertIn('CAISO',report['groups'][0]['missing'][0])
        self.assertEqual(report['candidates'][0]['metrics']['price']['mae'],3)
        self.assertEqual(report['candidates'][1]['metrics']['price']['mae'],1)

    def test_independent_declared_rule_candidate_changes_only_reference(self):
        params={'pv_max':{'value':25,'unit':'MW','basis':'显式软件研究假设上界','kind':'assumption'}}
        oid=strategies.register_strategy(self.f.db,strategy_body(self.f,program='bounded_reference',parameters=params),self.actor,'candidate-policy')['strategy_id']
        report=comparisons.preview(self.f.db,self.body(candidate_strategy_ids=[oid]));candidate=report['candidates'][-1]
        self.assertTrue(candidate['distinct']);self.assertEqual(candidate['points'][-1]['pv'],25)
        self.assertEqual(self.f.details(self.pid)['points'][-1]['pv'],41)
        self.assertEqual(candidate['definition']['parameters']['pv_max']['basis'],params['pv_max']['basis'])
        saved=comparisons.capture(self.f.db,self.body(candidate_strategy_ids=[oid],reason='保存独立规则候选来源'),self.actor,'capture-candidate-rule')
        with opened(self.f.db,write=True) as c:
            row=c.execute('SELECT strategy_id FROM energy_comparison_candidate WHERE snapshot_id=? AND candidate_key=?',(saved['id'],'strategy:'+oid)).fetchone();self.assertEqual(row['strategy_id'],oid)
            self.assertEqual(c.execute('SELECT count(*) FROM energy_comparison_candidate WHERE snapshot_id=?',(saved['id'],)).fetchone()[0],4)
            with self.assertRaises(sqlite3.IntegrityError):c.execute('DELETE FROM energy_comparison_candidate WHERE snapshot_id=?',(saved['id'],))
        self.assertEqual(saved['calculation_protocol']['version'],'1.0');self.assertEqual(saved['candidates'][0]['definition']['program_version'],'1.0')

    def test_real_manual_version_can_supply_research_c_but_not_enterprise_a(self):
        pid=self.manual();report=comparisons.preview(self.f.db,self.body(pid))
        a,b,c=report['groups'];self.assertEqual(c['status'],'available');self.assertEqual(c['definition']['program_name'],'按固定人工版本采用');self.assertEqual(a['status'],'missing');self.assertEqual(b['status'],'missing')
        self.assertEqual(c['points'][2]['pv'],21);self.assertIn('非正式交易',c['definition']['rule_kind'])
        with self.assertRaisesRegex(ValueError,'尚未作为'):
            strategies.register_strategy(self.f.db,strategy_body(self.f,origin='project_agent',program='bounded_reference',parameters={'pv_max':{'value':5,'unit':'MW','basis':'尚未被原方案采用的假设','kind':'assumption'}},basis={'kind':'saved_plan','description':'已有人工方案但未采用该新边界','plan_id':pid}),self.actor,'unadopted-agent-rule')

    def test_three_groups_use_same_enterprise_rule_and_matched_actuals(self):
        forecast,strategy=self.enterprise();pid=self.manual();report=comparisons.preview(self.f.db,self.body(pid,strategy_ids={'A':strategy,'B':strategy},enterprise_forecast=forecast,observed_until='2025-01-02T00:00:00Z'))
        self.assertTrue(all(g['status']=='available' for g in report['groups']))
        ba,cb,ca=report['comparisons'];self.assertEqual(ba['key'],'B-A');self.assertEqual(ba['metrics']['pv']['count'],23);self.assertEqual(ba['metrics']['pv']['left_mae'],2);self.assertEqual(ba['metrics']['pv']['right_mae'],10);self.assertEqual(ba['metrics']['pv']['mae_delta'],-8)
        self.assertEqual(cb['metrics']['price']['mae_delta'],1);self.assertEqual(cb['points'][2]['price_delta'],-1)
        self.assertEqual(ca['metrics']['pv']['count'],23);self.assertIsNone(report['money']['value'])
        for pair in report['comparisons']:
            for metric in pair['metrics'].values():
                if metric['count']:self.assertAlmostEqual(metric['mae_delta'],metric['left_mae']-metric['right_mae'])

    def test_external_or_different_policy_cannot_be_relabelled_a_b(self):
        technical=strategies.register_strategy(self.f.db,strategy_body(self.f),self.actor,'technical-not-enterprise')['strategy_id']
        with self.assertRaisesRegex(ValueError,'企业原策略'):comparisons.preview(self.f.db,self.body(strategy_ids={'A':technical}))
        forecast,strategy=self.enterprise()
        different=strategies.register_strategy(self.f.db,strategy_body(self.f,name='另一个策略登记版本',origin='enterprise',document_id='fixture-enterprise-policy',basis={'kind':'document','description':'显式企业软件夹具原策略依据'}),self.actor,'other-enterprise-policy')['strategy_id']
        with self.assertRaisesRegex(ValueError,'完全相同'):comparisons.preview(self.f.db,self.body(strategy_ids={'A':strategy,'B':different},enterprise_forecast=forecast))
        report=comparisons.preview(self.f.db,self.body(strategy_ids={'A':strategy},enterprise_forecast={**forecast,'power_field':'solar_actual_mw'}))
        self.assertEqual(report['groups'][0]['status'],'missing');self.assertIn('外部CAISO',report['groups'][0]['missing'][0])
        wrong_unit=comparisons.preview(self.f.db,self.body(strategy_ids={'A':strategy},enterprise_forecast={**forecast,'power_field':'test_enterprise_price'}))
        self.assertEqual(wrong_unit['groups'][0]['status'],'missing');self.assertIn('单位',wrong_unit['groups'][0]['missing'][0])

    def test_observed_until_is_separate_and_masks_future_actuals(self):
        report=comparisons.preview(self.f.db,self.body(observed_until='2025-01-01T10:00:00Z'))
        self.assertEqual(report['scope']['cutoff'],self.f.body['cutoff']);self.assertEqual(report['candidates'][1]['metrics']['price']['count'],10)
        self.assertTrue(all(x['pv'] is None and x['price'] is None for x in report['actuals'][10:]))
        early=comparisons.preview(self.f.db,self.body(observed_until='2024-12-31T23:00:00Z'))
        self.assertEqual(early['candidates'][1]['metrics']['price']['count'],0);self.assertIsNone(early['candidates'][1]['metrics']['price']['mae']);self.assertEqual(len(early['candidates'][1]['points']),24)

    def test_research_corrected_power_never_becomes_comparison_truth(self):
        from cecep_console import energy_ingest
        from cecep_console.energy_views import context
        preview=energy_ingest.preview_correction(self.f.db,{'source_id':self.f.sid,'reason':'明确软件研究输入，不作独立实绩','changes':[{'start':'2025-01-01T10:00:00Z','field':'solar_actual_mw','value':999,'reason':'研究派生值与独立实际必须分离'}]},self.actor,'role-correction-preview')
        result=energy_ingest.confirm(self.f.db,preview['preview_id'],{'confirmed':True,'preview_hash':preview['preview_hash'],'base_source_id':self.f.sid,'reason':'软件研究版本，不替换真实原件'},self.actor,'role-correction-confirm')
        with opened(self.f.db) as c:
            ctx=context(c,result['new_source_id'],'2025-01-01','2025-01-02T00:00:00Z','reconstruction')
            actuals=comparisons._actuals(c,ctx,{'observed_until':'2025-01-02T00:00:00+00:00','mode':'reconstruction','purpose':'intraday'},None)
        self.assertEqual(next(p for p in ctx['points'] if p['start'][11:13]=='10')['values']['solar_actual_mw'],999)
        self.assertIsNone(next(v for t,v in actuals.items() if t[11:13]=='10')['pv'])
        self.assertEqual(next(v for t,v in actuals.items() if t[11:13]=='10')['price'],22)

    def test_missing_enterprise_price_only_blocks_corresponding_quantity(self):
        forecast,strategy=self.enterprise();forecast.pop('price_field')
        report=comparisons.preview(self.f.db,self.body(strategy_ids={'A':strategy},enterprise_forecast=forecast))
        a,b,_=report['groups'];self.assertEqual(a['status'],'partial');self.assertEqual(b['status'],'partial');self.assertTrue(a['points']);self.assertIn('价格参考',a['missing'][0]);self.assertGreater(report['comparisons'][0]['metrics']['pv']['count'],0);self.assertEqual(report['comparisons'][0]['metrics']['price']['count'],0)

    def test_capture_replay_is_idempotent_and_immutable_after_new_manual_version(self):
        pid=self.manual();body=self.body(pid,reason='保存明确比较快照')
        preview=comparisons.preview(self.f.db,body);body['preview_hash']=preview['snapshot_hash'];saved=comparisons.capture(self.f.db,body,self.actor,'comparison-create')
        self.assertEqual(comparisons.capture(self.f.db,body,self.actor,'comparison-create'),saved)
        original=comparisons.get(self.f.db,saved['id']);self.manual(pid)
        self.assertEqual(comparisons.get(self.f.db,saved['id']),original);self.assertEqual(original['scope']['plan_id'],pid)
        with opened(self.f.db,write=True) as c:
            with self.assertRaises(sqlite3.IntegrityError):c.execute("UPDATE energy_comparison_snapshot SET observed_until='later' WHERE id=?",(saved['id'],))
        with self.assertRaises(ValueError):comparisons.capture(self.f.db,body,'other-actor','comparison-create')

    def test_wrong_preview_hash_or_cross_context_rejected_without_partial_writes(self):
        with self.assertRaisesRegex(ValueError,'预览已变化'):comparisons.capture(self.f.db,self.body(reason='错误旧预览保存',preview_hash='stale'),self.actor,'stale-preview')
        for change in ({'day':'2025-01-02'},{'cutoff':'2025-01-01T12:00:00Z'},{'purpose':'day_ahead'},{'context_key':'stale'},{'plan_id':{}},{'bundle_id':{'source':'wrong'}}):
            with self.assertRaises(ValueError):comparisons.preview(self.f.db,self.body(**change))
        with opened(self.f.db) as c:self.assertEqual(c.execute('SELECT count(*) FROM energy_comparison_snapshot').fetchone()[0],0)

    def test_append_new_model_run_does_not_retarget_fixed_plan(self):
        before=comparisons.preview(self.f.db,self.body())
        with opened(self.f.db,write=True) as c:
            row=dict(c.execute("SELECT * FROM energy_run WHERE source_id=? AND module='pv_day' AND day='2025-01-01' LIMIT 1",(self.f.sid,)).fetchone());row.update(id=ident('run'),created_at=now(),request_key='future-different-run')
            c.execute('INSERT INTO energy_run VALUES('+','.join('?' for _ in row)+')',list(row.values()));c.execute('INSERT INTO energy_prediction VALUES(?,?,?,?,?,?,?,?,?)',(row['id'],'2025-01-01T00:00:00+00:00','2025-01-01T01:00:00+00:00',999,None,None,999,None,None))
        after=comparisons.preview(self.f.db,self.body());self.assertEqual(before,after);self.assertNotEqual(after['candidates'][0]['points'][0]['pv'],999)

    def test_review_comparison_uses_exact_saved_snapshot_not_later_observation(self):
        pid=self.manual();mutate(self.f.db,'archive',pid,{**self.f.body,'confirmed':True,'reason':'显式测试固定版本归档'},self.actor,'archive-for-comparison')
        review=mutate(self.f.db,'review',pid,{**self.f.body,'observed_until':'2025-01-01T10:00:00Z'},self.actor,'review-before-noon')['review_id']
        body=self.body(pid,review_id=review);report=comparisons.preview(self.f.db,body);self.assertEqual(report['candidates'][1]['metrics']['price']['count'],10);self.assertEqual(report['source_of_actual'],'固定已存复盘')
        saved=comparisons.capture(self.f.db,{**body,'reason':'保存归档共同范围比较'},self.actor,'save-review-comparison')
        mutate(self.f.db,'review',pid,{**self.f.body,'observed_until':'2025-01-02T00:00:00Z'},self.actor,'review-whole-day')
        self.assertEqual(comparisons.get(self.f.db,saved['id'])['candidates'][1]['metrics']['price']['count'],10)
        with self.assertRaisesRegex(ValueError,'原实绩截止'):comparisons.preview(self.f.db,{**body,'observed_until':'2025-01-02T00:00:00Z'})

    def test_risk_treatment_records_bind_real_evidence_and_append(self):
        p=self.f.details(self.pid);fact=next(x for x in p['evidence'] if x['kind']=='relationship')
        body={**self.f.body,'plan_id':self.pid,'evidence_id':fact['id'],'state':'noted','treatment':'继续核对同点差量与实际','clear_condition':'共同范围配对核对后再判断','reason':'记录显式研究处理建议'}
        first=comparisons.record_risk_action(self.f.db,body,self.actor,'risk-record');self.assertEqual(comparisons.record_risk_action(self.f.db,body,self.actor,'risk-record'),first)
        with self.assertRaisesRegex(ValueError,'先记录'):comparisons.record_risk_action(self.f.db,{**body,'state':'resolved','clearance_evidence':[fact['id']]},self.actor,'risk-auto-resolve')
        second=comparisons.record_risk_action(self.f.db,{**body,'parent_id':first['id'],'state':'resolved','clearance_evidence':[fact['id']],'reason':'人工核对已有依据后的处理记录'},self.actor,'risk-followup')
        actions=comparisons.risk_actions(self.f.db,self.pid);self.assertEqual(actions['total'],2);self.assertEqual(actions['items'][0]['id'],second['id']);self.assertIn('不表示',actions['items'][0]['payload']['assessment'])
        with self.assertRaises(ValueError):comparisons.record_risk_action(self.f.db,{**body,'evidence_id':'invented'},self.actor,'unbound-risk')

    def test_list_has_five_items_per_page_and_keeps_plan_scope(self):
        for i in range(6):comparisons.capture(self.f.db,self.body(observed_until='2025-01-01T'+str(i+1).zfill(2)+':00:00Z',reason='显式不同实绩截止比较'),self.actor,'capture-list-'+str(i))
        first=comparisons.list_snapshots(self.f.db,self.f.sid,plan_id=self.pid);self.assertEqual(len(first['items']),5);self.assertEqual(first['pages'],2)
        last=comparisons.list_snapshots(self.f.db,self.f.sid,plan_id=self.pid,page=99);self.assertEqual(len(last['items']),1);self.assertEqual(last['page'],1);self.assertEqual(last['items'][0]['scope']['plan_id'],self.pid)

    def test_strict_comparison_does_not_promote_recorded_values(self):
        with opened(self.f.db,write=True) as c:
            bid=ident('bundle');c.execute('INSERT INTO energy_bundle VALUES(?,?,?,?,?,?,?,?,?)',(bid,now(),self.actor,self.f.sid,'2025-01-01',self.f.body['cutoff'],'strict','intraday','strict-fixture-bundle'))
            for module in ('pv_day','pv_update','price_day','price_update'):c.execute('INSERT INTO energy_bundle_module VALUES(?,?,?,?,?)',(bid,module,None,'missing','显式严格时点软件夹具'))
            ctx=bundle_context(c,bid)
        body={k:ctx[k] for k in ('source_id','day','cutoff','mode','context_key','bundle_id')};report=comparisons.preview(self.f.db,body)
        self.assertTrue(all(c['status']=='missing' for c in report['candidates']));self.assertTrue(all(p['pv'] is None and p['price'] is None for p in report['actuals']))


if __name__=='__main__':unittest.main()
