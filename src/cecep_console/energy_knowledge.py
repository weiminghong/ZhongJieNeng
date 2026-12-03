"""Scope the existing RAG to provided project materials and explicitly bound rules."""
from __future__ import annotations

from pathlib import Path
import json
import os
import re
from .energy_store import initialize, opened, source, ident, encoded, now, digest, action, location
from .energy_imports import checked_file
from .knowledge_core import Access, upload, publish, search, get_clause, get_version
from .storage import Store


def knowledge_path():
    return os.environ.get("CECEP_ENERGY_KNOWLEDGE_DB_PATH", str(location().parent / "energy_knowledge.sqlite3"))


def import_project_documents(manifest_path, path=None, knowledge_db=None):
    """Technical ingestion of user-provided project materials, never official rules."""
    manifest_path = Path(manifest_path).resolve()
    items = json.loads(manifest_path.read_text(encoding="utf-8"))
    initialize(path)
    access = Access(principal="system:provided-project-import", environments=("research",), visibilities=("internal",), scopes=("energy_project",))
    with opened(path) as c:
        sid = source(c)["id"]
    results = []
    with Store(knowledge_db or knowledge_path()) as store:
        store.initialize()
        for item in items:
            root = manifest_path.parent
            original = checked_file(root, Path(item["path"]).name, item["sha256"])
            textfile = checked_file(root, Path(item["text_file"]).name, item["text_sha256"])
            # The existing knowledge original limit is 8MiB. Large slides retain the
            # actual asset separately; only verified extracted text is indexed.
            use_text = original.stat().st_size > 8*1024*1024
            file = textfile if use_text else original
            meta = dict(title=item["name"], issuer="用户提供项目材料", document_number="", source_url="", published_at=None,
                        effective_from="2026-12-03", effective_to=None, region="NP15", market="CAISO", scope="energy_project",
                        authority="unverified", environment="research", visibility="internal")
            key = "energy-project:"+item["sha256"]
            result = upload(store, meta, file.name, file.read_bytes(), access.principal, "用户授权项目资料接入；仅项目要求与架构参考，不是市场执行政策", key, access)
            vid = result["version"]["id"]
            from .knowledge_core import version_state
            for command, expected in (("submit", "draft"), ("approve", "submitted"), ("publish", "approved")):
                if version_state(store, vid) == expected:
                    publish(store, vid, command, access.principal, "原件哈希与解析技术核验；研究资料可检索，不构成企业业务批准或官方规则适用核验", key+":"+command, access, confirmed=True)
            with opened(path, write=True) as c:
                old = c.execute("SELECT id FROM energy_project_document WHERE source_id=? AND knowledge_version_id=?", (sid, vid)).fetchone()
                if not old:
                    oid = ident("project_document")
                    c.execute("INSERT INTO energy_project_document VALUES(?,?,?,?,?)", (oid, sid, vid, item["name"], encoded({**item, "indexed_extraction": use_text, "role": "project_requirement", "official_market_rule": False})))
                    action(c, access.principal, "project_material_indexed", oid, {"original_sha256": item["sha256"], "knowledge_version_id": vid, "official_market_rule": False})
            results.append({"title": item["name"], "version_id": vid, "role": "project_requirement"})
    return results


def retrieve(path, sid, question, *, mode, cutoff, access=None, knowledge_db=None):
    from .energy_contracts import instant
    if mode not in ("strict","reconstruction"):
        raise ValueError("请选择历史研究或严格事前核验")
    if mode == "strict":
        cutoff=instant(cutoff)
    with opened(path) as c:
        source(c, sid)
        rows = [dict(r) for r in c.execute("SELECT * FROM energy_project_document WHERE source_id=?", (sid,))]
        official = [dict(r) for r in c.execute("SELECT * FROM energy_document WHERE source_id=? AND market='CAISO'", (sid,))]
    access = access or Access(environments=("research",), scopes=("energy_project",))
    bindings = {x["knowledge_version_id"] for x in rows+official}
    if not bindings:
        return {"facts": [], "documents": [], "channels": [], "gaps": ["尚无绑定的项目资料或适用官方原文"]}
    with Store(knowledge_db or knowledge_path(), readonly=True) as store:
        result = search(store, question, access, region="NP15", market="CAISO", environment="research", knowledge_at=cutoff if mode == "strict" else None, limit=8)
        facts = []
        for hit in result.get("hits", []):
            if hit["version_id"] not in bindings:
                continue
            project = next((x for x in rows if x["knowledge_version_id"] == hit["version_id"]), None)
            terms=[x for x in re.split(r"\s+",question) if x]
            chunks=[dict(r) for r in store.db.execute("SELECT text,ordinal FROM knowledge_chunk WHERE clause_id=? ORDER BY ordinal",(hit["clause_id"],))]
            chunk=max(chunks,key=lambda x:sum(t in x["text"] for t in terms)) if chunks else {"text":hit["text"],"ordinal":0}
            excerpt=chunk["text"][:900]
            anchor=hit.get("anchor",{})
            position="表格"+str(anchor["table"]) if isinstance(anchor,dict) and anchor.get("table") else "段落"+str(anchor["paragraph"]) if isinstance(anchor,dict) and anchor.get("paragraph") else hit.get("heading","原文摘录")
            facts.append({"id": "document-"+hit["clause_id"], "kind": "project_document" if project else "policy_reference", "name": hit["citation"].get("title", hit.get("heading", "项目原文")), "text": excerpt, "value": None, "unit": "", "start": None,
                          "document_id": project["id"] if project else None, "clause_id": hit["clause_id"], "anchor": hit.get("anchor", hit.get("anchor_json")), "official_market_rule": not bool(project),
                          "source_location":position+" · 摘录", "excerpt_ordinal":chunk["ordinal"],
                          "use": "当前项目要求与架构参考，非历史业务日已知政策" if project else "仅条款引用，执行适用性另行核验"})
    return {"facts": facts, "documents": [{"id": x["id"], "title": x["title"], "role": "项目要求与架构资料"} for x in rows],
            "channels": result.get("retrieval_trace", {}).get("channels", []), "gaps": result.get("retrieval_trace", {}).get("gaps", []), "official_rules": len(official)}


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("manifest")
    parser.add_argument("--db")
    parser.add_argument("--knowledge-db")
    args = parser.parse_args()
    print(encoded(import_project_documents(args.manifest, args.db, args.knowledge_db)))
