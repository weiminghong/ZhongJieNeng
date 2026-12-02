"""Synthetic fixtures verify structural evidence and permission-first retrieval."""

import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

from cecep_console import knowledge_core as core
from cecep_console import knowledge_structure as structure
from cecep_console.knowledge_api import Upload
from cecep_console.storage import Store, encoded
from cecep_console.serving import now


class RagStructureTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        base = Path(self.temp.name)
        self.env = patch.dict(os.environ, CECEP_DB_PATH=str(base / "db.sqlite3"),
                              CECEP_KNOWLEDGE_ROOT=str(base / "originals"),
                              CECEP_KNOWLEDGE_EMBED_BACKEND="", CECEP_KNOWLEDGE_EMBED_MODEL="")
        self.env.start()
        self.store = Store()
        self.store.initialize()
        self.access = core.Access()

    def tearDown(self):
        self.store.close()
        self.env.stop()
        self.temp.cleanup()

    def add(self, text, **changes):
        meta = dict(title="结构测试资料", issuer="测试", document_number="测试-1", source_url="",
                    published_at=None, effective_from="2024-01-01", effective_to=None,
                    region="山东", market="现货", scope="market:shandong", authority="unverified",
                    environment="research", visibility="internal")
        meta.update(changes)
        result = core.upload(self.store, meta, "test.txt", text.encode(), "测试人", "结构测试", uuid4().hex, self.access)
        for action in ("submit", "approve", "publish"):
            result = core.publish(self.store, result["version"]["id"], action, "测试人", "合成夹具已核对", uuid4().hex, self.access, True)
        return result

    def test_section_parent_and_cross_page_continuation_keep_original_anchors(self):
        clauses = [
            dict(id="heading", text="第一章 费用", anchor={"page": 1}, kind="paragraph"),
            dict(id="article", text="第一条 核算按独立资料执行。", anchor={"page": 1}, kind="paragraph"),
            dict(id="footer", text="— 1 —", anchor={"page": 1}, kind="paragraph"),
            dict(id="continued", text="但资料不齐时不得推算正式金额。", anchor={"page": 2}, kind="paragraph"),
            dict(id="next", text="第二条 另外规定。", anchor={"page": 2}, kind="paragraph"),
        ]
        nodes = structure.build(clauses)["nodes"]
        self.assertEqual(nodes[1]["parent_clause_id"], "heading")
        self.assertEqual(nodes[3]["group_clause_id"], "article")
        self.assertEqual(nodes[3]["anchor"], {"page": 2})
        self.assertEqual(nodes[4]["group_clause_id"], "next")

    def test_page_and_cover_title_is_not_a_substantive_retrieval_hit(self):
        self.assertFalse(core.substantive_text("1 电力市场运行基本规则"))
        self.assertFalse(core.substantive_text("1\n电力市场运行基本规则"))
        self.assertTrue(core.substantive_text("1 应当遵守电力市场运行基本规则"))
        self.assertTrue(core.substantive_text("1 电力市场运行基本规则\n第一条 明确交易参与者权利。"))
        value = self.add("1 电力市场运行基本规则\n\n第一条 电力市场成员应当按要求公开信息。")
        found = core.search(self.store, "电力市场运行基本规则", self.access)
        self.assertFalse(any(hit["text"] == "1 电力市场运行基本规则" for hit in found["hits"]))
        self.assertEqual(core.get_clause(self.store, value["clauses"][0]["id"], self.access)["text"], "1 电力市场运行基本规则")

    def test_table_chunks_repeat_real_header_and_notes_keep_table_relation(self):
        rows = [["时段", "电量（MWh）"]] + [[str(i), str(i * 2)] for i in range(60)]
        table = dict(id="table", text="\n".join("\t".join(r) for r in rows),
                     kind="table", anchor={"table": 1, "rows": rows})
        values = list(structure.chunks(table, max_chars=100))
        self.assertGreater(len(values), 2)
        self.assertTrue(all(x.startswith("时段\t电量（MWh）") and len(x) <= 100 for x in values))
        projection = structure.build([table, dict(id="note", text="注：电量为研究估算。", kind="paragraph", anchor={"paragraph": 2})])
        self.assertEqual(projection["nodes"][1]["parent_clause_id"], "table")
        self.assertEqual(projection["nodes"][1]["role"], "table_note")
        preceding = structure.build([dict(id="unit", text="单位：兆瓦时", kind="paragraph", anchor={"paragraph": 1}), table])
        self.assertEqual(preceding["nodes"][0]["parent_clause_id"], "table")
        self.assertEqual(preceding["nodes"][0]["group_clause_id"], "table")

    def test_projection_is_append_only_idempotent_and_search_returns_qualified_context(self):
        value = self.add("第一章 业务说明\n\n第一条 光伏计量应独立核对。\n\n但缺少计量时不可直接核算。\n\n第二条 无关事项。")
        vid = value["version"]["id"]
        before = [tuple(x) for x in self.store.db.execute("SELECT * FROM knowledge_clause WHERE version_id=?", (vid,))]
        first = structure.project(self.store, vid, self.access, persist=True, actor="测试人", reason="核对投影")
        second = structure.project(self.store, vid, self.access, persist=True, actor="测试人", reason="再次检查")
        self.assertEqual(first["projection_id"], second["projection_id"])
        self.assertEqual(self.store.db.execute("SELECT count(*) FROM ml_object WHERE kind='knowledge_structure'").fetchone()[0], 1)
        found = core.search(self.store, "光伏计量", self.access, region="山东", market="现货", limit=1)
        texts = [x["text"] for x in found["context_clauses"]]
        self.assertIn("第一章 业务说明", texts)
        self.assertIn("但缺少计量时不可直接核算。", texts)
        self.assertNotIn("第二条 无关事项。", texts)
        self.assertTrue(all(x["citation"]["version_id"] == vid for x in found["context_clauses"]))
        self.assertEqual(found["retrieval_trace"]["hits"][0]["clause_id"], found["hits"][0]["id"])
        self.assertEqual(before, [tuple(x) for x in self.store.db.execute("SELECT * FROM knowledge_clause WHERE version_id=?", (vid,))])
        self.assertEqual(core.search(self.store, "光伏计量", core.Access(scopes=("other",)), limit=1)["context_clauses"], [])

    def test_matching_old_document_is_not_hidden_by_a_thousand_foreign_versions(self):
        value = self.add("第一条 光伏计量应独立核对。")
        base = dict(self.store.db.execute("SELECT * FROM knowledge_version WHERE version_id=?", (value["version"]["id"],)).fetchone())
        timestamp = now()
        with self.store.db:
            for i in range(1001):
                doc, vid = f"foreign_doc_{i}", f"foreign_version_{i}"
                self.store.db.execute("INSERT INTO knowledge_document VALUES(?,?,?,?)", (doc, "异域测试资料", timestamp, "测试人"))
                row = dict(base, document_id=doc, version_id=vid, region="浙江", scope="other", document_number=f"foreign-{i}")
                self.store.db.execute(f"INSERT INTO knowledge_version ({','.join(row)}) VALUES ({','.join('?' for _ in row)})", list(row.values()))
                for state in ("submitted", "approved", "published"):
                    self.store.db.execute("INSERT INTO knowledge_event VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                                          (uuid4().hex, vid, "publication", state, "测试人", "合成夹具", "test", 0, timestamp, uuid4().hex, "test"))
        found = core.search(self.store, "光伏计量", core.Access(scopes=("market:shandong",)), region="山东")
        self.assertEqual(found["hits"][0]["version_id"], value["version"]["id"])
        self.assertEqual(found["retrieval_trace"]["eligible_versions"], 1)

    def test_truncation_is_reported_and_search_does_not_write_trace(self):
        self.add("\n\n".join(f"第{i}条 光伏计量{i}。" for i in range(1, 6)))
        before = self.store.db.total_changes
        with patch.object(core, "MAX_RETRIEVAL_CHUNKS", 2):
            found = core.search(self.store, "光伏计量", self.access)
        self.assertTrue(found["candidate_scope_truncated"])
        self.assertEqual(found["retrieval_trace"]["eligible_chunks"], 5)
        self.assertEqual(found["retrieval_trace"]["considered_chunks"], 2)
        self.assertEqual(self.store.db.total_changes, before)

    def test_unknown_metadata_stays_draft_and_never_assumes_shandong_or_spot(self):
        form = Upload(title="待核资料", filename="pending.txt", content_base64="YQ==", actor="测试人", reason="待核", key="pending")
        meta = form.model_dump(exclude={"filename", "content_base64", "document_id", "parent_version_id", "actor", "reason", "key"})
        value = core.upload(self.store, meta, form.filename, "第一条 测试资料。".encode(), form.actor, form.reason, form.key, self.access)
        self.assertEqual(value["version"]["region"], "待核实")
        self.assertEqual(value["version"]["market"], "待核实")
        self.assertEqual(len(value["version"]["metadata_gaps"]), 4)
        with self.assertRaisesRegex(ValueError, "请先核实"):
            core.publish(self.store, value["version"]["id"], "submit", "测试人", "尝试提交", "submit-pending", self.access)
        self.assertFalse(core.search(self.store, "测试资料", self.access)["hits"])


if __name__ == "__main__":
    unittest.main()
