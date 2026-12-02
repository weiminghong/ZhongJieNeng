"""Exercise saved-data RAG through HTTP, normally against an isolated acceptance copy.

The default run reads existing records and saves analysis receipts only. Passing
--create-revision additionally runs one existing intraday model; no training,
document upload, rule publication, business parameters or settlement writes occur.
Authentication is read only from the named environment variable and never printed.
"""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
from urllib.error import HTTPError
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import Request, urlopen


class ApiFailure(Exception):
    def __init__(self, status):
        self.status = status
        super().__init__(f"HTTP {status}")


class Acceptance:
    def __init__(self, args):
        self.args = args
        self.base = args.base_url.rstrip("/")
        address = urlsplit(self.base)
        if address.scheme not in {"http", "https"} or not address.hostname or address.username or address.password:
            raise ValueError("base_url须为不含凭据的HTTP服务地址")
        self.cookie = os.environ.get(args.cookie_env, "")
        if not self.cookie:
            raise ValueError("指定环境变量中没有验收登录会话")
        self.checks = []
        self.analyses = []
        self.revision_created = None
        self.case_coverage = []
        self.policy_probes = []
        self.source = args.source
        self.day = args.date

    def api(self, path, params=None, body=None):
        url = self.base + path + (("?" + urlencode(params)) if params else "")
        data = json.dumps(body, ensure_ascii=False, allow_nan=False).encode() if body is not None else None
        request = Request(url, data=data, headers={"Cookie": self.cookie, "Content-Type": "application/json"})
        try:
            with urlopen(request, timeout=self.args.timeout) as response:
                return json.loads(response.read())
        except HTTPError as exc:
            # Bodies and headers may carry diagnostics or session information; never log them.
            raise ApiFailure(exc.code) from None

    def note(self, name, status, detail):
        self.checks.append(dict(name=name, status=status, detail=detail))

    def check(self, condition, name, detail="已核对"):
        if not condition:
            self.note(name, "failed", detail)
            raise AssertionError(name)
        self.note(name, "passed", detail)

    def query(self, **extra):
        return dict(source_key=self.source, trading_date=self.day, **extra)

    def analyze(self, label, *, reason=None, expect_policy_time_absence=False, **extra):
        body = dict(action="analyze", source_key=self.source, date=self.day, actor=self.args.actor,
                    reason=reason or "核对当前保存数据、预测与依据；区分数值事实、研究假设和仍缺的业务资料。", **extra)
        result = self.api("/api/v1/workspace/commands", body=body)
        aid = result["id"]
        self.analyses.append(aid)
        bundle = result.get("evidence_bundle") or {}
        self.check(bundle.get("protocol") == "business_evidence_v1", label + "：证据协议")
        evidence = {item["id"]: item for item in bundle.get("evidence", [])}
        claims = bundle.get("claims", [])
        self.check(bool(claims), label + "：存在逐条结论")
        self.check(len(evidence) == len(bundle.get("evidence", [])), label + "：证据标识不重复")
        self.check(all(eid in evidence for claim in claims for eid in claim["evidence_ids"]),
                   label + "：所有结论的证据关联有效")
        self.check(all(claim["evidence_ids"] for claim in claims if claim["status"] == "supported"),
                   label + "：已支持的结论均有依据")
        context = bundle.get("context", {})
        self.check(context.get("source_key") == self.source and context.get("date") == self.day,
                   label + "：来源与日期一致")
        self.check(bool(context.get("source_hash")), label + "：保存数据版本")
        clauses = [e for e in evidence.values() if e["kind"] == "clause"]
        self.check(all(e.get("environment") != "synthetic" for e in clauses), label + "：默认引用无合成政策")
        self.check(bundle.get("policy_scope", {}).get("applicability_checked") is False,
                   label + "：检索未冒充业务适用判定")
        for item in clauses:
            citation = item["citation"]
            self.check(bool(citation.get("clause_id") and citation.get("version_id")),
                       label + "：引用绑定具体条款版本")
            clause = self.api("/api/v1/knowledge/clauses/" + quote(citation["clause_id"], safe=""))
            clause = clause.get("clause", clause)
            self.check(clause.get("version_id") == citation["version_id"], label + "：引用原文可定位")
        if not clauses:
            trace = bundle.get("retrieval", {}).get("retrieval") or {}
            if expect_policy_time_absence and trace.get("eligible_versions") == 0:
                expected = datetime.fromisoformat(f"{self.day}T{extra['until']}:00+08:00").astimezone(timezone.utc)
                actual = datetime.fromisoformat(trace.get("filters", {}).get("knowledge_at", "").replace("Z", "+00:00"))
                self.check(actual == expected, label + "：政策检索使用历史知识截止")
                self.check(trace.get("authorized_scope_checked") is True and not trace.get("hits")
                           and bool(trace.get("gaps")) and bool(bundle.get("gaps")),
                           label + "：不可见政策未被引用且知识缺口已说明")
                self.note(label + "：未来政策正确缺席", "expected_absence",
                          "该历史时点没有可引用的已发布资料；已验证时间筛选和缺口提示，此分支未验证原文定位")
            else:
                self.note(label + "：官方原文引用定位", "skipped", "当前问题没有命中已发布条款；未补造政策")
        saved = self.api("/api/v1/workspace/analysis/" + quote(aid, safe="") + "/evidence")
        self.check(saved == bundle, label + "：保存证据重读一致")
        return result

    def run(self):
        catalog = self.api("/api/v1/workspace/catalog")
        source = next((s for s in catalog["sources"] if s["key"] == self.source), None)
        self.check(source is not None and source.get("source_mode") == "public_reference",
                   "公开来源校验", "仅使用已有公开历史数据")
        self.day = self.day or source.get("default_date")
        self.check(bool(self.day) and self.day in source.get("dates", []), "日期在已有数据范围内")
        probes = [
            ("电力市场信息披露规则由谁制定？", "第四十条"),
            ("经营主体和电网企业应向谁提供信息？", "第三十九条"),
            ("电力市场运营机构负责哪些职责？", "第六条"),
        ]
        for question, article in probes:
            result = self.api("/api/v1/knowledge/search", dict(q=question, region="全国", market="全部",
                              business_date=self.day, environment="research"))
            rank = next((i for i, hit in enumerate(result.get("hits", []), 1)
                         if hit.get("authority") == "official"
                         and "电力市场运行基本规则" in hit.get("document_title", "")
                         and article in hit.get("text", "")), None)
            self.policy_probes.append(dict(question=question, expected_article=article, actual_rank=rank,
                                      semantic_status=result.get("semantic", {}).get("status")))
            # The oracle is verified against existing originals and must not be adjusted to returned hits.
            self.note("官方政策定点检索：" + article, "passed" if rank is not None else "failed",
                      "命中排名：" + str(rank) + "；语义通道：" + str(result.get("semantic", {}).get("status")))
        if any(probe["actual_rank"] is None for probe in self.policy_probes):
            raise AssertionError("官方政策定点检索未命中已核验条款")
        daily = self.api("/api/v1/workspace/daily-forecasts", self.query())
        available = [t for t in daily["tasks"] if t.get("record_id") and t.get("predicted_points", 0)]
        if not available:
            self.note("已有预测分析", "skipped", "所选日期没有已保存模型预测；未运行模型补齐")
        for task in available:
            view = self.api("/api/v1/workspace/context", self.query(task_id=task["task"],
                            model_id=task["model_id"], record_id=task["record_id"], basis="snapshot"))
            result = self.analyze(task["name"], task_id=task["task"], model_id=task["model_id"],
                                  record_id=task["record_id"], basis="snapshot")
            bundle = result["evidence_bundle"]
            self.check(bundle["context"]["source_hash"] == view["metadata"]["source_hash"],
                       task["name"] + "：版本与保存预测一致")
            scope = bundle["policy_scope"]
            self.check(scope.get("region") is None and scope.get("market") is None,
                       task["name"] + "：数据地区未自动变成规则范围")
            evidence_points = next((e["points"] for e in bundle["evidence"] if e.get("tool_name") == "核对预测与实际值"), [])
            self.check(evidence_points == view["points"], task["name"] + "：数字证据来自同一保存预测")

        task = available[0] if available else None
        if task:
            # No fixed prediction is forced into replay; the API must choose only a visible record or show absence.
            replay = self.analyze("历史截止分析", task_id=task["task"], mode="replay", until="12:00",
                                  expect_policy_time_absence=True)
            points = [p for e in replay["evidence_bundle"]["evidence"] for p in e.get("points", [])]
            self.check(all(p.get("actual") is None for p in points if p.get("slot", -1) >= 48),
                       "历史截止分析：未来实际值不可见")
            self.check(replay["evidence_bundle"]["context"]["until"] == "12:00", "历史截止分析：截止留痕")

        cases_analyzed = 0
        for task in available:
            cases = self.api("/api/v1/workspace/knowledge", self.query(task_id=task["task"],
                             model_id=task["model_id"], record_id=task["record_id"], basis="snapshot"))
            records = cases.get("records", [])
            self.case_coverage.append(dict(task=task["task"], name=task["name"], existing_cases=len(records),
                                           status="available" if records else "no_existing_case"))
            if not records:
                continue
            self.check(all(c.get("source_key") == self.source and c.get("task") == task["task"]
                           and c.get("date", "9999") <= self.day for c in records),
                       task["name"] + "：已有案例的来源任务日期关联")
            result = self.analyze(task["name"] + "历史经验分析", task_id=task["task"], model_id=task["model_id"],
                                  record_id=task["record_id"], basis="snapshot",
                                  reason="请检索已确认复核案例中的预测偏差意见，结合当前预测与实际值复盘；说明哪些历史经验可参考，不把意见当成本次因果。")
            cited = [c for c in result.get("citations", []) if c.get("kind") == "confirmed_case"]
            known = {r["id"]: r for r in records}
            self.check(bool(cited), task["name"] + "：实际分析引用了已确认复核案例")
            self.check(all(c["id"] in known for c in cited), task["name"] + "：引用来自已核对案例集合")
            self.check(all(known[c["id"]].get("source_hash") == result["evidence_bundle"]["context"]["source_hash"] for c in cited),
                       task["name"] + "：案例与当前分析数据版本一致")
            evidence = result["evidence_bundle"]["evidence"]
            bound = {e.get("source_reference"): e["id"] for e in evidence if e["kind"] == "case"}
            self.check(all(c["id"] in bound for c in cited), task["name"] + "：案例进入逐结论证据包")
            self.check(all(any(bound[c["id"]] in claim["evidence_ids"] for claim in result["evidence_bundle"]["claims"])
                           for c in cited), task["name"] + "：历史案例确实支持本次分析条目")
            cases_analyzed += 1
        if not cases_analyzed:
            self.note("已有案例用于后续分析", "skipped", "六项可用任务均未找到已有案例；未创建人工意见凑验收")

        plans = self.api("/api/v1/business/plans", self.query(usage="research")).get("plans", [])
        if not plans:
            self.note("保存方案及核算分析", "skipped", "所选日期没有已有方案；未生成参数或金额")
        for plan in plans[:self.args.max_plans]:
            detail = self.api("/api/v1/business/plans/" + quote(plan["id"], safe=""), self.query())
            for obj in [detail["plan"], *detail.get("settlements", [])[:1]]:
                result = self.analyze("保存业务对象", business_object_id=obj["id"])
                bundle = result["evidence_bundle"]
                self.check(bundle["context"].get("record_id") == obj["record_id"], "保存业务对象：预测绑定一致")
                expected = detail["plan"].get("input_source_hash")
                if expected:
                    self.check(bundle["context"]["source_hash"] == expected, "保存业务对象：沿用原输入版本")
            if not detail.get("settlements"):
                self.note("保存核算分析", "skipped", "该方案没有已有核算结果；未补算金额")

        intraday = self.api("/api/v1/workspace/intraday-catalog", dict(trading_date=self.day))
        history = intraday.get("history", [])
        if not history and self.args.create_revision:
            pairs = {"pv_day_ahead_reference": "pv_intraday_reference", "prebid_spread_reference": "intraday_spread_reference"}
            pair = next(((b, m) for b in intraday.get("baselines", []) for m in intraday.get("models", [])
                         if pairs.get(b["task"]) == m["task"]), None)
            if pair:
                base, model = pair
                revision = self.api("/api/v1/workspace/intraday-revisions", body=dict(baseline_id=base["id"],
                    model_id=model["id"], date=self.day, cutoff="12:00", actor=self.args.actor,
                    reason="验收已有权重生成日内修订的证据关联与截止保护"))
                self.revision_created = revision["id"]
                history = [revision]
            else:
                self.note("日内修订执行", "skipped", "没有兼容的既有基线和日内模型；未训练或切换数据")
        if history:
            revision = self.api("/api/v1/workspace/intraday-revisions/" + quote(history[0]["id"], safe=""),
                                dict(trading_date=self.day))
            result = self.analyze("日内修订分析", business_object_id=revision["id"])
            bundle = result["evidence_bundle"]
            points = next((e["points"] for e in bundle["evidence"] if e.get("tool_name") == "核对保存的日内修订"), [])
            self.check(points == revision["points"], "日内修订分析：基线修订差量完整保留")
            self.check(bundle["context"]["record_id"] == revision["baseline_id"], "日内修订分析：日前基线绑定")
        else:
            self.note("日内修订分析", "skipped", "没有保存修订，且未要求生成；未把常规预测冒充日内修订")

    def report(self):
        failed = sum(c["status"] == "failed" for c in self.checks)
        skipped = sum(c["status"] == "skipped" for c in self.checks)
        expected_absence = sum(c["status"] == "expected_absence" for c in self.checks)
        return dict(protocol="rag_http_acceptance_v1", checked_at=datetime.now(timezone.utc).isoformat(),
                    source=self.source, date=self.day, status="failed" if failed else "partial" if skipped else "passed",
                    checks=self.checks, passed=sum(c["status"] == "passed" for c in self.checks),
                    failed=failed, skipped=skipped, expected_absence=expected_absence,
                    expected_absences=[c for c in self.checks if c["status"] == "expected_absence"],
                    unverified_branches=[c for c in self.checks if c["status"] == "skipped"],
                    case_coverage=self.case_coverage,
                    unavailable_case_inputs=[c for c in self.case_coverage if c["status"] == "no_existing_case"],
                    official_policy_probes=self.policy_probes, analysis_ids=self.analyses,
                    created_revision=self.revision_created,
                    limits="HTTP验证结论与证据引用完整；三个官方条款定点题不代表全面检索效果。没有既有案例的任务逐项列出，未声称其经验链已验证。数据库外键、权限矩阵与缺资料分支须由独立测试核验。")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:18503")
    parser.add_argument("--cookie-env", default="CECEP_QA_COOKIE")
    parser.add_argument("--source", default="market:shandong")
    parser.add_argument("--date")
    parser.add_argument("--actor", default="RAG业务验收")
    parser.add_argument("--timeout", type=float, default=90)
    parser.add_argument("--max-plans", type=int, default=2)
    parser.add_argument("--create-revision", action="store_true")
    parser.add_argument("--output")
    args = parser.parse_args()
    try:
        run = Acceptance(args)
    except ValueError as exc:
        print(json.dumps(dict(status="not_started", reason=str(exc)), ensure_ascii=False))
        return 2
    try:
        run.run()
    except AssertionError:
        pass
    except ApiFailure as exc:
        run.note("接口验收", "failed", f"HTTP {exc.status}；响应原文未写入收据")
    except Exception as exc:
        run.note("验收执行", "failed", "未完成，异常类型：" + type(exc).__name__)
    report = run.report()
    output = json.dumps(report, ensure_ascii=False, indent=2)
    if args.output:
        Path(args.output).write_text(output, encoding="utf-8")
    print(output)
    return 1 if report["failed"] else 2 if report["skipped"] else 0


if __name__ == "__main__":
    sys.exit(main())
