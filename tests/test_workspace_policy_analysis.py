import copy
import json
import os
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from tests import test_business_assistant as fixtures
from cecep_console import learning as ml, knowledge_core as knowledge
from cecep_console.api import create_app


class WorkspacePolicyAnalysisTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.BusinessAssistantTests(); self.fixture.setUp()
        self.s = self.fixture.s
        self.env = patch.dict(os.environ, CECEP_KNOWLEDGE_ROOT=str(self.fixture.f.base/"knowledge"),
                              CECEP_KNOWLEDGE_EMBED_BACKEND="", CECEP_KNOWLEDGE_EMBED_MODEL="", CECEP_KNOWLEDGE_ACCESS_JSON="")
        self.env.start()
        self.query = "申报偏差费用原文"

    def tearDown(self):
        self.env.stop(); self.fixture.tearDown()

    def publish(self, visibility="public", environment="synthetic"):
        metadata = dict(title="明确合成研究条款", issuer="测试资料提供人", document_number="SYNTHETIC-ANALYSIS",
                        source_url="", published_at="2024-01-01T00:00:00.000000Z", effective_from="2024-01-01", effective_to="2025-12-31",
                        region="山东", market="现货", scope="market:shandong", authority="unverified", environment=environment, visibility=visibility)
        access = knowledge.Access()
        doc = knowledge.upload(self.s, metadata, "synthetic-policy.txt", "申报偏差费用原文：这是明确合成的研究示例，不构成正式市场规则。".encode(),
                               "测试登记人", "验证助手实际政策检索", "workspace-policy", access)
        for action in ("submit", "approve", "publish"):
            doc = knowledge.publish(self.s, doc["version"]["id"], action, "测试复核人", "合成示例核对", "workspace-policy-"+action, access, True)
        return doc["clauses"][0]

    def body(self):
        return dict(action="analyze", source_key="market:shandong", date="2024-02-26", task_id="pv_day_ahead_reference",
                    model_id=self.fixture.pred["payload"]["model_id"], record_id=self.fixture.pred["id"],
                    actor="测试分析者", reason=self.query)

    def test_actual_policy_search_adds_citations_and_discloses_retrospective_knowledge(self):
        clause = self.publish(environment="research")
        with TestClient(create_app()) as client:
            response = client.post("/api/v1/workspace/commands", json=self.body())
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        self.assertTrue(any(c["id"] == clause["id"] for c in result["citations"]))
        self.assertIn("事后重构", result["answer_markdown"])
        self.assertIn("未作业务适用判定", result["answer_markdown"])
        tool = next(t for t in result["tools"] if t["name"] == "检索已发布政策条款")
        self.assertIsNone(tool["input"]["region"])
        self.assertIsNone(tool["input"]["market"])
        saved = ml.get_object(self.s, result["id"], "analysis")
        self.assertEqual(saved["payload"]["citations"], result["citations"])

    def test_historical_replay_never_reads_policy_ingested_after_its_cutoff(self):
        clause = self.publish()
        with TestClient(create_app()) as client:
            response = client.post("/api/v1/workspace/commands", json=dict(self.body(), mode="replay", until="12:00"))
        self.assertEqual(response.status_code, 200, response.text)
        self.assertFalse(any(c["id"] == clause["id"] for c in response.json()["citations"]))
        tool = next(t for t in response.json()["tools"] if t["name"] == "检索已发布政策条款")
        self.assertEqual(tool["output"]["status"], "insufficient_evidence")
        self.assertIn("2024-02-26", tool["input"]["knowledge_at"])

    def test_http_uses_actual_access_and_saved_business_policy_is_authorized(self):
        clause = self.publish("internal")
        original = self.fixture.plan
        p = copy.deepcopy(original["payload"])
        p.update(parent_plan_id=original["id"], parent_name=p["name"], version=p["version"]+1,
                 knowledge_evidence=[clause], name="包含内部条款的测试方案")
        oid = ml.add_object(self.s, "business_plan", p, original["source_hash"], original["id"])
        self.s.db.commit()
        policy = {"test-reader-token":dict(principal="authorized-reader", visibilities=["public","internal"],
                                          scopes=["market:shandong"], environments=["research","synthetic"], roles=["reader"])}
        with patch.dict(os.environ, CECEP_KNOWLEDGE_ACCESS_JSON=json.dumps(policy)), TestClient(create_app()) as client:
            anonymous = client.post("/api/v1/workspace/commands", json=self.body())
            self.assertEqual(anonymous.status_code, 200, anonymous.text)
            self.assertFalse(any(c["id"] == clause["id"] for c in anonymous.json()["citations"]))
            b = dict(self.body(), business_object_id=oid)
            denied = client.post("/api/v1/workspace/commands", json=b)
            self.assertEqual(denied.status_code, 403, denied.text)
            allowed = client.post("/api/v1/workspace/commands", json=b, headers={"x-knowledge-token":"test-reader-token"})
            self.assertEqual(allowed.status_code, 200, allowed.text)
            self.assertTrue(any(c["id"] == clause["id"] for c in allowed.json()["citations"]))


if __name__ == "__main__":
    unittest.main()
