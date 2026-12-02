"""Context isolation and saved intraday evidence, using explicit test fixtures."""
import copy
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from cecep_console import business_assistant, rag_context as rag
from cecep_console.knowledge_core import Access


class RagContextTests(unittest.TestCase):
    def setUp(self):
        self.access = Access()
        self.view = dict(source=dict(key="market:shandong", name="测试区域数据", domain="market",
                        task="pv_day_ahead_reference", source_mode="public_reference", region="山东"),
                         date="2024-01-01", model_id=None, record_id=None,
                         metadata=dict(source_hash="test-source"), context_version="test-context")
        self.command = SimpleNamespace(source_key="market:shandong", date="2024-01-01",
                                       task_id="pv_day_ahead_reference", mode="post", until="23:59")

    def test_data_geography_never_becomes_policy_scope(self):
        context = rag.resolve_analysis_context(None, self.view, self.command, self.access)
        self.assertEqual(context["data_region"], "山东")
        self.assertIsNone(context["policy_scope"]["region"])
        self.assertIsNone(context["policy_scope"]["market"])
        self.assertFalse(context["policy_scope"]["applicability_checked"])
        self.assertEqual(context["allowed_environments"], ["research", "production"])
        self.command.policy_scope = dict(region="浙江", market="绿电")
        chosen = rag.resolve_analysis_context(None, self.view, self.command, self.access)
        self.assertEqual(chosen["policy_scope"]["region"], "浙江")
        self.assertFalse(chosen["policy_scope"]["applicability_checked"])

    def test_question_intent_keeps_mixed_numeric_and_object_evidence(self):
        policy = rag.question_intent("请查官方政策原文和适用条款")
        self.assertEqual(policy["question_intent"], "policy_query")
        self.assertEqual(policy["requested_evidence"], ["documents", "relations"])
        mixed = rag.question_intent("核对预测对方案金额的影响及政策依据")
        self.assertEqual(mixed["question_intent"], "comprehensive")
        self.assertIn("numeric", mixed["requested_evidence"])
        self.assertIn("cases", mixed["requested_evidence"])
        selected = rag.question_intent("这个政策的依据是什么", "business_plan")
        self.assertEqual(selected["question_intent"], "plan_analysis")
        self.assertIn("numeric", selected["requested_evidence"])
        self.assertEqual(rag.question_intent("日内预测与日前基线变化")["question_intent"], "intraday_revision")

    def test_context_rejects_foreign_source_date_and_permission(self):
        for field, value in (("source_key", "other"), ("date", "2024-01-02"), ("task_id", "other")):
            command = copy.copy(self.command)
            setattr(command, field, value)
            with self.assertRaises(ValueError):
                rag.resolve_analysis_context(None, self.view, command, self.access)
        for access in (Access(scopes=("other",)), Access(roles=())):
            with self.assertRaises(PermissionError):
                rag.resolve_analysis_context(None, self.view, self.command, access)

    def test_replay_cannot_use_later_policy_knowledge_or_other_business_day(self):
        self.command.mode = "replay"
        self.command.until = "12:00"
        self.command.policy_scope = dict(knowledge_at="2024-01-01T13:00:00+08:00")
        with self.assertRaisesRegex(ValueError, "知识截止"):
            rag.resolve_analysis_context(None, self.view, self.command, self.access)
        self.command.policy_scope = dict(business_date="2024-01-02")
        with self.assertRaisesRegex(ValueError, "业务日期"):
            rag.resolve_analysis_context(None, self.view, self.command, self.access)

    def test_search_narrows_access_without_granting_production_or_synthetic(self):
        context = rag.resolve_analysis_context(None, self.view, self.command, self.access)
        with patch("cecep_console.knowledge_core.search", return_value=dict(hits=[], citations=[],
                conflicts=[], status="insufficient_evidence", notice="缺资料", retrieval_trace={})) as search:
            result = rag.search_context_knowledge(None, "政策依据", context, self.access)
        self.assertEqual(search.call_count, 1)
        self.assertEqual(search.call_args.args[2].environments, ("research",))
        self.assertEqual(search.call_args.args[2].roles, self.access.roles)
        self.assertIsNone(search.call_args.kwargs["region"])
        self.assertEqual(result["status"], "insufficient_evidence")
        self.assertIn("未作业务适用判定", result["notice"])

    def revision_objects(self):
        points = [dict(slot=s, time=f"{s//4:02d}:{s%4*15:02d}", baseline=float(s),
                       revised=float(s+2 if s >= 48 else s), delta=2.0 if s >= 48 else 0.0,
                       updated=s >= 48, actual=float(s) if s < 48 else None) for s in range(96)]
        payload = dict(protocol="cutoff_projection_v1", source_key="market:shandong", date="2024-01-01",
                       task="pv_intraday_reference", baseline_id="base", record_id="base", model_id="intraday",
                       cutoff="12:00", name="测试日内修订", unit="MW", points=points,
                       feature_value_hash="test-feature", notice="仅测试已有快照，不证明实时效果")
        return dict(revision=dict(id="revision", kind="analysis", source_hash="test-source",
                                  created_at="2024-01-01T04:00:00.000000Z", payload=payload),
                    base=dict(id="base", kind="prediction", source_hash="test-source",
                              payload=dict(date="2024-01-01", task="pv_day_ahead_reference", model_id="dayahead",
                                           points=[dict(slot=s, predicted=float(s)) for s in range(96)])),
                    intraday=dict(id="intraday", kind="model", payload=dict(task="pv_intraday_reference")))

    def intraday_context(self):
        return dict(source_key="market:shandong", source_version="test-source", date="2024-01-01",
                    task="pv_day_ahead_reference", record_id="base", mode="post", until="23:59",
                    knowledge_at="2024-01-02T00:00:00.000000Z")

    def test_intraday_evidence_preserves_baseline_and_excludes_future_actuals(self):
        objects = self.revision_objects()
        original = copy.deepcopy(objects)
        with patch("cecep_console.learning.get_object", side_effect=lambda store, oid, *args: objects[oid]):
            result = rag.resolve_intraday_evidence(None, "revision", self.intraday_context(), self.access)
            business = business_assistant.load(None, "revision", "market:shandong", "2024-01-01", access=self.access)
            facts, tools = business_assistant.evidence(business)
        self.assertEqual(objects, original)
        self.assertEqual(result["updated_points"], 48)
        self.assertTrue(all(p["actual"] is None for p in result["points"][48:]))
        self.assertEqual(business["record_id"], "base")
        self.assertEqual(business["revision_model_id"], "intraday")
        self.assertIn("不证明未来误差已经改善", " ".join(facts))
        self.assertEqual(tools[0]["output"]["source_hash"], "test-source")

    def test_intraday_rejects_cross_source_or_future_and_tampered_snapshots(self):
        changes = [lambda o: o["revision"]["payload"].update(source_key="other"),
                   lambda o: o["base"].update(source_hash="other"),
                   lambda o: o["revision"]["payload"]["points"][60].update(actual=99),
                   lambda o: o["revision"]["payload"]["points"][10].update(revised=20),
                   lambda o: o["revision"]["payload"]["points"][60].update(delta=100),
                   lambda o: o["revision"].update(created_at="2024-01-03T00:00:00.000000Z")]
        for change in changes:
            objects = self.revision_objects()
            change(objects)
            with patch("cecep_console.learning.get_object", side_effect=lambda store, oid, *args: objects[oid]):
                with self.assertRaises(ValueError):
                    rag.resolve_intraday_evidence(None, "revision", self.intraday_context(), self.access)
        objects = self.revision_objects()
        with patch("cecep_console.learning.get_object", side_effect=lambda store, oid, *args: objects[oid]):
            with self.assertRaises(PermissionError):
                rag.resolve_intraday_evidence(None, "revision", self.intraday_context(), Access(scopes=("other",)))


if __name__ == "__main__":
    unittest.main()
