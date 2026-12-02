"""Version evidence and confirmation invariants, using isolated API fixtures."""
import json
import unittest

from tests import test_scoped_api as scoped_fixture


class BusinessSemanticIntegrityTests(unittest.TestCase):
    setUp = scoped_fixture.ScopedApiTests.setUp
    tearDown = scoped_fixture.ScopedApiTests.tearDown
    command = scoped_fixture.ScopedApiTests.command
    ahead = scoped_fixture.ScopedApiTests.ahead

    def make_plan(self):
        self.ahead()
        result = self.command('plan')
        self.assertEqual(result.status_code, 200, result.text)
        version = result.json()
        detail = self.client.get('/api/v1/simulation/plans/' + version['version_id']).json()
        return version, detail['candidates'][0]['advice']

    def revise_point(self, version, point, delta):
        result = self.command('revise', version_id=version['version_id'], changes=[dict(
            point_id=point['point_id'], reference_value=point['prediction'] + delta,
            reason='独立测试：核对当前人工差量依据')])
        self.assertEqual(result.status_code, 200, result.text)
        return result.json()

    def adjustments(self, version):
        return [json.loads(row[0]) for row in self.f.c.execute(
            "SELECT f.value_json FROM plan_evidence e JOIN analysis_fact f ON f.id=e.fact_id "
            "WHERE e.version_id=? AND f.kind='human_adjustment_delta'", (version['version_id'],))]

    def test_repeated_edit_replaces_current_support_but_preserves_parent(self):
        original, points = self.make_plan()
        second = self.revise_point(original, points[0], 1)
        third = self.revise_point(second, points[0], 2)
        self.assertEqual([x['delta'] for x in self.adjustments(second)], [1])
        self.assertEqual([x['delta'] for x in self.adjustments(third)], [2])
        fourth = self.revise_point(third, points[1], 3)
        self.assertEqual(sorted(x['delta'] for x in self.adjustments(fourth)), [2, 3])
        self.assertFalse(self.f.c.execute('PRAGMA foreign_key_check').fetchall())

    def test_archived_reference_cannot_be_edited_via_api(self):
        version, points = self.make_plan()
        result = self.command('archive', version_id=version['version_id'], candidate_id=version['candidate_id'])
        self.assertEqual(result.status_code, 200, result.text)
        before = self.f.c.execute('SELECT count(*) FROM plan_version').fetchone()[0]
        changed = self.command('revise', version_id=version['version_id'], changes=[dict(
            point_id=points[0]['point_id'], reference_value=points[0]['prediction'] + 1,
            reason='独立测试：试图修改已归档版本')])
        self.assertEqual(changed.status_code, 400, changed.text)
        self.assertEqual(self.f.c.execute('SELECT count(*) FROM plan_version').fetchone()[0], before)

    def test_zero_reference_is_preserved_through_revision_and_archive(self):
        original, points = self.make_plan()
        point = points[0]
        second = self.revise_point(original, point, -point['prediction'])
        third = self.revise_point(second, points[1], 1)
        facts = {x['point_id']: x for x in self.adjustments(third)}
        self.assertEqual(facts[point['point_id']]['human_value'], 0)
        self.assertEqual(facts[point['point_id']]['delta'], -point['prediction'])
        archived = self.command('archive', version_id=third['version_id'], candidate_id=third['candidate_id'])
        self.assertEqual(archived.status_code, 200, archived.text)
        detail = self.client.get('/api/v1/simulation/plans/' + third['version_id']).json()
        adopted = next(x for x in detail['candidates'][0]['advice'] if x['point_id'] == point['point_id'])
        self.assertEqual(adopted['reference_value'], 0)

    def test_no_actuals_cannot_be_confirmed_as_reviewed_experience(self):
        version, _ = self.make_plan()
        self.f.c.execute('UPDATE plant_market SET pv_actual=NULL,rt_price=NULL,da_price=NULL')
        self.f.c.execute('UPDATE hourly_market SET da=NULL,rt=NULL,spread=NULL')
        self.f.c.commit()
        archived = self.command('archive', version_id=version['version_id'], candidate_id=version['candidate_id'])
        self.assertEqual(archived.status_code, 200, archived.text)
        review = self.command('review', archive_id=archived.json()['archive_id'])
        self.assertEqual(review.status_code, 200, review.text)
        before = self.f.c.execute('SELECT count(*) FROM experience_case').fetchone()[0]
        confirmed = self.command('confirm_review', review_id=review.json()['review_id'],
                                 text='独立测试：没有实际观测不得形成已核验案例', case_kind='supported')
        self.assertEqual(confirmed.status_code, 400, confirmed.text)
        self.assertEqual(self.f.c.execute('SELECT count(*) FROM experience_case').fetchone()[0], before)

    def test_legacy_repeated_value_support_is_not_repeated_in_new_version(self):
        from cecep_console import foundation_engine as engine

        original, points = self.make_plan()
        second = self.revise_point(original, points[0], 1)
        third = self.revise_point(second, points[0], 2)
        fourth = self.revise_point(third, points[0], 1)
        old_fact = self.f.c.execute(
            "SELECT e.fact_id FROM plan_evidence e JOIN analysis_fact f ON f.id=e.fact_id "
            "WHERE e.version_id=? AND f.kind='human_adjustment_delta'", (second['version_id'],)).fetchone()[0]
        # Reproduce a pre-fix parent with duplicate historical support, without changing old facts.
        engine.evidence(self.f.c, fourth['version_id'], 'fact', old_fact,
                        'human_adjustment', '独立旧记录测试：历史差量曾被重复复制')
        self.f.c.commit()
        self.assertEqual(len(self.adjustments(fourth)), 2)
        fifth = self.revise_point(fourth, points[1], 3)
        self.assertEqual(sorted(x['delta'] for x in self.adjustments(fifth)), [1, 3])
        self.assertEqual(len(self.adjustments(fourth)), 2)


if __name__ == '__main__':
    unittest.main()
