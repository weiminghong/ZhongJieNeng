"""Simulation business loop with explicit software native fixtures, not weights."""
import json
import unittest

from tests import test_energy_simulation as fixtures
from cecep_console import energy_simulation as simulation,energy_workflow as workflow
from cecep_console.energy_context import bundle_context
from cecep_console.energy_simulation_effects import adoption_map
from cecep_console.energy_store import opened,digest


class SimulationBusinessTests(unittest.TestCase):
    def setUp(self):
        self.flow=fixtures.LastDaySimulationTests(methodName='runTest');self.flow.setUp()
        self.f=self.flow.f;self.flow.ready_software_models();self.started=self.flow.begin()
        self.flow.execute(self.started['job_id'],self.native)
    def tearDown(self):self.flow.tearDown()
    @staticmethod
    def native(model,root,matrix):
        return [100.+v[0] if model['module']=='pv_day' else 20. if model['module']=='price_day' else -3. if model['module']=='pv_update' else 2. for v in matrix]
    def ctx(self):
        with opened(self.f.db) as c:return simulation.current_context(c,self.started['session_id'])
    def make(self):
        ctx=self.ctx();body={k:ctx[k] for k in ('source_id','day','cutoff','mode','context_key','bundle_id')}
        body.update(purpose='day_ahead',reason='仅保存本轮实际软件调用的隔离测试方案')
        result=workflow.create_plan(self.f.db,body,self.f.actor,'test-fixed-sim-plan',llm=False)
        with opened(self.f.db) as c:return workflow.plan_detail(c,result['plan_id'])
    def payload(self,p,**extra):
        return dict(source_id=p['source_id'],day=p['day'],cutoff=p['cutoff_at'],mode=p['mode'],expected_simulation_revision=p['simulation']['current_revision'],**extra)
    def step(self):
        self.flow.advance()
        with opened(self.f.db) as c:s=simulation.get_state(c,self.started['session_id'])
        self.flow.execute(s['job_id'],self.native)

    def test_fixed_plan_uses_own_native_runs_and_disclosed_evidence(self):
        p=self.make()
        self.assertTrue(p['analysis']['simulated_adoption']);self.assertEqual(p['analysis']['simulation_basis']['scope']['simulation_id'],self.started['session_id'])
        self.assertEqual(len(p['points']),24)
        self.assertTrue(all(not x['manual'] for x in p['points']))
        with opened(self.f.db) as c:
            fixed=bundle_context(c,p['bundle_id'])
            for rid in p['runs'].values():
                if rid:self.assertEqual(json.loads(c.execute('SELECT input_json FROM energy_run WHERE id=?',(rid,)).fetchone()[0])['session_id'],self.started['session_id'])
        self.assertTrue(all(x['values'].get('solar_actual_mw') is None for x in fixed['points']))

    def test_manual_delta_requires_new_analysis_before_confirmation(self):
        p=self.make();body=self.payload(p,reason='人工隔离修改并保留原模型',changes=[{'start':p['points'][0]['start'],'pv':p['points'][0]['pv']+1}])
        result=workflow.mutate(self.f.db,'revise',p['id'],body,self.f.actor,'test-sim-manual-version')
        with opened(self.f.db) as c:
            child=workflow.plan_detail(c,result['plan_id']);old=workflow.plan_detail(c,p['id'])
        manual=child['points'][0]['manual']['pv']
        self.assertEqual(manual['previous_adopted_value'],p['points'][0]['pv']);self.assertEqual(manual['adopted_change'],1.)
        self.assertEqual(digest(old['points']),digest(p['points']))
        with self.assertRaisesRegex(ValueError,'新分析'):
            workflow.mutate(self.f.db,'archive',child['id'],self.payload(child,confirmed=True,reason='不能跳过新采用值研判'),self.f.actor,'test-stale-sim-archive')

    def test_clock_progress_blocks_stale_and_past_edits(self):
        p=self.make();self.step();self.step()
        with self.assertRaisesRegex(ValueError,'时钟已变化'):
            workflow.mutate(self.f.db,'revise',p['id'],self.payload(p,reason='隔离过期上下文校验',changes=[{'start':p['points'][0]['start'],'pv':1.}]),self.f.actor,'test-sim-stale-clock')
        with opened(self.f.db) as c:p=workflow.plan_detail(c,p['id'])
        with self.assertRaisesRegex(ValueError,'已经过去'):
            workflow.mutate(self.f.db,'revise',p['id'],self.payload(p,reason='隔离过去时段校验',changes=[{'start':p['points'][0]['start'],'pv':1.}]),self.f.actor,'test-sim-past-edit')

    def test_archive_maps_only_confirmed_future_hours_and_preserves_snapshot(self):
        p=self.make();workflow.mutate(self.f.db,'archive',p['id'],self.payload(p,confirmed=True,reason='软件夹具确认当前采用版本'),self.f.actor,'test-sim-explicit-archive')
        self.step();self.step()
        with opened(self.f.db) as c:
            p=workflow.plan_detail(c,p['id']);mapping=adoption_map(c,self.started['session_id'])
            before=c.execute('SELECT snapshot_hash FROM energy_archive WHERE plan_id=?',(p['id'],)).fetchone()[0]
        result=workflow.mutate(self.f.db,'revise',p['id'],self.payload(p,reason='仅另存未来时段人工候选',changes=[{'start':p['points'][2]['start'],'pv':99.}]),self.f.actor,'test-future-after-archive')
        self.assertNotEqual(result['plan_id'],p['id']);self.assertEqual(mapping[p['points'][0]['start']]['plan_id'],p['id'])
        with opened(self.f.db) as c:self.assertEqual(before,c.execute('SELECT snapshot_hash FROM energy_archive WHERE plan_id=?',(p['id'],)).fetchone()[0])

    def test_review_rejects_future_actuals_and_appends_fixed_observations(self):
        p=self.make();workflow.mutate(self.f.db,'archive',p['id'],self.payload(p,confirmed=True,reason='软件夹具归档用于观察配对'),self.f.actor,'test-sim-review-archive')
        with self.assertRaisesRegex(ValueError,'未来实际'):
            workflow.mutate(self.f.db,'review',p['id'],self.payload(p,observed_until=p['coverage_end']),self.f.actor,'test-sim-future-review')
        self.step();self.step()
        with opened(self.f.db) as c:p=workflow.plan_detail(c,p['id'])
        first=workflow.mutate(self.f.db,'review',p['id'],self.payload(p,observed_until=p['simulation']['current_business_time']),self.f.actor,'test-sim-first-review')
        with opened(self.f.db) as c:
            row=c.execute('SELECT samples_json FROM energy_review WHERE id=?',(first['review_id'],)).fetchone()[0]
            self.assertEqual(sum(x['pv_actual'] is not None for x in json.loads(row)),1)
        self.step()
        with opened(self.f.db) as c:p=workflow.plan_detail(c,p['id'])
        second=workflow.mutate(self.f.db,'review',p['id'],self.payload(p,observed_until=p['simulation']['current_business_time']),self.f.actor,'test-sim-second-review')
        self.assertNotEqual(first['review_id'],second['review_id'])
        with opened(self.f.db) as c:self.assertEqual(row,c.execute('SELECT samples_json FROM energy_review WHERE id=?',(first['review_id'],)).fetchone()[0])


if __name__=='__main__':unittest.main()
