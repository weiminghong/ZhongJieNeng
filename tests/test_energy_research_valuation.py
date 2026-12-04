"""Existing saved inputs drive research estimates; no official fees or defaults."""
import unittest
from cecep_console.energy_research_valuation import save,listing
from cecep_console.energy_workflow import mutate
from cecep_console.knowledge_core import Access
from tests import test_energy_workflow as fixtures


class ResearchValuationTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.EnergyFlow();self.f.setUp();self.pid=self.f.plan();self.plan=self.f.details(self.pid)
        self.access=Access(principal=self.f.actor)
        self.body={k:self.f.body[k] for k in ('source_id','day','cutoff','mode')}
        self.body.update(candidate='adopted',starts=[self.plan['points'][2]['start']],power_is_interval_average=True,
            include_gross=True,gross_is_unsettled=True,reason='明确的软件功率均值估算假设')
    def tearDown(self):self.f.tearDown()
    def save(self,body=None,key='research-value-fixture'):
        return save(self.f.db,self.pid,body or self.body,self.f.actor,key,self.access)

    def test_uses_saved_input_without_retyping_values_and_retries_once(self):
        result=self.save();point=self.plan['points'][2]
        self.assertEqual(result['estimated_energy_mwh'],point['pv'])
        self.assertEqual(result['unsettled_gross_usd'],point['pv']*point['price'])
        self.assertEqual(result,self.save())
        self.assertEqual(listing(self.f.db,self.pid)['total'],1)
        self.assertFalse(result['formal_settlement']);self.assertIsNone(result['net_revenue'])
        self.assertFalse(result['is_whole_saved_day'])
        self.assertEqual(self.f.details(self.pid)['points'],self.plan['points'])

    def test_missing_assumptions_free_numbers_and_foreign_hours_rejected(self):
        for change in ({'power_is_interval_average':False},{'gross_is_unsettled':False},{'include_gross':None},
                       {'power_mw':100},{'fee':0},{'starts':['2025-01-02T02:00:00Z']},
                       {'starts':[self.body['starts'][0]]*2}):
            with self.subTest(change=change),self.assertRaises(ValueError):self.save({**self.body,**change})
        self.assertEqual(listing(self.f.db,self.pid)['total'],0)

    def test_negative_price_remains_negative_and_old_calculation_is_fixed(self):
        original=self.save()
        changed=mutate(self.f.db,'revise',self.pid,{**self.f.body,'reason':'软件负价格采用值测试',
            'changes':[{'start':self.body['starts'][0],'price':-2}]},self.f.actor,'negative-reference')
        pid=changed['plan_id']
        revised=save(self.f.db,pid,self.body,self.f.actor,'new-negative-value',self.access)
        self.assertLess(revised['unsettled_gross_usd'],0)
        self.assertEqual(listing(self.f.db,self.pid)['items'],[original])

    def test_energy_only_does_not_create_gross_or_require_fees(self):
        result=self.save({**self.body,'include_gross':False,'gross_is_unsettled':False})
        self.assertIsNone(result['unsettled_gross_usd']);self.assertEqual(result['gross_count'],0)
        self.assertIsNotNone(result['estimated_energy_mwh'])

    def test_reader_cannot_record_estimates(self):
        with self.assertRaises(PermissionError):save(self.f.db,self.pid,self.body,self.f.actor,'reader-attempt',Access(principal=self.f.actor,roles=('reader',)))


if __name__=='__main__':unittest.main()
