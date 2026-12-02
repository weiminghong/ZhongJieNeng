"""Background sample coverage and historical-case applicability on isolated fixtures."""
import json
import unittest

from cecep_console import foundation_api as api, foundation_engine as engine
from tests import test_foundation_product as fixtures


class AnalysisContextIntegrityTests(unittest.TestCase):
    def setUp(self):
        self.f = fixtures.FoundationProductTests()
        self.f.setUp()
        self.addCleanup(self.f.tearDown)
        self.c = engine.connect(self.f.db)
        self.addCleanup(self.c.close)
        self.plan = self.f.command('plan').json()
        response = self.f.command('archive', version_id=self.plan['version_id'], candidate_id=self.plan['candidate_id'])
        self.assertEqual(response.status_code, 200, response.text)
        self.archive = response.json()['archive_id']

    def case(self, tasks):
        review_id = engine.ident('fixture_review')
        # Controlled prior-review metadata exercises retrieval, not model accuracy.
        self.c.execute('INSERT INTO review_record VALUES(?,?,?,?)',
                       (review_id, self.archive, engine.enc(dict(tasks=tasks)), engine.now()))
        self.c.commit()
        return engine.confirm_review(self.c, review_id, 'fixture', '独立测试意见',
                                     'uncertain', '仅用于案例范围回归，不推断模型效果')

    def background(self, batch='batch', tasks=('pv_day_ahead_reference',)):
        return api.background(self.c, batch, '2025-11-30', '2025-11-30T14:00:00+08:00',
                              engine.now(), tasks)

    def test_source_revision_does_not_silently_reuse_old_case(self):
        case = self.case({'pv_day_ahead_reference': {'n': 1}})
        self.c.execute("INSERT INTO source_version VALUES('other-source')")
        self.c.execute("INSERT INTO processing_batch VALUES('other','other-source','native21_v1','{}',?)", (engine.now(),))
        self.c.execute("INSERT INTO standard_interval SELECT 'other:'||id,'other',raw_interval_id,trading_date,slot,start_at,end_at,holiday,weekend FROM standard_interval")
        self.c.commit()
        self.assertIn(case, [x['id'] for x in self.background()['historical_experiences']])
        self.assertNotIn(case, [x['id'] for x in self.background('other')['historical_experiences']])

    def test_task_filter_precedes_retrieval_limit(self):
        wanted = self.case({'pv_day_ahead_reference': {'n': 1}})
        for _ in range(5):
            self.case({'rt_price_day_ahead_reference': {'n': 1}})
        found = self.background()['historical_experiences']
        self.assertEqual([x['id'] for x in found], [wanted])

    def test_task_without_paired_samples_is_not_an_applicable_case(self):
        excluded = self.case({'pv_day_ahead_reference': {'n': 0},
                              'rt_price_day_ahead_reference': {'n': 1}})
        self.assertNotIn(excluded, [x['id'] for x in self.background()['historical_experiences']])

    def test_background_mean_and_reference_error_have_separate_sample_counts(self):
        self.c.execute("UPDATE supply_standard SET load_source_forecast=NULL")
        self.c.commit()
        load = next(x for x in self.background()['supply'] if x['name'] == '直调负荷')
        self.assertEqual(load['n'], 1)
        self.assertEqual(load.get('paired_n'), 0)
        self.assertIsNone(load['source_mae'])
        from cecep_console.foundation_evidence import evidence_rows
        facts = api.background(self.c, 'batch', '2025-11-30', '2025-11-30T12:00:00+08:00',
                               engine.now(), ('pv_day_ahead_reference',))
        plan = engine.create_plan(self.c, 'batch', '2025-11-30', '2025-11-30T12:00:00+08:00',
                                  use_llm=False, clauses=[], facts=facts)
        saved = next(x for x in evidence_rows(self.c, plan['version_id'], lambda _: None)
                     if x['title'] == '截止内供需与日历')
        groups = {g['name']: g for g in saved['groups']}
        self.assertEqual(groups['直调负荷 · 实际']['sample_count'], 1)
        self.assertEqual(groups['直调负荷 · 源参考对照']['sample_count'], 0)

    def test_same_source_with_changed_processing_contract_requires_recheck(self):
        case = self.case({'pv_day_ahead_reference': {'n': 1}})
        self.c.execute("INSERT INTO processing_batch VALUES('reprocessed','source','native21_v2','{}',?)", (engine.now(),))
        self.c.execute("INSERT INTO standard_interval SELECT 'copy:'||id,'reprocessed',raw_interval_id,trading_date,slot,start_at,end_at,holiday,weekend FROM standard_interval")
        self.c.commit()
        self.assertIn(case, [x['id'] for x in self.background()['historical_experiences']])
        self.assertNotIn(case, [x['id'] for x in self.background('reprocessed')['historical_experiences']])

    def test_case_not_in_frozen_candidates_cannot_be_silently_attached(self):
        case = self.case({'pv_day_ahead_reference': {'n': 1}})
        later = self.f.command('plan', day='2025-11-30').json()
        # A fresh draft with an explicitly empty retrieved set must not adopt a case
        # merely because it appeared in storage before the write transaction.
        result = engine.create_plan(self.c, 'batch', '2025-11-30', '2025-11-30T12:00:00+08:00',
                                    use_llm=False, clauses=[], facts={'historical_experiences': []})
        row = self.c.execute('SELECT disposition,reason FROM experience_retrieval WHERE version_id=? AND case_id=?',
                             (result['version_id'], case)).fetchone()
        self.assertEqual(row['disposition'], 'excluded')
        self.assertIn('固定检索候选', row['reason'])
        self.assertEqual(self.c.execute('SELECT disposition FROM experience_retrieval WHERE version_id=? AND case_id=?',
                                        (later['version_id'], case)).fetchone()[0], 'used')


if __name__ == '__main__':
    unittest.main()
