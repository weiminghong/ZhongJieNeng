"""Explicit software inference records; no actual model execution is claimed."""
import unittest

from cecep_console.energy_context import bundle_context
from cecep_console.energy_store import opened
from cecep_console.energy_views import context
from tests.test_energy_predeclaration import PreDeclarationFixture


class PredictionQualificationTests(PreDeclarationFixture,unittest.TestCase):
    def test_agent_fixed_reference_cannot_restore_unqualified_numbers(self):
        from cecep_console.energy_agent_tools import Tools
        body,_,baseline,run=self.strict_fixture(wrong_hash=True)
        scope={**body,'purpose':'intraday','selected_start':'2025-01-01T00:00:00+00:00',
            '_forecast_runs':{'pv_day':None,'pv_update':None,'price_day':baseline,'price_update':run}}
        with self.assertRaisesRegex(ValueError,'不能绕过核验'):Tools(self.f.db,scope,self.access)

    def test_valid_saved_inputs_can_be_consumed_without_fixed_false_switch(self):
        body,_,_,_=self.strict_fixture()
        with opened(self.f.db) as c:
            fixed=bundle_context(c,body['bundle_id'])
            live=context(c,body['source_id'],body['day'],body['cutoff'],'strict')
        for ctx in (fixed,live):
            self.assertEqual(next(x['count'] for x in ctx['coverage'] if x['key']=='price_day'),2)
            self.assertEqual(next(x['count'] for x in ctx['coverage'] if x['key']=='price_update'),2)
            self.assertIsNotNone(ctx['points'][0]['predictions']['price_update'])
            self.assertTrue(all(v is None for v in ctx['points'][0]['observation_values'].values()))

    def test_corrupt_fixed_input_is_diagnosable_but_not_visible_as_forecast(self):
        body,_,_,_=self.strict_fixture(wrong_hash=True)
        with opened(self.f.db) as c:fixed=bundle_context(c,body['bundle_id'])
        self.assertTrue(all(p['predictions']['price_update'] is None for p in fixed['points']))
        self.assertIsNotNone(next(x['run_id'] for x in fixed['coverage'] if x['key']=='price_update'))
        report=self.admitted(body)
        self.assertIn('input_unverified',self.codes(report))

    def test_later_inference_does_not_replace_earlier_qualified_result(self):
        body,_,_,run=self.strict_fixture()
        with opened(self.f.db,write=True) as c:
            later=dict(c.execute('SELECT * FROM energy_run WHERE id=?',(run,)).fetchone())
            later.update(id='later-software-run',request_key='later-software-run',created_at='2025-01-01T01:00:00+00:00')
            c.execute('INSERT INTO energy_run VALUES('+','.join('?' for _ in later)+')',tuple(later.values()))
            c.execute('INSERT INTO energy_prediction SELECT ?,start_at,end_at,raw_prediction,baseline_value,correction,predicted,lower_value,upper_value FROM energy_prediction WHERE run_id=?',('later-software-run',run))
        with opened(self.f.db) as c:ctx=context(c,body['source_id'],body['day'],body['cutoff'],'strict')
        self.assertEqual(next(x['run_id'] for x in ctx['coverage'] if x['key']=='price_update'),run)

    def test_fixed_model_service_does_not_bypass_result_creation_cutoff(self):
        from cecep_console import energy_model_services as services
        from cecep_console.energy_store import ident,now,digest,encoded
        body,_,_,run=self.strict_fixture()
        with opened(self.f.db,write=True) as c:
            late=dict(c.execute('SELECT * FROM energy_run WHERE id=?',(run,)).fetchone())
            late.update(id=ident('late'),request_key=ident('late'),created_at='2025-01-01T01:00:00+00:00')
            c.execute('INSERT INTO energy_run VALUES('+','.join('?' for _ in late)+')',tuple(late.values()))
            c.execute('INSERT INTO energy_prediction SELECT ?,start_at,end_at,raw_prediction,baseline_value,correction,predicted,lower_value,upper_value FROM energy_prediction WHERE run_id=?',(late['id'],run))
            bundle=dict(c.execute('SELECT * FROM energy_bundle WHERE id=?',(body['bundle_id'],)).fetchone())
            bundle.update(id=ident('late_bundle'),created_at=now(),request_hash=ident('late_bundle'))
            c.execute('INSERT INTO energy_bundle VALUES('+','.join('?' for _ in bundle)+')',tuple(bundle.values()))
            for module in ('pv_day','price_day','pv_update','price_update'):
                saved=c.execute('SELECT * FROM energy_bundle_module WHERE bundle_id=? AND module=?',(body['bundle_id'],module)).fetchone()
                c.execute('INSERT INTO energy_bundle_module VALUES(?,?,?,?,?)',(bundle['id'],module,late['id'] if module=='price_update' else saved['run_id'],saved['state'],saved['reason']))
            ctx=bundle_context(c,bundle['id'])
        selected={k:ctx[k] for k in ('source_id','day','cutoff','mode','context_key','bundle_id')}
        request={**selected,'module':'price_update'}
        self.assertEqual(services.read_results(self.f.db,request,self.access)['state'],'blocked')
        inputs=services.read_inputs(self.f.db,request,self.access)
        self.assertEqual(inputs['state'],'blocked');self.assertEqual(inputs['snapshots'],[])


if __name__=='__main__':unittest.main()
