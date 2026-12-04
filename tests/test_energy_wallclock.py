"""Real Beijing daily pacing. Native numeric calls below are explicit fixtures."""
import json
import unittest
from unittest.mock import patch

from tests import test_energy_simulation as fixtures
from cecep_console import energy_simulation as simulation
from cecep_console.energy_wallclock import clock,POLICY
from cecep_console.energy_store import opened
from cecep_console.knowledge_core import Access


class WallClockTests(unittest.TestCase):
    def setUp(self):
        self.flow=fixtures.LastDaySimulationTests(methodName='runTest');self.flow.setUp();self.f=self.flow.f
        self.flow.ready_software_models()
    def tearDown(self):self.flow.tearDown()
    @staticmethod
    def native(model,root,matrix):return [100. if model['module']=='pv_day' else 20. if model['module']=='price_day' else -2. if model['module']=='pv_update' else 1. for _ in matrix]
    def begin(self,at):
        with patch('cecep_console.energy_simulation.now',return_value=at):
            return simulation.start(self.f.db,{'source_id':self.f.sid},self.f.actor,'wall-start-'+at)
    def tick(self,at):
        with patch('cecep_console.energy_simulation.now',return_value=at),patch('cecep_console.energy_runtime.task_access',return_value=Access(principal=self.f.actor)):
            return simulation.tick(self.f.db)
    def state(self,sid):
        with opened(self.f.db) as c:return simulation.get_state(c,sid)

    def test_real_beijing_mapping_keeps_native_utc_source_labels(self):
        value=clock('2025-12-31','2026-12-04T15:37:12Z')
        self.assertEqual(value['cycle_day'],'2026-12-04');self.assertEqual(value['beijing_now'],'2026-12-04T23:37:12+08:00')
        self.assertEqual(value['source_batch'],'2025-12-31T23:00:00+00:00')
        self.assertEqual(value['next_update_at'],'2026-12-05T00:00:00+08:00')

    def test_first_start_calls_current_hour_directly_without_forging_earlier_updates(self):
        first=self.begin('2026-12-04T09:37:00Z');sid=first['session_id']
        with opened(self.f.db) as c:self.assertEqual(simulation.get_session(c,sid)['clock_policy'],POLICY)
        self.flow.execute(first['job_id'],self.native)
        self.assertEqual(self.tick('2026-12-04T09:38:00Z')['submitted'],1)
        state=self.state(sid);self.assertEqual(state['business_time'],'2025-01-02T17:00:00+00:00')
        self.flow.execute(state['job_id'],self.native)
        with opened(self.f.db) as c:
            points=list(c.execute('SELECT start_at FROM energy_prediction WHERE run_id=?',(self.state(sid)['runs']['pv_update'],)))
        self.assertEqual([r[0] for r in points],['2025-01-02T17:00:00+00:00'])
        self.assertEqual(self.tick('2026-12-04T09:59:59Z')['submitted'],0)
        self.assertEqual(self.tick('2026-12-04T10:00:00Z')['submitted'],1)
        self.assertEqual(self.state(sid)['business_time'],'2025-01-02T18:00:00+00:00')

    def test_midnight_creates_one_fresh_cycle_for_same_last_source_day(self):
        first=self.begin('2026-12-04T15:58:00Z');self.flow.execute(first['job_id'],self.native)
        self.tick('2026-12-04T15:59:00Z');old=self.state(first['session_id']);self.flow.execute(old['job_id'],self.native)
        old_runs=self.state(first['session_id'])['runs']
        self.tick('2026-12-04T16:00:00Z')
        with opened(self.f.db) as c:
            current=simulation.latest_session(c,self.f.sid)
            self.assertNotEqual(current['id'],first['session_id']);self.assertEqual(current['cycle_day'],'2026-12-05')
            self.assertEqual(current['day'],'2025-01-02');self.assertEqual(simulation.get_state(c,current['id'])['runs'],{})
            self.assertEqual(simulation.get_state(c,first['session_id'])['runs'],old_runs)
        self.tick('2026-12-04T16:00:02Z')
        with opened(self.f.db) as c:self.assertEqual(c.execute('SELECT count(*) FROM energy_action WHERE kind=?',(simulation.SESSION,)).fetchone()[0],2)

    def test_current_observations_follow_wall_clock_even_when_model_has_not_completed(self):
        first=self.begin('2026-12-04T09:37:00Z')
        with patch('cecep_console.energy_simulation.now',return_value='2026-12-04T09:37:00Z'):
            with opened(self.f.db) as c:ctx=simulation.current_context(c,first['session_id'])
        self.assertEqual(ctx['cutoff'],'2025-01-02T17:00:00+00:00')
        self.assertEqual(sum(p['field_availability']['solar_actual_mw']['available'] for p in ctx['points']),17)
        self.assertTrue(all(p['predictions']['pv_day'] is None for p in ctx['points']))
        future=ctx['points'][20];self.assertIsNone(future['pv_comparison']);self.assertTrue(future['field_availability']['dam_lmp']['available'])

    def test_ready_baseline_can_form_partial_plan_before_intraday_call_finishes(self):
        from cecep_console.energy_simulation_plan import make_plan_input
        at='2026-12-04T09:37:00Z';first=self.begin(at);self.flow.execute(first['job_id'],self.native)
        with patch('cecep_console.energy_simulation.now',return_value=at):
            with opened(self.f.db) as c:ctx=simulation.current_context(c,first['session_id'])
            plan=make_plan_input(ctx,'intraday')
        self.assertEqual(ctx['simulation']['business_time'],ctx['cutoff'])
        self.assertEqual(ctx['simulation']['current_business_time'],'2025-01-02T17:37:00+00:00')
        self.assertTrue(plan['valid_point_count']);self.assertEqual(next(x for x in plan['coverage'] if x['key']=='pv_update')['state'],'missing')
        self.assertEqual(ctx['simulation']['prediction_input_cutoff'],'2025-01-01T12:00:00+00:00')

    def test_old_cycle_raw_and_context_keep_same_complete_observations(self):
        from cecep_console.energy_simulation_views import raw_detail
        first=self.begin('2026-12-04T15:55:00Z');self.flow.execute(first['job_id'],self.native)
        self.tick('2026-12-04T16:00:00Z')
        with patch('cecep_console.energy_simulation.now',return_value='2026-12-04T16:02:00Z'):
            with opened(self.f.db) as c:
                ctx=simulation.current_context(c,first['session_id'])
                raw=raw_detail(c,first['session_id'],'2025-01-02T10:00:00Z')
                frozen=raw_detail(c,first['session_id'],'2025-01-02T10:00:00Z','2025-01-01T12:00:00Z')
        actual=next(x['value'] for x in raw['fields'] if x['key']=='solar_actual_mw')
        self.assertEqual(actual,ctx['points'][10]['values']['solar_actual_mw']);self.assertIsNotNone(actual)
        self.assertIsNone(next(x['value'] for x in frozen['fields'] if x['key']=='solar_actual_mw'))

    def test_prior_computed_baseline_is_reference_only_while_new_round_loads(self):
        old=self.flow.begin();self.flow.execute(old['job_id'],self.native)
        first=self.begin('2026-12-04T09:37:00Z')
        with patch('cecep_console.energy_simulation.now',return_value='2026-12-04T09:37:00Z'):
            with opened(self.f.db) as c:ctx=simulation.current_context(c,first['session_id'])
        self.assertTrue(ctx['display_reference']);self.assertFalse(ctx['display_reference']['current_inference'])
        self.assertEqual(ctx['points'][0]['reference_predictions']['pv_day'],100.)
        self.assertTrue(all(p['predictions']['pv_day'] is None for p in ctx['points']))
        self.assertTrue(all(c['count']==0 for c in ctx['coverage']))

    def test_former_deployed_clock_is_migrated_without_reusing_its_outputs(self):
        from cecep_console.energy_store import action,ident
        old=self.flow.begin();self.flow.execute(old['job_id'],self.native)
        with opened(self.f.db,write=True) as c:
            prior=simulation.get_session(c,old['session_id']);state=simulation.get_state(c,old['session_id']);legacy=ident('simulation')
            prior={k:v for k,v in prior.items() if k not in ('clock_policy','cycle_day')};prior['id']=legacy
            action(c,self.f.actor,simulation.SESSION,legacy,prior)
            action(c,self.f.actor,simulation.STATE,legacy,{**state,'session_id':legacy})
            count=c.execute('SELECT count(*) FROM energy_run').fetchone()[0]
        self.tick('2026-12-04T09:37:00Z')
        with opened(self.f.db) as c:
            current=simulation.latest_session(c,self.f.sid)
            self.assertEqual(current['clock_policy'],POLICY);self.assertNotEqual(current['id'],legacy)
            self.assertEqual(simulation.get_state(c,current['id'])['runs'],{})
            self.assertEqual(c.execute('SELECT count(*) FROM energy_run').fetchone()[0],count)

    def test_midnight_rollover_does_not_wait_for_an_inflight_old_model(self):
        first=self.begin('2026-12-04T15:59:59Z')
        with opened(self.f.db,write=True) as c:
            c.execute("UPDATE energy_job SET state='running',lease_until='2099-01-01T00:00:00+00:00' WHERE id=?",(first['job_id'],))
        self.tick('2026-12-04T16:00:00Z')
        with opened(self.f.db) as c:
            fresh=simulation.latest_session(c,self.f.sid)
            self.assertEqual(fresh['cycle_day'],'2026-12-05');self.assertNotEqual(fresh['id'],first['session_id'])
            self.assertEqual(c.execute('SELECT state FROM energy_job WHERE id=?',(first['job_id'],)).fetchone()[0],'running')
            self.assertEqual(simulation.get_state(c,fresh['id'])['state'],'queued')


if __name__=='__main__':unittest.main()
