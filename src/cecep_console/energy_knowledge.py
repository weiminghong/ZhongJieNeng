"""Scope the existing RAG to provided project materials and explicitly bound rules."""
from __future__ import annotations

from pathlib import Path
import hashlib
import json
import os
import re
from .energy_store import initialize, opened, source, ident, encoded, now, digest, action, location
from .energy_imports import checked_file
from .knowledge_core import Access, upload, publish, search, get_clause, get_version
from .storage import Store


def knowledge_path():
    return os.environ.get("CECEP_ENERGY_KNOWLEDGE_DB_PATH", str(location().parent / "energy_knowledge.sqlite3"))


def _append_project_extraction(store, item, original, extraction, access, previous=None):
    """Private, bounded technical import; ordinary uploads keep their 8MiB limit.

    Unlike the old text-only fallback, both original download endpoints retain
    the actual Office file. The extraction is a separate append-only record.
    """
    from . import knowledge_core as core
    from .energy_document_extraction import as_knowledge
    from .knowledge_structure import chunks, project
    key = "energy-project-structure:" + item["sha256"] + ":" + extraction["protocol"] + ":" + extraction["extraction_sha256"]
    metadata = dict(title=item["name"], issuer="用户提供项目材料", document_number="", source_url="", published_at=None,
                    effective_from="2026-12-03", effective_to=None, region="NP15", market="CAISO", scope="energy_project",
                    authority="unverified", environment="research", visibility="internal")
    request_hash = digest(dict(original_sha256=item["sha256"], extraction_sha256=extraction["extraction_sha256"],
                               protocol=extraction["protocol"], metadata=metadata, actor=access.principal))
    prior = store.db.execute("SELECT * FROM knowledge_request WHERE request_key=?", (key,)).fetchone()
    if prior:
        if prior["request_hash"] != request_hash:
            raise ValueError("项目资料解析标记已绑定其他内容")
        return prior["version_id"], key
    core.require_role(access, "editor")
    if not core.allowed(metadata, access):
        raise PermissionError("当前身份无权接入此项目资料")
    clauses, status, parser, media, parse_notice = as_knowledge(extraction)
    if not clauses:
        raise ValueError("项目资料没有安全可索引的文字或结构定位")
    # This private technical channel exposes only the extracted portions. Missing
    # picture text is never represented as complete parsing or business approval.
    parse_notice = "项目资料技术索引，仅已提取部分可检索；完整覆盖状态另列。" + parse_notice
    base = core.root(store)
    base.mkdir(parents=True, exist_ok=True)
    base.chmod(0o700)
    raw = original.read_bytes()
    if hashlib.sha256(raw).hexdigest() != item["sha256"]:
        raise ValueError("摄取前原件校验变化，请重新核对")
    filename = original.name
    if len(raw) > core.MAX_BYTES:
        # The immutable knowledge schema also caps bytes at 8MiB. Do not lie
        # about the size or type: this is a separately named technical text
        # asset; the energy project binding keeps the actual original download.
        filename += ".结构摘录.txt"
        media = "text/plain"
        parse_notice += " 超限Office原件保留在项目原件入口；此知识版本的文件为明确命名的结构摘录文本。"
        raw = (parse_notice + "\n\n" + "\n\n".join(
            c["heading"] + "\n" + c["text"] for c in clauses)).encode("utf-8")
    if not raw or len(raw) > core.MAX_BYTES:
        raise ValueError("项目资料结构摘录超出知识文件大小限制")
    stored_hash = hashlib.sha256(raw).hexdigest()
    relative = stored_hash + Path(filename).suffix.lower()
    destination = base / relative
    try:
        fd = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        if destination.is_symlink() or hashlib.sha256(destination.read_bytes()).hexdigest() != stored_hash:
            raise ValueError("项目资料原件存储校验失败")
    else:
        with os.fdopen(fd, "wb") as f:
            f.write(raw); f.flush(); os.fsync(f.fileno())
    parent = core.get_version(store, previous, access) if previous else None
    document_id = parent["document_id"] if parent else ident("document")
    store.db.execute("BEGIN IMMEDIATE")
    try:
        prior = store.db.execute("SELECT * FROM knowledge_request WHERE request_key=?", (key,)).fetchone()
        if prior:
            if prior["request_hash"] != request_hash:
                raise ValueError("项目资料解析标记已绑定其他内容")
            store.db.rollback()
            return prior["version_id"], key
        at, vid = now(), ident("version")
        if not parent:
            store.db.execute("INSERT INTO knowledge_document VALUES(?,?,?,?)", (document_id, metadata["title"], at, access.principal))
        version = store.db.execute("SELECT count(*) FROM knowledge_version WHERE document_id=?", (document_id,)).fetchone()[0] + 1
        row = dict(version_id=vid, document_id=document_id, parent_version_id=previous, version=version, filename=filename,
                   media_type=media, original_path=relative, content_hash=stored_hash, bytes=len(raw),
                   parse_status="ready", parser=parser, parse_notice=parse_notice, ingested_at=at, created_by=access.principal, **metadata)
        store.db.execute(f"INSERT INTO knowledge_version ({','.join(row)}) VALUES ({','.join('?' for _ in row)})", list(row.values()))
        for ordinal, clause in enumerate(clauses):
            cid = ident("clause")
            store.db.execute("INSERT INTO knowledge_clause VALUES(?,?,?,?,?,?,?,?)",
                             (cid, vid, ordinal, clause["heading"], clause["text"], encoded(clause["anchor"]), clause["kind"], hashlib.sha256(clause["text"].encode()).hexdigest()))
            for index, chunk in enumerate(chunks(clause)):
                store.db.execute("INSERT INTO knowledge_chunk VALUES(?,?,?,?,?)", (ident("chunk"), cid, index, chunk, hashlib.sha256(chunk.encode()).hexdigest()))
        record = dict(extraction, version_id=vid, original_parse_status=status,
                      role="project_requirement", authority="unverified", official_market_rule=False,
                      technical_index_only=True, business_reviewed=False)
        store.db.execute("INSERT INTO ml_object VALUES(?,?,?,?,?,?)", (ident("project_extraction"), "project_document_extraction", None,
                         extraction["extraction_sha256"], encoded(record), at))
        store.db.execute("INSERT INTO knowledge_request VALUES(?,?,?,?)", (key, request_hash, vid, at))
        store.db.commit()
    except BaseException:
        store.db.rollback()
        raise
    semantic = core.index_version(store, vid, access)
    project(store, vid, access, persist=True, actor=access.principal, reason="按原件结构追加技术解析；未读图片显式标缺")
    with store.db:
        store.db.execute("INSERT INTO knowledge_event VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                         (ident("event"), vid, "index", semantic["status"], access.principal,
                          "原件绑定结构与覆盖记录；不是业务人审或官方规则核验", access.principal, 0, now(), "initial-index:" + vid, digest(semantic)))
    return vid, key


def import_project_documents(manifest_path, path=None, knowledge_db=None, *, reindex=False, asset_root=None):
    """Append technical parsing versions of the supplied materials, never rules.

    ``reindex`` documents operator intent; the original/protocol/extraction hash
    always makes retries idempotent. No HTTP endpoint accepts a local path.
    """
    from .energy_document_extraction import extract_original, MAX_ORIGINAL_BYTES
    manifest_path = Path(manifest_path).resolve()
    items = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(items, list) or not 1 <= len(items) <= 20:
        raise ValueError("项目资料清单须包含1至20份已授权原件")
    if any(not isinstance(i,dict) or not isinstance(i.get('sha256'),str) for i in items):
        raise ValueError('每份项目资料须绑定原件内容校验值')
    originals={i['sha256'] for i in items}
    prepared=[]
    for item in items:
        root=Path(asset_root).resolve() if asset_root is not None else manifest_path.parent
        original=checked_file(root,Path(item['path']).name,item['sha256'])
        if original.stat().st_size>MAX_ORIGINAL_BYTES:raise ValueError('项目资料超过受限技术摄取大小，请核对原件')
        reviews=None
        if item.get('reviewed_images_file'):
            sidecar=checked_file(manifest_path.parent,Path(item['reviewed_images_file']).name,item.get('reviewed_images_sha256'))
            if sidecar.stat().st_size>1024**2:raise ValueError('图文复核记录超过大小限制')
            entries=json.loads(sidecar.read_text(encoding='utf-8'))
            if not isinstance(entries,list) or len(entries)>200 or any(not isinstance(e,dict) or e.get('original_sha256') not in originals for e in entries):
                raise ValueError('图文复核记录未绑定本批实际原件，不能静默丢弃其他原件的记录')
            reviews=[e for e in entries if e['original_sha256']==item['sha256']]
        extraction=extract_original(original.name,original.read_bytes(),reviewed_images=reviews)
        prepared.append((dict(item,path=str(original)),original,extraction))
    initialize(path)
    access = Access(principal="system:provided-project-import", environments=("research",), visibilities=("internal",), scopes=("energy_project",))
    with opened(path) as c:
        sid = source(c)["id"]
    results = []
    with Store(knowledge_db or knowledge_path()) as store:
        store.initialize()
        for item,original,extraction in prepared:
            with opened(path) as c:
                bindings = [dict(r) for r in c.execute("SELECT * FROM energy_project_document WHERE source_id=? ORDER BY rowid DESC", (sid,))]
            previous = next((b["knowledge_version_id"] for b in bindings if json.loads(b["metadata_json"]).get("sha256") == item["sha256"]), None)
            if not previous:
                legacy = store.db.execute("SELECT version_id FROM knowledge_request WHERE request_key=?", ("energy-project:" + item["sha256"],)).fetchone()
                previous = legacy[0] if legacy else None
            vid, key = _append_project_extraction(store, item, original, extraction, access, previous)
            from .knowledge_core import version_state
            for command, expected in (("submit", "draft"), ("approve", "submitted"), ("publish", "approved")):
                if version_state(store, vid) == expected:
                    publish(store, vid, command, access.principal, "原件哈希与解析技术核验；研究资料可检索，不构成企业业务批准或官方规则适用核验", key+":"+command, access, confirmed=True)
            with opened(path, write=True) as c:
                old = c.execute("SELECT id FROM energy_project_document WHERE source_id=? AND knowledge_version_id=?", (sid, vid)).fetchone()
                if not old:
                    oid = ident("project_document")
                    c.execute("INSERT INTO energy_project_document VALUES(?,?,?,?,?)", (oid, sid, vid, item["name"], encoded({**item,
                              "indexed_extraction": True, "extraction_protocol": extraction["protocol"], "extraction_sha256": extraction["extraction_sha256"],
                              "coverage": extraction["coverage"], "technical_index_only": True, "business_reviewed": False,
                              "role": "project_requirement", "authority": "unverified", "official_market_rule": False})))
                    action(c, access.principal, "project_material_reindexed" if previous else "project_material_indexed", oid,
                           {"original_sha256": item["sha256"], "knowledge_version_id": vid, "previous_version_id": previous,
                            "extraction_protocol": extraction["protocol"], "extraction_sha256": extraction["extraction_sha256"], "official_market_rule": False})
            results.append({"title": item["name"], "version_id": vid, "role": "project_requirement", "coverage": extraction["coverage"],
                            "extraction_protocol": extraction["protocol"], "extraction_sha256": extraction["extraction_sha256"], "original_sha256": item["sha256"]})
    return results


def reindex_project_documents(manifest_path, path=None, knowledge_db=None, *, asset_root=None):
    """Server-side technical action, preserving old clauses, evidence and files."""
    return import_project_documents(manifest_path, path, knowledge_db, reindex=True, asset_root=asset_root)


def retrieve(path, sid, question, *, mode, cutoff, access=None, knowledge_db=None):
    from .energy_contracts import instant
    if mode not in ("strict","reconstruction"):
        raise ValueError("请选择历史研究或严格事前核验")
    if mode == "strict":
        cutoff=instant(cutoff)
    with opened(path) as c:
        source(c, sid)
        rows = [dict(r) for r in c.execute("SELECT * FROM energy_project_document WHERE source_id=? ORDER BY rowid DESC", (sid,))]
        official = [dict(r) for r in c.execute("SELECT * FROM energy_document WHERE source_id=? AND market='CAISO'", (sid,))]
    access = access or Access(environments=("research",), scopes=("energy_project",))
    if not rows and not official:
        return {"facts": [], "documents": [], "channels": [], "gaps": ["尚无绑定的项目资料或适用官方原文"]}
    with Store(knowledge_db or knowledge_path(), readonly=True) as store:
        # Select the newest *eligible* parse of each original before ranking, so
        # old versions cannot occupy top-k. Saved evidence still reads its exact
        # original clause/version directly, without following this selection.
        selected, seen_originals, coverage_gaps = [], set(), []
        for row in rows:
            try:
                version = get_version(store, row["knowledge_version_id"], access, True,
                                      region="NP15", market="CAISO", knowledge_at=cutoff if mode == "strict" else None)
            except (ValueError, PermissionError):
                continue
            metadata = json.loads(row["metadata_json"])
            original_key = metadata.get("sha256") or version["document_id"]
            if original_key in seen_originals:
                continue
            seen_originals.add(original_key)
            selected.append(row)
            coverage = metadata.get("coverage")
            if coverage and not coverage.get("complete"):
                missing_images = coverage.get("images", 0) - coverage.get("images_text_complete", 0)
                missing_formulas = coverage.get("formulas", 0) - coverage.get("formulas_complete", 0)
                coverage_gaps.append("《" + row["title"] + "》尚有" + str(missing_images) + "张图片未完整转写、" + str(missing_formulas) + "条公式未完整提取；仅检索已提取部分。")
        rows = selected
        bindings = {x["knowledge_version_id"] for x in rows + official}
        result = search(store, question, access, region="NP15", market="CAISO", environment="research", knowledge_at=cutoff if mode == "strict" else None, limit=8, version_ids=bindings)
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
            if isinstance(anchor, dict) and anchor.get("slide"):
                position = "幻灯片" + str(anchor["slide"]) + ("备注" if anchor.get("story") == "notes" else "")
            facts.append({"id": "document-"+hit["clause_id"], "kind": "project_document" if project else "policy_reference", "name": hit["citation"].get("title", hit.get("heading", "项目原文")), "text": excerpt, "value": None, "unit": "", "start": None,
                          "document_id": project["id"] if project else None, "clause_id": hit["clause_id"], "anchor": hit.get("anchor", hit.get("anchor_json")), "official_market_rule": not bool(project),
                          "source_location":position+" · 摘录", "excerpt_ordinal":chunk["ordinal"],
                          "use": "当前项目要求与架构参考，非历史业务日已知政策" if project else "仅条款引用，执行适用性另行核验"})
    return {"facts": facts, "documents": [{"id": x["id"], "title": x["title"], "role": "项目要求与架构资料"} for x in rows],
            "channels": result.get("retrieval_trace", {}).get("channels", []), "gaps": result.get("retrieval_trace", {}).get("gaps", []) + coverage_gaps, "official_rules": len(official)}


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("manifest")
    parser.add_argument("--db")
    parser.add_argument("--knowledge-db")
    parser.add_argument("--reindex", action="store_true", help="追加新的技术解析版本；不覆盖旧条款或业务依据")
    parser.add_argument("--asset-root", help="已授权原件目录；技术清单与复核摘录可单独保存在运行目录")
    args = parser.parse_args()
    print(encoded(import_project_documents(args.manifest, args.db, args.knowledge_db, reindex=args.reindex, asset_root=args.asset_root)))
