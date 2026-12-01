"""Synthetic written clauses and independent hand totals; no market claims."""

import copy
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from cecep_console import knowledge_core as knowledge, rule_tools as rules
from cecep_console.rules_api import router
from cecep_console.storage import Store, encoded
from cecep_console.serving import now


class RuleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.env = patch.dict(os.environ, CECEP_DB_PATH=str(self.base/"db.sqlite3"), CECEP_ML_WORKER="0",
                              CECEP_KNOWLEDGE_ROOT=str(self.base/"originals"), CECEP_KNOWLEDGE_EMBED_BACKEND="",
                              CECEP_KNOWLEDGE_EMBED_MODEL="", CECEP_KNOWLEDGE_ACCESS_JSON="")
        self.env.start(); self.store = Store(); self.store.initialize()
        self.access = knowledge.Access()
        self.metadata = dict(title="合成研究条例：每兆瓦时费用10元", issuer="自动化测试的明确合成来源", document_number="SYNTHETIC-TEST",
                             source_url="", published_at="2024-01-01T00:00:00.000000Z", effective_from="2024-01-01", effective_to="2025-12-31",
                             region="山东", market="现货", scope="market:shandong", authority="unverified", environment="synthetic", visibility="public")
        doc = knowledge.upload(self.store, self.metadata, "synthetic-rule.txt",
                               "明确合成条例，仅供测试：日前量价加实时偏差量价，扣除每MWh费用10元；不得作为正式市场规则。".encode(),
                               "测试文档登记人", "登记合成手算依据", "document", self.access)
        self.version = doc["version"]["id"]; self.clause = doc["clauses"][0]["id"]
        for action in ("submit", "approve", "publish"):
            knowledge.publish(self.store, self.version, action, "测试文档复核人", "确认合成条款", action, self.access, True)
        self.hour = dict(hour=0, bid_mwh=8, actual_mw=[10,10,10,10], da_price=100, rt_prices=[120,120,120,120])
        self.draft = dict(name="合成小时费用规则", clause_id=self.clause, region="山东", market="现货",
                          effective_from="2024-01-01", effective_to="2025-12-31", usage="research_only",
                          parameters=dict(fee_yuan_mwh=10,min_bid_mwh=0,max_bid_mwh=None,deviation_tolerance_mwh=0,penalty_yuan_mwh=0), examples=[dict(name="手算：800+240-100=940",
                          input=dict(hours=[self.hour]), expected=dict(value=940, reference=1100, delta=-160, fee=100, penalty=0, settled_hours=1))])

    def tearDown(self):
        self.store.close(); self.env.stop(); self.temp.cleanup()

    def create(self, **kw):
        return rules.create_rule(self.store, dict(self.draft, **kw), "测试规则登记人", "依据合成条款建立研究规则")

    def approve(self, rule):
        tested = rules.test_rule(self.store, rule["id"], "测试计算复核人", "独立手算值核对")
        self.assertTrue(tested["latest_test"]["passed"])
        return rules.decide_rule(self.store, rule["id"], "approve", "测试发布人", "确认仅限研究")

    def client(self):
        app = FastAPI()
        app.include_router(router)
        @app.exception_handler(ValueError)
        async def invalid(request, exc):
            return JSONResponse(status_code=400, content=dict(detail=str(exc)))
        return TestClient(app)

    def test_http_draft_cannot_invent_missing_zero_parameters(self):
        body=dict(action='draft',draft=copy.deepcopy(self.draft),actor='测试规则人',reason='明确测试缺省数值拒绝')
        body['draft']['parameters'].pop('fee_yuan_mwh')
        with self.client() as client:
            result=client.post('/api/v1/rules/commands',json=body)
        self.assertEqual(result.status_code,400,result.text)
        self.assertIn('缺省不能代替零',result.json()['detail'])

    def test_hand_totals_real_test_receipts_and_actual_run(self):
        created = self.create()
        self.assertEqual(created["state"], "draft")
        with self.assertRaises(ValueError):
            rules.decide_rule(self.store, created["id"], "approve", "测试发布人", "不能跳过测试")
        approved = self.approve(created)
        self.assertEqual([e["state"] for e in approved["history"]], ["draft", "tested", "approved"])
        run = rules.run_rule(self.store, approved["id"], dict(hours=[self.hour]), "现货", "2024-05-01", "测试运行人", "执行真实确定性计算", region="山东")
        self.assertEqual(run["result"]["value"], 940)
        self.assertEqual(run["evidence"]["version_id"], self.version)
        self.assertFalse(run["production_eligible"])
        saved = self.store.db.execute("SELECT * FROM agent_rule_run WHERE run_id=?", (run["id"],)).fetchone()
        self.assertEqual(saved["definition_hash"], approved["definition_hash"])
        self.assertEqual(saved["state"], "succeeded")
        self.assertEqual(self.store.db.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_failed_expected_values_stay_draft_and_cannot_be_approved(self):
        examples = copy.deepcopy(self.draft["examples"]); examples[0]["expected"]["value"] = 941
        rule = self.create(examples=examples)
        failed = rules.test_rule(self.store, rule["id"], "测试复核人", "故意错误手算值")
        self.assertFalse(failed["latest_test"]["passed"])
        self.assertEqual(failed["state"], "draft")
        with self.assertRaises(ValueError):
            rules.decide_rule(self.store, rule["id"], "approve", "测试发布人", "不得宽放误差")
        with self.assertRaises(Exception):
            rules._event(self.store, rule["id"], "approved", "绕过调用", "数据库也须拒绝")
        self.store.db.rollback()

    def test_missing_hours_negative_prices_and_explicit_penalty(self):
        rule = self.create()
        incomplete = dict(self.hour, hour=1, actual_mw=[10,None,10,10])
        result = rules.calculate_hourly(rule, [self.hour, incomplete])
        self.assertEqual(result["settled_hours"], 1)
        self.assertEqual(result["value"], 940)
        self.assertIsNone(result["hours"][1]["value"])
        negative = dict(self.hour, bid_mwh=0, actual_mw=[-4]*4, da_price=-20, rt_prices=[-10]*4)
        signed = rules.calculate_hourly(rule, [negative])
        self.assertEqual(signed["value"], 0)
        self.assertEqual(signed["hours"][0]["negative_intervals"], 4)
        penalized = rules.calculate_hourly(dict(rule, parameters=dict(fee_yuan_mwh=10, deviation_tolerance_mwh=1, penalty_yuan_mwh=50)), [self.hour])
        self.assertEqual(penalized["penalty"], 50)
        self.assertEqual(penalized["value"], 890)
        from cecep_console.public_settlement import calculate_points
        points = [dict(slot=i, actual=10, predicted=8, rt_price=120) for i in range(4)]
        original = calculate_points(points, {i:dict(da_price=100) for i in range(4)}, 1, 10)
        self.assertEqual(original["value"], rules.calculate_hourly(rule, [self.hour])["value"])
        self.assertEqual(original["reference"], rules.calculate_hourly(rule, [self.hour])["reference"])

    def test_conflicting_rules_rejected_until_previous_is_retired(self):
        first = self.approve(self.create())
        second = self.create(name="另一条相同期间规则")
        rules.test_rule(self.store, second["id"], "测试复核人", "执行样例")
        with self.assertRaises(ValueError):
            rules.decide_rule(self.store, second["id"], "approve", "测试发布人", "冲突必须拒绝")
        rules.decide_rule(self.store, first["id"], "retire", "测试发布人", "明确停用旧版")
        approved = rules.decide_rule(self.store, second["id"], "approve", "测试发布人", "旧版停用后发布")
        self.assertEqual(approved["state"], "approved")
        with self.assertRaises(ValueError):
            rules.validate_for_scope(self.store, first["id"], "现货", "2024-05-01")

    def test_scope_policy_withdrawal_acl_and_production_are_not_bypassed(self):
        rule = self.approve(self.create())
        for market, day, region, environment in [("其他市场","2024-05-01","山东","research"), ("现货","2026-01-01","山东","research"),
                                                 ("现货","2024-05-01","浙江","research"), ("现货","2024-05-01","山东","production")]:
            with self.assertRaises(ValueError):
                rules.validate_for_scope(self.store, rule["id"], market, day, environment, region=region)
        with self.assertRaises(PermissionError):
            rules.create_rule(self.store, self.draft, "只读人", "不能越权", knowledge.Access(roles=("reader",)))
        with self.assertRaises(ValueError):
            rules._production(dict(authority="official", environment="production"), knowledge.Access(verified=True))
        knowledge.publish(self.store, self.version, "withdraw", "测试发布人", "撤回原依据", "withdraw", self.access)
        with self.assertRaises(ValueError):
            rules.validate_for_scope(self.store, rule["id"], "现货", "2024-05-01")
        self.assertTrue(rules.rule_detail(self.store, rule["id"])["tests"])

    def test_typed_whitelist_failure_runs_and_immutable_evidence(self):
        with self.assertRaises(ValidationError):
            self.create(parameters=dict(fee_yuan_mwh=10, sql="SELECT arbitrary"))
        with self.assertRaises(ValidationError):
            rules.Input.model_validate(dict(hours=[self.hour], python="arbitrary"))
        rule = self.approve(self.create(parameters=dict(fee_yuan_mwh=10, max_bid_mwh=9)))
        with self.assertRaises(ValueError):
            rules.run_rule(self.store, rule["id"], dict(hours=[dict(self.hour, bid_mwh=10)]), "现货", "2024-05-01", "测试运行人", "越界输入")
        self.assertEqual(self.store.db.execute("SELECT state FROM agent_rule_run ORDER BY rowid DESC LIMIT 1").fetchone()[0], "failed")
        for table in ("agent_rule", "agent_rule_test", "agent_rule_event", "agent_rule_run"):
            with self.assertRaises(Exception):
                self.store.db.execute("DELETE FROM "+table)
            self.store.db.rollback()

    def test_api_confirmation_replay_and_unknown_pending_request(self):
        with self.client() as client:
            body = dict(action="draft", draft=self.draft, actor="测试接口用户", reason="创建可审计规则草稿", key="draft-request")
            first = client.post("/api/v1/rules/commands", json=body)
            self.assertEqual(first.status_code, 200, first.text)
            self.assertEqual(client.post("/api/v1/rules/commands", json=body).json()["id"], first.json()["id"])
            self.assertEqual(self.store.db.execute("SELECT count(*) FROM agent_rule").fetchone()[0], 1)
            rid = first.json()["id"]
            base = dict(rule_id=rid, actor="测试接口用户", reason="实际操作测试")
            self.assertEqual(client.post("/api/v1/rules/commands", json=dict(base, action="approve", confirmed=True)).status_code, 400)
            self.assertEqual(client.post("/api/v1/rules/commands", json=dict(base, action="test")).status_code, 200)
            self.assertEqual(client.post("/api/v1/rules/commands", json=dict(base, action="approve")).status_code, 400)
            self.assertEqual(client.post("/api/v1/rules/commands", json=dict(base, action="approve", confirmed=True)).status_code, 200)
            run = dict(base, action="run", input=dict(hours=[self.hour]), trading_date="2024-05-01", market="现货", region="山东", key="run-request")
            result = client.post("/api/v1/rules/commands", json=run)
            self.assertEqual(result.status_code, 200, result.text)
            self.assertEqual(client.post("/api/v1/rules/commands", json=run).json()["id"], result.json()["id"])
            self.assertEqual(self.store.db.execute("SELECT count(*) FROM agent_rule_run").fetchone()[0], 1)
            changed = dict(run, reason="更改同一个提交")
            self.assertEqual(client.post("/api/v1/rules/commands", json=changed).status_code, 400)
            pending = dict(base, action="test", key="unknown-request")
            from cecep_console.rules_api import Command
            from cecep_console.storage import digest
            parsed = Command.model_validate(pending)
            h = digest(dict(request=parsed.model_dump(mode="json"), principal="intranet"))
            self.store.db.execute("INSERT INTO agent_rule_request VALUES(?,?,?,?,?)", (pending["key"], h, "intranet", "test", now())); self.store.db.commit()
            self.assertEqual(client.post("/api/v1/rules/commands", json=pending).status_code, 409)
            self.assertFalse(client.get("/api/v1/rules/catalog").json()["capabilities"]["production"])

    def test_explicit_policy_conflicts_and_revocation_block_new_use_but_keep_old_receipts(self):
        rule = self.approve(self.create())
        original = rules.run_rule(self.store, rule["id"], dict(hours=[self.hour]), "现货", "2024-05-01", "测试运行人", "冲突声明之前的真实运行")
        metadata = dict(self.metadata, title="另一份明确合成条例")
        peer = knowledge.upload(self.store, metadata, "other-synthetic.txt", "明确合成条例：测试用冲突声明，无真实市场效力。".encode(),
                                "测试文档登记人", "测试双向冲突资格", "other-document", self.access)
        vid = peer["version"]["id"]; cid = peer["clauses"][0]["id"]
        for action in ("submit", "approve", "publish"):
            knowledge.publish(self.store, vid, action, "测试文档复核人", "明确合成条款", "other-"+action, self.access, True)
        knowledge.relate(self.store, vid, self.version, cid, "conflicts_with", "测试关系复核人", "人工声明明确冲突，仅限合成测试", self.access)
        with self.assertRaisesRegex(ValueError, "冲突"):
            rules.validate_for_scope(self.store, rule["id"], "现货", "2024-05-01")
        reverse = dict(self.draft, name="冲突另一侧", clause_id=cid)
        with self.assertRaisesRegex(ValueError, "冲突"):
            rules.create_rule(self.store, reverse, "测试规则登记人", "另一侧同样不得执行")
        self.assertEqual(rules.rule_detail(self.store, rule["id"])["runs"][0]["id"], original["id"])

    def test_http_permission_context_protects_internal_rules_and_write_roles(self):
        doc = knowledge.upload(self.store, dict(self.metadata, visibility="internal", title="内部合成研究条例"), "internal-synthetic.txt",
                               "明确合成内部条例：研究费用样例，无正式市场效力。".encode(), "测试登记人", "验证规则访问控制", "internal-document", self.access)
        for action in ("submit", "approve", "publish"):
            doc = knowledge.publish(self.store, doc["version"]["id"], action, "测试文档复核人", "合成研究条款", "internal-"+action, self.access, True)
        rule = self.create(clause_id=doc["clauses"][0]["id"])
        policy = {"test-reader":dict(principal="known-reader", visibilities=["public","internal"], scopes=["market:shandong"],
                                    environments=["research","synthetic"], roles=["reader"])}
        import json
        with patch.dict(os.environ, CECEP_KNOWLEDGE_ACCESS_JSON=json.dumps(policy)), self.client() as client:
            self.assertEqual(client.get("/api/v1/rules/catalog").json()["rules"], [])
            self.assertEqual(client.get("/api/v1/rules/"+rule["id"]).status_code, 403)
            headers = {"x-knowledge-token":"test-reader"}
            self.assertEqual(client.get("/api/v1/rules/"+rule["id"], headers=headers).status_code, 200)
            catalog = client.get("/api/v1/rules/catalog", headers=headers).json()
            self.assertFalse(catalog["capabilities"]["can_draft"])
            result = client.post("/api/v1/rules/commands", json=dict(action="draft", draft=self.draft, actor="只读接口用户", reason="不得越权"), headers=headers)
            self.assertEqual(result.status_code, 403, result.text)


if __name__ == "__main__":
    unittest.main()
