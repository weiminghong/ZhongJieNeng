"""Versioned structural projections over immutable document clauses."""

import json
import re

from .storage import digest, encoded
from .serving import now

PROTOCOL = "clause_structure_v2"
CHUNK_PROTOCOL = "clause_sentence_table_header_v2"
ARTICLE = re.compile(r"^第([一二三四五六七八九十百千零〇0-9]+)条")
SECTION = re.compile(r"^(第[一二三四五六七八九十百千零〇0-9]+[编章节]|#{1,6}\s+|附件[一二三四五六七八九十0-9：:]*)")
NOTE = re.compile(r"^(注[：:]|备注[：:]|单位[：:]|说明[：:]|其中[：:]|但[是，,]|除)")
PAGE_MARKER = re.compile(r"^[—–－\-\s]*\d+[—–－\-\s]*$")


def build(clauses):
    """Keep original anchors; relationships express text structure, not legal applicability."""
    nodes, sections, active_article, active_table = [], [], None, None
    for ordinal, clause in enumerate(clauses):
        text = clause["text"].strip()
        anchor = clause.get("anchor") or json.loads(clause.get("anchor_json", "{}"))
        oid = clause.get("id", clause.get("clause_id", str(ordinal)))
        heading = text.splitlines()[0][:120] if text else ""
        article, section = ARTICLE.match(text), SECTION.match(text)
        styled_heading = re.fullmatch(r"(?:Heading|标题)\s*([1-6])", str(anchor.get("style", "")), re.I)
        node = dict(clause_id=oid, ordinal=ordinal, heading=heading, anchor=anchor,
                    role="paragraph", parent_clause_id=None, group_clause_id=None,
                    section_path=[x["heading"] for x in sections])
        if PAGE_MARKER.fullmatch(text):
            node["role"] = "page_marker"
        elif (section or styled_heading) and not article:
            marker = section.group() if section else ""
            level = int(styled_heading.group(1)) if styled_heading else len(marker.strip()) if marker.startswith("#") else {"编": 1, "章": 2, "节": 3}.get(marker[-1], 1)
            while sections and sections[-1]["level"] >= level:
                sections.pop()
            node.update(role="heading", parent_clause_id=sections[-1]["id"] if sections else None)
            sections.append(dict(id=oid, level=level, heading=heading))
            active_article = active_table = None
        elif article:
            active_article, active_table = oid, None
            node.update(role="article", article_number=article.group(1), group_clause_id=oid,
                        parent_clause_id=sections[-1]["id"] if sections else None)
        elif clause.get("kind") == "table":
            active_table = oid
            node.update(role="table", group_clause_id=active_article or oid,
                        parent_clause_id=active_article or (sections[-1]["id"] if sections else None))
            if nodes and nodes[-1]["role"] == "unit_note":
                nodes[-1].update(parent_clause_id=oid, group_clause_id=active_article or oid)
        else:
            role = "table_note" if active_table and NOTE.match(text) else "unit_note" if re.match(r"^单位[：:]", text) else "exception" if NOTE.match(text) else "continuation" if active_article else "paragraph"
            node.update(role=role, group_clause_id=active_article or (active_table if role == "table_note" else oid),
                        parent_clause_id=active_table if role == "table_note" else active_article or (sections[-1]["id"] if sections else None))
            if role != "table_note":
                active_table = None
        nodes.append(node)
    return dict(protocol=PROTOCOL, nodes=nodes,
                notice="章节、连续条款和表注仅按原文结构关联；例外的法律适用仍须核验。")


def annotate(clauses):
    projection = build(clauses)
    for clause, node in zip(clauses, projection["nodes"]):
        clause["anchor"] = dict(clause["anchor"], structure_protocol=PROTOCOL,
                                section_path=node["section_path"], structural_role=node["role"],
                                parent_ordinal=int(node["parent_clause_id"]) if node["parent_clause_id"] is not None else None,
                                group_ordinal=int(node["group_clause_id"]) if node["group_clause_id"] is not None else None)
    return clauses


def chunks(clause, max_chars=700):
    """Prefer whole sentences; table windows repeat original headers, never invent cell values."""
    text = clause["text"]
    anchor = clause.get("anchor", {})
    if clause.get("kind") == "table" and anchor.get("rows"):
        rows = anchor["rows"]
        header = "\t".join(rows[0])
        if len(header) <= max_chars // 2:
            current = header
            for row in rows[1:]:
                line = "\t".join(row)
                if len(current) + len(line) + 1 > max_chars and current != header:
                    yield current
                    current = header
                for start in range(0, max(1, len(line)), max_chars - len(header) - 1):
                    part = line[start:start + max_chars - len(header) - 1]
                    if len(current) + len(part) + 1 > max_chars:
                        yield current
                        current = header
                    current += "\n" + part
            if current:
                yield current
            return
    current = ""
    for sentence in re.split(r"(?<=[。！？；\n])", text):
        if not sentence:
            continue
        if current and len(current) + len(sentence) > max_chars:
            yield current
            current = ""
        while len(sentence) > max_chars:
            yield sentence[:max_chars]
            sentence = sentence[max_chars:]
        current += sentence
    if current:
        yield current


def project(store, version_id, access, *, persist=False, actor="", reason=""):
    from . import knowledge_core as core
    version = core.get_version(store, version_id, access)
    if persist:
        core.require_role(access, "editor")
        if not actor.strip() or not reason.strip():
            raise ValueError("请填写结构核对责任人与说明")
    rows = [dict(r) for r in store.db.execute(
        "SELECT * FROM knowledge_clause WHERE version_id=? ORDER BY ordinal", (version_id,))]
    payload = dict(version_id=version_id, document_id=version["document_id"], **build(rows))
    fingerprint = digest(dict(version_id=version_id, protocol=PROTOCOL,
                              clauses=[(r["clause_id"], r["text_hash"]) for r in rows]))
    oid = "knowledge_structure_" + fingerprint
    if persist:
        with store.db:
            store.db.execute("INSERT OR IGNORE INTO ml_object VALUES(?,?,?,?,?,?)",
                             (oid, "knowledge_structure", None, fingerprint,
                              encoded(dict(payload, actor=actor, reason=reason)), now()))
    return dict(payload, projection_id=oid, persisted=bool(store.db.execute(
        "SELECT 1 FROM ml_object WHERE object_id=?", (oid,)).fetchone()))


def context(store, selected, access, scope, limit=12):
    """Every related clause passes the same permission and time checks as the primary hit."""
    from . import knowledge_core as core
    selected_ids = {v["clause_id"] for v in selected}
    additions, seen, truncated = [], set(selected_ids), False
    by_version = {}
    for hit in selected:
        vid = hit["version_id"]
        if vid not in by_version:
            rows = [dict(r) for r in store.db.execute(
                "SELECT * FROM knowledge_clause WHERE version_id=? ORDER BY ordinal", (vid,))]
            by_version[vid] = (rows, build(rows)["nodes"])
        rows, nodes = by_version[vid]
        current = next(n for n in nodes if n["clause_id"] == hit["clause_id"])
        node_map = {n["clause_id"]: n for n in nodes}
        parents, parent = set(), current["parent_clause_id"]
        while parent and parent not in parents:
            parents.add(parent)
            parent = node_map[parent]["parent_clause_id"]
        for node in nodes:
            cid = node["clause_id"]
            same_group = current["group_clause_id"] and node["group_clause_id"] == current["group_clause_id"]
            if cid in seen or node["role"] == "page_marker" or not (cid in parents or same_group):
                continue
            # Recheck before exposing identifiers, anchors or text, including parent sections.
            try:
                clause = core.get_clause(store, cid, access, True, **scope)
            except (ValueError, PermissionError):
                continue
            seen.add(cid)
            if len(additions) >= limit:
                truncated = True
                continue
            additions.append(dict(clause, context_for=hit["clause_id"],
                                  context_relation="parent_heading" if cid in parents else node["role"],
                                  structure_protocol=PROTOCOL))
    return additions, truncated
