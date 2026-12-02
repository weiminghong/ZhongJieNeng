import json
import sqlite3
import unittest
from dataclasses import replace

from fastapi.testclient import TestClient
from cecep_console.api import create_app
from cecep_console import learning as ml, rag_evidence, workbench_context as wb
from cecep_console.knowledge_core import Access
from cecep_console import knowledge_core
from tests.test_workspace_policy_analysis import WorkspacePolicyAnalysisTests


class RagEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.f = WorkspacePolicyAnalysisTests(); self.f.setUp(); self.s = self.f.s

    def tearDown(self):
        self.f.tearDown()

    def analyze(self, **changes):
        body = dict(self.f.body(), reason="核对光伏预测与实际值的偏差，并查询申报偏差费用原文")
        body.update(changes)
        return wb.analyze_context(self.s, wb.Command(**body))

    def test_default_isolates_synthetic_and_links_actual_calculations(self):
        synthetic = self.f.publish()
        result = self.analyze(slot=48)
        bundle = result["evidence_bundle"]
        self.assertFalse(any(c["id"] == synthetic["id"] for c in result["citations"]))
        self.assertIsNone(bundle["policy_scope"]["region"])
        self.assertTrue(bundle["gaps"])
        linked = next(e for e in bundle["evidence"] if e["title"] == "核对所选时段")
        self.assertEqual(linked["data_link"]["slot"], 48)
        self.assertEqual(linked["data_link"]["source_hash"], self.f.fixture.pred["source_hash"])
        point = linked["points"][0]
        expected = next(p for p in self.f.fixture.pred["payload"]["points"] if p["slot"] == 48)
        self.assertEqual(point["predicted"], expected["predicted"])
        self.assertTrue(all(c["evidence_ids"] for c in bundle["claims"] if c["status"] == "supported"))
        saved = rag_evidence.load(self.s, result["id"], Access())
        self.assertEqual(saved, bundle)
        self.assertEqual(self.s.db.execute("select count(*) from rag_claim where analysis_id=?", (result["id"],)).fetchone()[0], len(bundle["claims"]))
        self.assertFalse(self.s.db.execute("pragma foreign_key_check").fetchall())
        with self.assertRaises(sqlite3.IntegrityError):
            self.s.db.execute("delete from rag_claim where analysis_id=?", (result["id"],))
        self.s.db.rollback()

    def test_saved_claims_recheck_document_and_source_permissions(self):
        self.f.publish(visibility="internal", environment="research")
        result = self.analyze(policy_scope={"region": "山东", "market": "现货"})
        bundle = result["evidence_bundle"]
        self.assertTrue(any(e["kind"] == "clause" for e in bundle["evidence"]))
        self.assertFalse(bundle["policy_scope"]["applicability_checked"])
        with self.assertRaises(PermissionError):
            rag_evidence.load(self.s, result["id"], replace(Access(), visibilities=("public",)))
        with self.assertRaises(PermissionError):
            rag_evidence.load(self.s, result["id"], replace(Access(), scopes=("market:other",)))
        with TestClient(create_app()) as client:
            response = client.get(f"/api/v1/workspace/analysis/{result['id']}/evidence")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), bundle)

    def test_business_snapshot_has_no_default_parameters_and_old_analysis_is_readable(self):
        plan = self.f.fixture.plan
        result = self.analyze(business_object_id=plan["id"])
        obj = ml.get_object(self.s, result["id"], "analysis")
        self.assertEqual(obj["payload"]["business_snapshot"]["parameters"], plan["payload"]["parameters"])
        legacy = ml.add_object(self.s, "analysis", dict(source_key="market:shandong", date="2024-02-26", source_mode="public_reference"), plan["source_hash"])
        self.s.db.commit()
        self.assertEqual(rag_evidence.load(self.s, legacy, Access())["protocol"], "legacy")

    def test_saved_object_accepts_empty_selectors_without_replacing_its_task(self):
        plan = self.f.fixture.plan
        body = dict(self.f.body(), task_id="", model_id="", record_id="", business_object_id=plan["id"])
        with TestClient(create_app()) as client:
            response = client.post("/api/v1/workspace/commands", json=body)
        self.assertEqual(response.status_code, 200, response.text)
        context = response.json()["evidence_bundle"]["context"]
        self.assertEqual(context["task"], plan["payload"]["task"])
        self.assertEqual(context["record_id"], plan["payload"]["record_id"])
        with TestClient(create_app()) as client:
            wrong = client.post("/api/v1/workspace/commands", json=dict(body, task_id="rt_price_day_ahead_reference"))
        self.assertEqual(wrong.status_code, 400, wrong.text)

    def test_saved_estimate_has_exact_mixed_unit_metrics_inputs_and_hours(self):
        plan = self.f.fixture.plan
        result = self.analyze(business_object_id=plan["id"])
        item = next(e for e in result["evidence_bundle"]["evidence"] if e["title"] == "核对保存的预计结果")
        metrics = {m["label"]:m for m in item["metrics"]}
        inputs = {m["label"]:m for m in item["inputs"]}
        self.assertEqual(metrics["预测功率估算电量"]["value"], plan["payload"]["estimated"]["forecast_mwh"])
        self.assertEqual(metrics["预测功率估算电量"]["unit"], "MWh")
        self.assertEqual(metrics["已有完整价格时段的预计金额"]["value"], plan["payload"]["estimated"]["expected_value"])
        self.assertEqual(metrics["已有完整价格时段的预计金额"]["unit"], "元")
        self.assertEqual(inputs["研究单位费用"], dict(label="研究单位费用", value=43.5, unit="元/MWh"))
        self.assertEqual(inputs["研究申报系数"]["value"], 1.2)
        self.assertTrue(any("参数依据" in b for b in item["basis"]))
        self.assertNotIn("保存研究规则的预计偏差费用", metrics)
        table = next(t for t in item["tables"] if t["title"] == "保存方案的逐小时预计")
        self.assertEqual(len(table["rows"]), 24)
        self.assertEqual(table["rows"][0][1], plan["payload"]["hours"][0]["forecast_mwh"])
        self.assertEqual(table["rows"][0][5], plan["payload"]["hours"][0]["expected_value"])

    def test_settlement_exact_amounts_preserve_observation_snapshot_and_permissions(self):
        settlement = self.f.fixture.settlement
        result = self.analyze(business_object_id=settlement["id"])
        item = next(e for e in result["evidence_bundle"]["evidence"] if e["title"] == "核对保存的结算复盘")
        metrics = {m["label"]:m for m in item["metrics"]}
        self.assertEqual(metrics["已覆盖时段研究核算金额"]["value"], settlement["payload"]["actual"]["value"])
        self.assertEqual(metrics["实际功率估算电量"]["unit"], "MWh")
        self.assertEqual(metrics["电量差额项"]["unit"], "元")
        self.assertEqual(item["data_link"]["source_hash"], settlement["payload"]["observation_source_hash"])
        saved = rag_evidence.load(self.s, result["id"], Access())
        altered = next(e for e in saved["evidence"] if e["title"] == "核对保存的结算复盘")
        altered["metrics"][0]["value"] = -999
        reread = rag_evidence.load(self.s, result["id"], Access())
        self.assertNotEqual(next(e for e in reread["evidence"] if e["title"] == "核对保存的结算复盘")["metrics"][0]["value"], -999)
        with self.assertRaises(PermissionError):
            rag_evidence.load(self.s, result["id"], replace(Access(), environments=("synthetic",)))

    def test_data21_preserves_selected_group_and_only_visible_hour_values(self):
        result = self.analyze(mode="replay", until="12:00", analysis_scope={"group":"pv", "lookback":7, "calendar_filter":"all"})
        item = next(e for e in result["evidence_bundle"]["evidence"] if e["title"] == "核对21列供需与日历证据")
        output = next(t["output"] for t in result["tools"] if t["name"] == "核对21列供需与日历证据")
        self.assertEqual(item["data_link"]["group"], "renewable")
        table = next(t for t in item["tables"] if t["title"] == "本次截止内的小时价格")
        visible = [h for h in output["hours"] if h["visible"]]
        self.assertEqual(len(table["rows"]), 12)
        self.assertEqual([r[1] for r in table["rows"]], [h["da_price"] for h in visible])
        self.assertEqual([r[2] for r in table["rows"]], [h["rt_price"] for h in visible])
        self.assertEqual(table["rows"][-1][0], "11:00–12:00")
        groups = next(t for t in item["tables"] if t["title"] == "源文件预测与实际的分组对照")
        self.assertEqual(len(groups["rows"]), 1)
        self.assertEqual(groups["rows"][0][0], "光伏总加")
        self.assertEqual(groups["rows"][0][3], output["groups"][0]["mae"])
        integrity = next(e for e in result["evidence_bundle"]["evidence"] if e["title"] == "检查数据完整性")
        self.assertEqual({m["label"]:m["value"] for m in integrity["metrics"]}["目标时段"], 96)
        self.assertTrue(all(e.get("points") or e.get("metrics") or e.get("inputs") or e.get("basis") or e.get("tables")
                            for e in result["evidence_bundle"]["evidence"] if e["kind"] in {"data", "calculation"}))

    def test_reference_documents_do_not_claim_confirmed_case_or_link_to_current_day(self):
        command = wb.Command(**self.f.body())
        view = wb.context(self.s, command.source_key, command.date.isoformat(), command.model_id, command.record_id,
                          command.mode, command.until, command.basis, task_id=command.task_id)
        citations = [dict(id="fixture-reference", kind="reference_document", title="字段说明", text="资料解释，不是复核意见。")]
        bundle = rag_evidence.build(view, command, {}, [], citations, {})
        self.assertNotIn("已确认复核", bundle["claims"][0]["text"])
        self.assertNotIn("data_link", bundle["evidence"][0])
        self.assertTrue(bundle["evidence"][0]["basis"])

    def test_claim_links_cannot_point_to_another_analysis_evidence(self):
        first, second = self.analyze(slot=0), self.analyze(slot=1)
        aid = first["id"]
        self.s.db.execute("INSERT INTO rag_evidence VALUES(?,?,?,?)", (second["id"], "other-analysis-only", "data", "{}"))
        with self.assertRaises(sqlite3.IntegrityError):
            self.s.db.execute("INSERT INTO rag_claim_evidence VALUES(?,?,?)", (aid, "claim-1", "other-analysis-only"))
        self.s.db.rollback()
        self.assertFalse(self.s.db.execute("pragma foreign_key_check").fetchall())

    def test_analysis_graph_connects_saved_claims_calculations_and_actual_clauses(self):
        clause = self.f.publish(environment="research")
        result = self.analyze(slot=48)
        graph = knowledge_core.graph(self.s, Access(), object_id=result["id"])
        types = {n["type"] for n in graph["nodes"]}
        self.assertTrue({"analysis", "evidence_claim", "evidence_calculation", "clause"} <= types)
        self.assertTrue(any(e["source"] == result["id"] and e["relation"] == "has_claim" for e in graph["edges"]))
        self.assertTrue(any(e["target"] == clause["id"] and e["relation"] == "cites_clause" for e in graph["edges"]))
        self.assertTrue(any(e["target"] == self.f.fixture.pred["id"] and e["relation"] == "uses_saved_object" for e in graph["edges"]))
        self.assertLessEqual(len(graph["nodes"]), 500)
        self.assertFalse(any(n.get("environment") == "synthetic" for n in graph["nodes"]))
        denied = knowledge_core.graph(self.s, replace(Access(), scopes=("other",)), object_id=result["id"])
        self.assertEqual(denied["nodes"], [])
        denied = knowledge_core.graph(self.s, replace(Access(), visibilities=("public",)), object_id=result["id"])
        self.assertEqual(denied["nodes"], [])

    def test_pure_document_intent_omits_unrequested_numeric_claims_and_weather_gaps(self):
        result = self.analyze(slot=48)
        command = wb.Command(**self.f.body())
        view = wb.context(self.s, command.source_key, command.date.isoformat(), command.model_id, command.record_id,
                          command.mode, command.until, command.basis, task_id=command.task_id)
        bundle = rag_evidence.build(view, command, {"requested_evidence":["documents", "relations"]},
                                    result["tools"], result["citations"], {})
        self.assertFalse(any(e["kind"] in {"data", "calculation"} for e in bundle["evidence"]))
        self.assertFalse(any("天气" in c["text"] or "温度" in c["text"] for c in bundle["claims"]))
        self.assertTrue(any("资料" in c["text"] for c in bundle["claims"]))


if __name__ == "__main__":
    unittest.main()
