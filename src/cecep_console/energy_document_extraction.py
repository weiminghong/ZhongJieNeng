"""Bounded OOXML final-view extraction, with immutable source and coverage locators.

No OCR, network requests or Office execution occurs here. A picture caption is
never treated as the picture's contents. Raw formula XML belongs to the private
extraction record, not to a reader-facing clause anchor.
"""
from __future__ import annotations

import hashlib
import copy
import io
import json
from pathlib import Path
import posixpath
import re
import zipfile
import xml.etree.ElementTree as ET


PROTOCOL = "ooxml_final_structured_v1"
MAX_ORIGINAL_BYTES = 32 * 1024**2
MAX_UNPACKED_BYTES = 128 * 1024**2
NS = {
    "w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
    "m": "http://schemas.openxmlformats.org/officeDocument/2006/math",
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "pr": "http://schemas.openxmlformats.org/package/2006/relationships",
    "mc": "http://schemas.openxmlformats.org/markup-compatibility/2006",
    "wp": "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing",
    "v": "urn:schemas-microsoft-com:vml",
}
Q = lambda prefix, name: "{" + NS[prefix] + "}" + name
PREFIX = {value: key for key, value in NS.items()}
DELETED = {Q("w", "del"), Q("w", "moveFrom")}


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":")).encode()).hexdigest()


def _xml(raw):
    if re.search(br"<!\s*(?:DOCTYPE|ENTITY)\b", raw, re.I):
        raise ValueError("资料含不支持的XML实体声明")
    return ET.fromstring(raw)


def _name(element):
    tag = element.tag
    if tag.startswith("{"):
        namespace, name = tag[1:].split("}", 1)
        return PREFIX.get(namespace, "xml") + ":" + name
    return tag


def _children(element, path):
    counts = {}
    for child in element:
        name = _name(child)
        counts[name] = counts.get(name, 0) + 1
        yield child, path + "/" + name + "[" + str(counts[name]) + "]"


def _on(value):
    return value is not None and value not in ("0", "false", "off")


class _Math:
    """OMML to explicit linear math, rejecting unhandled semantic structures."""
    def __init__(self):
        self.unsupported = set()
        self.deleted = 0

    def child(self, node, key):
        element = node.find("m:" + key, NS)
        return self.render(element) if element is not None else ""

    def prop(self, node, group, key, default=""):
        prop = node.find("m:" + group + "/m:" + key, NS)
        return prop.get(Q("m", "val"), default) if prop is not None else default

    def visible_text(self, node):
        if node.tag in DELETED or node.tag.split("}")[-1].endswith("Pr"):
            return ""
        if node.tag == Q("m", "t"):
            return node.text or ""
        return "".join(self.visible_text(c) for c in node)

    def render(self, node):
        if node is None or node.tag in DELETED:
            return ""
        name = node.tag.split("}")[-1]
        if node.tag.startswith("{" + NS["m"] + "}"):
            control = node.find("m:" + name + "Pr/m:ctrlPr/w:del", NS)
            if control is None:
                control = node.find("m:ctrlPr/w:del", NS)
            if control is not None:
                if not self.visible_text(node).strip():
                    self.deleted += 1
                    return ""
                # A deleted control property alone is insufficient to infer that
                # all remaining visible content was deleted. Keep the XML and
                # explicitly refuse an ambiguous final-view equation.
                self.unsupported.add("math_control_revision_with_visible_text")
        if node.tag.startswith("{" + NS["w"] + "}"):
            return "" if name.endswith("Pr") or name in ("delText", "instrText") else "".join(self.render(c) for c in node)
        if name.endswith("Pr") or name in ("ctrlPr", "argPr"):
            return ""
        if node.tag == Q("m", "t"):
            return node.text or ""
        if name in ("oMath", "oMathPara", "r", "e", "num", "den", "sub", "sup", "deg", "lim", "fName"):
            return "".join(self.render(c) for c in node)
        if name == "f":
            kind = self.prop(node, "fPr", "type", "bar")
            numerator, denominator = self.child(node, "num"), self.child(node, "den")
            if not numerator or not denominator:
                self.unsupported.add("fraction_missing_argument")
            if kind == "bar":
                return r"\frac{" + numerator + "}{" + denominator + "}"
            if kind == "lin":
                return "(" + numerator + ")/(" + denominator + ")"
            if kind == "noBar":
                return r"\genfrac{}{}{0pt}{}{\," + numerator + "}{" + denominator + "}"
            self.unsupported.add("fraction_type:" + kind)
            return ""
        if name in ("sSub", "sSup", "sSubSup", "sPre"):
            base = "{" + self.child(node, "e") + "}"
            sub, sup = self.child(node, "sub"), self.child(node, "sup")
            scripts = ("_{" + sub + "}" if sub else "") + ("^{" + sup + "}" if sup else "")
            return scripts + base if name == "sPre" else base + scripts
        if name == "acc":
            accent = self.prop(node, "accPr", "chr", "\u0302")
            command = {"\u0302": "hat", "^": "hat", "\u0303": "tilde", "~": "tilde",
                       "\u0304": "bar", "\u0305": "bar", "\u20d7": "vec", "\u0307": "dot", "\u0308": "ddot"}.get(accent)
            base = self.child(node, "e")
            return "\\" + command + "{" + base + "}" if command else r"\overset{" + accent + "}{" + base + "}"
        if name == "d":
            left = self.prop(node, "dPr", "begChr", "(")
            right = self.prop(node, "dPr", "endChr", ")")
            separator = self.prop(node, "dPr", "sepChr", "|")
            body = separator.join(self.render(c) for c in node if c.tag == Q("m", "e"))
            escape = lambda s: "\\" + s if s in ("{", "}") else s or "."
            return r"\left" + escape(left) + body + r"\right" + escape(right)
        if name == "nary":
            symbol = self.prop(node, "naryPr", "chr", "∫")
            result = {"∑": r"\sum", "∏": r"\prod", "∫": r"\int", "∮": r"\oint"}.get(symbol, symbol)
            for key in ("sub", "sup"):
                script = self.child(node, key)
                if script and not _on(self.prop(node, "naryPr", key + "Hide", "0")):
                    result += ("_" if key == "sub" else "^") + "{" + script + "}"
            return result + "{" + self.child(node, "e") + "}"
        if name == "rad":
            degree = self.child(node, "deg")
            degree = "" if _on(self.prop(node, "radPr", "degHide", "0")) else degree
            return r"\sqrt" + ("[" + degree + "]" if degree else "") + "{" + self.child(node, "e") + "}"
        if name in ("limLow", "limUpp"):
            return "{" + self.child(node, "e") + "}" + ("_" if name == "limLow" else "^") + "{" + self.child(node, "lim") + "}"
        if name == "func":
            return self.child(node, "fName") + "(" + self.child(node, "e") + ")"
        if name in ("box", "borderBox"):
            return "{" + self.child(node, "e") + "}"
        if name == "bar":
            command = "underline" if self.prop(node, "barPr", "pos", "top") == "bot" else "overline"
            return "\\" + command + "{" + self.child(node, "e") + "}"
        if name == "groupChr":
            command = "underbrace" if self.prop(node, "groupChrPr", "pos", "bot") == "bot" else "overbrace"
            glyph = self.prop(node, "groupChrPr", "chr", "⏟")
            if glyph not in ("⏟", "⏞"):
                self.unsupported.add("group_character:" + glyph)
            return "\\" + command + "{" + self.child(node, "e") + "}"
        if name == "m":
            rows = [" & ".join(self.render(c) for c in row if c.tag == Q("m", "e")) for row in node if row.tag == Q("m", "mr")]
            return r"\begin{matrix}" + r" \\ ".join(rows) + r"\end{matrix}"
        if name == "eqArr":
            return r"\begin{aligned}" + r" \\ ".join(self.render(c) for c in node if c.tag == Q("m", "e")) + r"\end{aligned}"
        self.unsupported.add(_name(node))
        return ""


class _Extractor:
    def __init__(self, filename, raw, reviewed_images):
        if not raw or len(raw) > MAX_ORIGINAL_BYTES:
            raise ValueError("项目原件须大于零且不超过32MiB")
        self.filename = Path(filename).name
        self.sha = hashlib.sha256(raw).hexdigest()
        self.archive = zipfile.ZipFile(io.BytesIO(raw))
        entries = self.archive.infolist()
        if len(entries) > 5000 or len({e.filename for e in entries}) != len(entries) or sum(e.file_size for e in entries) > MAX_UNPACKED_BYTES:
            raise ValueError("Office原件展开大小或部件数量超限")
        if any(e.flag_bits & 1 or "vbaproject" in e.filename.lower() for e in entries):
            raise ValueError("Office原件包含加密或可执行部件")
        if any(e.filename.startswith("/") or "\\" in e.filename or ".." in e.filename.split("/") for e in entries):
            raise ValueError("Office部件路径不符合原件包结构")
        self.parts = set(self.archive.namelist())
        self.clauses, self.formulas, self.images, self.objects, self.paragraph_records = [], [], [], [], []
        self.deleted_formula_records = []
        self.paragraphs = self.tables = self.slides = self.deleted = self.deleted_formulas = 0
        self.relations = {}
        self.reviewed = reviewed_images or []
        self.used_reviews = set()
        for review in self.reviewed:
            if (not isinstance(review, dict) or review.get("original_sha256") != self.sha or not review.get("image_sha256") or not review.get("part")
                    or not review.get("image_part") or not review.get("locator") or not review.get("reviewer", "").strip()
                    or not review.get("reviewed_at") or review.get("method") != "human_technical_transcription"
                    or review.get("scope") not in ("full_visible_text", "partial_visible_text") or not review.get("text", "").strip()):
                raise ValueError("图文复核摘录须绑定原件、原图、定位、复核人与明确范围")

    def read(self, part):
        return _xml(self.archive.read(part))

    def rels(self, part):
        if part not in self.relations:
            relpart = posixpath.join(posixpath.dirname(part), "_rels", posixpath.basename(part) + ".rels")
            values = {}
            if relpart in self.parts:
                for r in self.read(relpart):
                    target = r.get("Target", "")
                    external = r.get("TargetMode") == "External"
                    resolved = posixpath.normpath(target.lstrip("/") if target.startswith("/") else posixpath.join(posixpath.dirname(part), target))
                    values[r.get("Id")] = dict(part=resolved, external=external, kind=r.get("Type", "").rsplit("/", 1)[-1])
            self.relations[part] = values
        return self.relations[part]

    def anchor(self, part, locator, **extra):
        return dict(part=part, locator=locator, original_sha256=self.sha,
                    extraction_protocol=PROTOCOL, final_view=True, **extra)

    def image(self, node, part, locator, anchor):
        refs = []
        for element in node.iter():
            if element.tag == Q("a", "blip"):
                refs.append(element.get(Q("r", "embed")) or element.get(Q("r", "link")))
            elif element.tag == Q("v", "imagedata"):
                refs.append(element.get(Q("r", "id")))
        descriptions = [e.get("descr") or e.get("title") or e.get("name", "") for e in node.iter()
                        if e.tag in (Q("wp", "docPr"), Q("p", "cNvPr"))]
        markers = []
        for rid in dict.fromkeys(refs):
            relation = self.rels(part).get(rid, {})
            imagepart = relation.get("part", "")
            valid = not relation.get("external") and imagepart in self.parts
            sha = hashlib.sha256(self.archive.read(imagepart)).hexdigest() if valid else None
            record = dict(self.anchor(part, locator), **{k: v for k, v in anchor.items() if k not in ("part", "locator", "original_sha256", "extraction_protocol", "final_view")},
                          relationship_id=rid, image_part=imagepart if valid else None,
                          image_sha256=sha, description="；".join(filter(None, descriptions)),
                          text_status="not_ocr" if valid else "external_or_missing", reviewed_scope=None)
            review = next((r for r in self.reviewed if r["part"] == part and r["locator"] == locator and r["image_part"] == imagepart and r["image_sha256"] == sha), None)
            if review:
                self.used_reviews.add(id(review))
                record.update(text_status="technically_reviewed" if review["scope"] == "full_visible_text" else "partially_reviewed",
                              reviewed_scope=review["scope"], reviewed_text=review["text"],
                              reviewer=review["reviewer"], reviewed_at=review["reviewed_at"], review_sha256=fingerprint(review))
                markers.append("【图片人工技术复核" + ("摘录" if review["scope"] == "partial_visible_text" else "文字") + "：" + review["text"] + "】")
            else:
                markers.append("【图片：图内文字尚未提取，需核对原图】")
            self.images.append(record)
        if not refs:
            self.objects.append(dict(self.anchor(part, locator), kind="drawing_without_picture", status="not_interpreted"))
        return "".join(markers)

    def inline(self, node, part, path, anchor):
        if node.tag in DELETED:
            self.deleted += 1
            return ""
        if node.tag == Q("mc", "AlternateContent"):
            choice = node.find("mc:Choice", NS)
            if choice is None:
                choice = node.find("mc:Fallback", NS)
            return self.inline(choice, part, path + "/selected-branch", anchor) if choice is not None else ""
        if node.tag == Q("m", "oMath"):
            math = _Math()
            value = math.render(node)
            self.deleted += math.deleted
            if not value.strip() and math.deleted and not math.unsupported:
                self.deleted_formulas += 1
                xml = ET.tostring(node, encoding="unicode")
                self.deleted_formula_records.append(dict(self.anchor(part, path),
                    status="excluded_empty_final_view", xml=xml, xml_sha256=hashlib.sha256(xml.encode()).hexdigest(),
                    xml_serialization="ElementTree-normalized", source_part_sha256=hashlib.sha256(self.archive.read(part)).hexdigest()))
                return ""
            complete = not math.unsupported and bool(value.strip())
            xml = ET.tostring(node, encoding="unicode")
            record = dict(self.anchor(part, path), id="formula_" + str(len(self.formulas) + 1),
                          text=value if complete else None, complete=complete,
                          unsupported=sorted(math.unsupported), xml=xml, xml_sha256=hashlib.sha256(xml.encode()).hexdigest(),
                          xml_serialization="ElementTree-normalized", source_part_sha256=hashlib.sha256(self.archive.read(part)).hexdigest())
            self.formulas.append(record)
            anchor.setdefault("formulas", []).append({k: v for k, v in record.items() if k not in ("xml", "text")})
            return "【公式：" + value + "】" if complete else "【公式未完整提取，请核对原件】"
        if node.tag in (Q("w", "drawing"), Q("w", "pict"), Q("p", "pic")):
            result = self.image(node, part, path, anchor)
            textboxes = [e for e in node.iter() if e.tag in (Q("w", "txbxContent"), Q("a", "txBody"))]
            return result + "".join(self.inline(e, part, path + "/textbox", anchor) for e in textboxes)
        if node.tag in (Q("w", "object"), Q("a", "graphicData")):
            self.objects.append(dict(self.anchor(part, path), kind="embedded_object", status="not_interpreted"))
            return "【内嵌对象内容尚未提取】"
        if node.tag in (Q("w", "t"), Q("a", "t")):
            return node.text or ""
        if node.tag in (Q("w", "delText"), Q("w", "instrText")):
            return ""
        if node.tag in (Q("w", "tab"), Q("a", "tab")):
            return "\t"
        if node.tag in (Q("w", "br"), Q("w", "cr"), Q("a", "br")):
            return "\n"
        if node.tag == Q("w", "noBreakHyphen"):
            return "‑"
        if node.tag == Q("w", "r") and node.find("w:rPr/w:vanish", NS) is not None:
            hidden = node.find("w:rPr/w:vanish", NS)
            if _on(hidden.get(Q("w", "val"), "1")):
                return ""
        if node.tag.split("}")[-1].endswith("Pr"):
            return ""
        return "".join(self.inline(c, part, p, anchor) for c, p in _children(node, path))

    def add(self, text, anchor, kind="paragraph", heading=None):
        if text.strip():
            self.clauses.append(dict(text=text.strip(), heading=heading or text.strip().splitlines()[0][:120], anchor=anchor, kind=kind))

    def paragraph(self, node, part, path, **extra):
        self.paragraphs += 1
        style = node.find("w:pPr/w:pStyle", NS)
        anchor = self.anchor(part, path, paragraph=self.paragraphs, **extra)
        if style is not None:
            anchor["style"] = style.get(Q("w", "val"), "")
        text = self.inline(node, part, path, anchor)
        self.paragraph_records.append(dict(text=text, anchor=anchor))
        return text, anchor

    def table(self, node, part, path, *, ppt=False, **extra):
        self.tables += 1
        table_id = self.tables
        anchor = self.anchor(part, path, table=table_id, **extra)
        rows, cells = [], []
        prefix = "a" if ppt else "w"
        for row, rowpath in self.flow(node, path, {Q(prefix, "tr")}):
            if not ppt and row.find("w:trPr/w:del", NS) is not None:
                self.deleted += 1
                continue
            values, col = [], 1
            for cell, cellpath in self.flow(row, rowpath, {Q(prefix, "tc")}):
                texts, cellanchors = [], []
                for block, blockpath in self.flow(cell, cellpath, {Q("w", "p"), Q("w", "tbl"), Q("a", "txBody")}):
                    if block.tag == Q("w", "p"):
                        value, ca = self.paragraph(block, part, blockpath, table=table_id, row=len(rows) + 1, column=col, **extra)
                        texts.append(value); cellanchors.append(ca)
                    elif block.tag == Q("w", "tbl"):
                        value, ca = self.table(block, part, blockpath, **extra)
                        texts.append(value); cellanchors.append(ca)
                    elif ppt and block.tag == Q("a", "txBody"):
                        ca = self.anchor(part, blockpath, table=table_id, row=len(rows) + 1, column=col, **extra)
                        texts.append("\n".join(self.inline(p, part, blockpath + "/a:p[" + str(i) + "]", ca) for i, p in enumerate(block, 1) if p.tag == Q("a", "p")))
                        cellanchors.append(ca)
                span_element = cell.find("w:tcPr/w:gridSpan", NS)
                span = int(span_element.get(Q("w", "val"), "1")) if span_element is not None else int(cell.get("gridSpan", "1"))
                merge = cell.find("w:tcPr/w:vMerge", NS)
                cells.append(dict(row=len(rows) + 1, column=col, grid_span=span,
                                  vertical_merge=merge.get(Q("w", "val"), "continue") if merge is not None else None,
                                  locator=cellpath, paragraphs=cellanchors))
                values.append("\n".join(texts))
                col += span
            rows.append(values)
        anchor.update(rows=rows, header=rows[0] if rows else [], cells=cells)
        return "\n".join("\t".join(row) for row in rows), anchor

    def flow(self, node, path, wanted):
        """Unwrap content controls/revision containers without crossing a cell."""
        for child, childpath in _children(node, path):
            if child.tag in DELETED:
                self.deleted += 1
            elif child.tag in wanted:
                yield child, childpath
            elif child.tag in {Q("w", n) for n in ("sdt", "sdtContent", "customXml", "ins", "moveTo")}:
                yield from self.flow(child, childpath, wanted)

    def docx(self):
        part = "word/document.xml"
        body = self.read(part).find("w:body", NS)
        if body is None:
            raise ValueError("Word原件缺少正文")
        self.blocks(body, part, "w:document/w:body")
        # Header/footer and note stories are separate, explicitly located parts.
        for auxiliary in sorted(self.parts):
            if re.fullmatch(r"word/(?:header\d+|footer\d+|footnotes|endnotes)\.xml", auxiliary):
                self.blocks(self.read(auxiliary), auxiliary, _name(self.read(auxiliary)))

    def blocks(self, node, part, path):
        for child, childpath in _children(node, path):
            if child.tag in DELETED:
                self.deleted += 1
            elif child.tag == Q("w", "p"):
                self.add(*self.paragraph(child, part, childpath))
            elif child.tag == Q("w", "tbl"):
                text, anchor = self.table(child, part, childpath)
                self.add(text, anchor, "table", "表格" + str(anchor["table"]))
            elif child.tag == Q("mc", "AlternateContent"):
                chosen = child.find("mc:Choice", NS)
                if chosen is None:
                    chosen = child.find("mc:Fallback", NS)
                if chosen is not None:
                    self.blocks(chosen, part, childpath + "/selected-branch")
            elif not child.tag.split("}")[-1].endswith("Pr"):
                self.blocks(child, part, childpath)

    def pptx(self):
        part = "ppt/presentation.xml"
        presentation = self.read(part)
        slides = presentation.find("p:sldIdLst", NS)
        if slides is None:
            raise ValueError("演示文稿缺少幻灯片顺序")
        for slide_id in slides:
            relation = self.rels(part).get(slide_id.get(Q("r", "id")), {})
            slidepart = relation.get("part")
            if relation.get("external") or slidepart not in self.parts:
                raise ValueError("幻灯片原件关联缺失")
            self.slides += 1
            tree = self.read(slidepart).find("p:cSld/p:spTree", NS)
            if tree is not None:
                self.shapes(tree, slidepart, "p:sld/p:cSld/p:spTree")
            for rel in self.rels(slidepart).values():
                if rel["kind"] == "notesSlide" and not rel["external"] and rel["part"] in self.parts:
                    notes = self.read(rel["part"]).find("p:cSld/p:spTree", NS)
                    if notes is not None:
                        self.shapes(notes, rel["part"], "p:notes/p:cSld/p:spTree", notes=True)

    def shapes(self, tree, part, path, notes=False):
        for node, locator in _children(tree, path):
            if node.tag == Q("p", "grpSp"):
                self.shapes(node, part, locator, notes=notes)
                continue
            props = next((p for p in node.iter() if p.tag == Q("p", "cNvPr")), None)
            extra = dict(slide=self.slides, shape_id=props.get("id") if props is not None else None,
                         shape_name=props.get("name", "") if props is not None else "", story="notes" if notes else "slide")
            if node.tag == Q("p", "pic"):
                anchor = self.anchor(part, locator, **extra)
                self.add(self.inline(node, part, locator, anchor), anchor, "image", "幻灯片" + str(self.slides) + "图片")
            elif node.tag == Q("p", "sp"):
                tx = node.find("p:txBody", NS)
                if tx is not None:
                    for p, pp in _children(tx, locator + "/p:txBody"):
                        if p.tag == Q("a", "p"):
                            self.paragraphs += 1
                            anchor = self.anchor(part, pp, paragraph=self.paragraphs, **extra)
                            self.add(self.inline(p, part, pp, anchor), anchor)
            elif node.tag == Q("p", "graphicFrame"):
                table = node.find("a:graphic/a:graphicData/a:tbl", NS)
                if table is not None:
                    text, anchor = self.table(table, part, locator + "/a:graphic/a:graphicData/a:tbl", ppt=True, **extra)
                    self.add(text, anchor, "table", "幻灯片" + str(self.slides) + "表格")
                else:
                    self.objects.append(dict(self.anchor(part, locator, **extra), kind="graphic_frame", status="not_interpreted"))

    def result(self):
        # Captions remain separate text. Link only adjacent original clauses, without
        # claiming that the caption transcribes any pixels.
        for image in self.images:
            index = next((i for i, c in enumerate(self.clauses) if c["anchor"].get("part") == image["part"] and image["locator"].startswith(c["anchor"].get("locator", "!"))), None)
            image["caption_candidates"] = []
            if index is not None:
                for candidate in self.clauses[max(0, index - 1):index + 2]:
                    if candidate["kind"] == "paragraph" and candidate["anchor"]["part"] == image["part"] and re.match(r"^图\s*[0-9一二三四五六七八九十]+", candidate["text"]):
                        image["caption_candidates"].append(dict(text=candidate["text"], locator=candidate["anchor"]["locator"]))
                pi = next((n for n, p in enumerate(self.paragraph_records) if image["locator"].startswith(p["anchor"]["locator"])), None)
                if pi is not None:
                    for candidate in self.paragraph_records[max(0, pi - 1):pi + 2]:
                        if candidate["anchor"]["part"] == image["part"] and re.match(r"^图\s*[0-9一二三四五六七八九十]+", candidate["text"]):
                            caption = dict(text=candidate["text"], locator=candidate["anchor"]["locator"])
                            if caption not in image["caption_candidates"]:
                                image["caption_candidates"].append(caption)
                self.clauses[index]["anchor"].setdefault("images", []).append({k: v for k, v in image.items() if k != "reviewed_text"})
        if len(self.used_reviews) != len(self.reviewed):
            raise ValueError("图文复核摘录未匹配真实原图或定位，不能摄取")
        if sum(len(c["text"]) for c in self.clauses) > 1_000_000 or len(self.clauses) > 5000:
            raise ValueError("提取文本超过一百万字符或五千条款限制")
        coverage = dict(paragraphs=self.paragraphs, tables=self.tables, slides=self.slides,
                        formulas=len(self.formulas), formulas_complete=sum(f["complete"] for f in self.formulas),
                        formulas_deleted_final_view=self.deleted_formulas,
                        raw_math_objects=len(self.formulas) + self.deleted_formulas,
                        images=len(self.images), images_text_complete=sum(i["text_status"] == "technically_reviewed" for i in self.images),
                        images_text_partial=sum(i["text_status"] == "partially_reviewed" for i in self.images),
                        images_not_ocr=sum(i["text_status"] == "not_ocr" for i in self.images),
                        image_links_unresolved=sum(i["text_status"] == "external_or_missing" for i in self.images),
                        objects_uninterpreted=len(self.objects), deleted_containers_excluded=self.deleted,
                        final_view=True, image_text_method="no_ocr; only_sha_bound_reviewed_transcriptions")
        coverage["complete"] = (coverage["formulas"] == coverage["formulas_complete"] and
                                coverage["images"] == coverage["images_text_complete"] and not self.objects)
        result = dict(protocol=PROTOCOL, original_sha256=self.sha, filename=self.filename,
                      clauses=self.clauses, formulas=self.formulas, images=self.images,
                      excluded_empty_formulas=self.deleted_formula_records,
                      objects=self.objects, coverage=coverage,
                      notice="正文与表格按原件顺序提取；修订采用最终视图。图片说明不等于图内文字，未完整公式和未识别图片须核对原件。解析时间不是原文发布时间。")
        result["extraction_sha256"] = fingerprint(result)
        return result


def extract_original(filename, raw, *, reviewed_images=None):
    """Extract only supplied OOXML bytes; reviewed text must match exact pixels."""
    suffix = Path(filename).suffix.lower()
    if suffix in ('.txt','.md'):
        if reviewed_images:raise ValueError('纯文本原件不能绑定Office图片转写')
        if len(raw)>MAX_ORIGINAL_BYTES:raise ValueError('项目原件超过大小限制')
        from .knowledge_core import parse_original
        clauses,status,parser,media,notice=parse_original(filename,raw)
        coverage={'complete':status=='ready','formulas':0,'formulas_complete':0,'images':0,
            'images_text_complete':0,'images_text_partial':0,'images_not_ocr':0,'tables':0,'slides':0,
            'uninterpreted_drawing_count':0}
        original_sha=hashlib.sha256(raw).hexdigest()
        for i,c in enumerate(clauses):
            c['anchor'].update(original_sha256=original_sha,part='original-text',locator='paragraph/'+str(i+1))
        result={'filename':filename,'original_sha256':original_sha,'protocol':PROTOCOL+'+text',
                'clauses':clauses,'coverage':coverage,'notice':notice or '原始文本逐段提取；不声称包含未提供的图像。',
                'images':[],'formulas':[],'media_type':media}
        result['extraction_sha256']=hashlib.sha256(json.dumps(result,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()
        return result
    if suffix not in (".docx", ".pptx"):
        raise ValueError("结构提取仅支持Word docx与PowerPoint pptx原件")
    try:
        extractor = _Extractor(filename, raw, reviewed_images)
        try:
            extractor.docx() if suffix == ".docx" else extractor.pptx()
            return extractor.result()
        finally:
            extractor.archive.close()
    except (zipfile.BadZipFile, KeyError, ET.ParseError, RecursionError, OverflowError) as exc:
        raise ValueError("Office原件结构无法完整解析，请核对原件") from exc


def as_knowledge(extraction):
    """Keep safely extracted clauses usable and make remaining coverage explicit."""
    from .knowledge_structure import annotate, PROTOCOL as STRUCTURE
    coverage = extraction["coverage"]
    notice = extraction["notice"] + " 公式完整提取" + str(coverage["formulas_complete"]) + "/" + str(coverage["formulas"]) + "；图片文字完整提取" + str(coverage["images_text_complete"]) + "/" + str(coverage["images"]) + "。"
    # Partial coverage is marked, not a claim that every pixel has been read. Only
    # technical project indexing may publish these safely bounded clauses.
    status = "ready" if coverage["complete"] and extraction["clauses"] else "needs_ocr"
    media = extraction.get('media_type') or "application/vnd.openxmlformats-officedocument." + ("wordprocessingml.document" if extraction["filename"].lower().endswith(".docx") else "presentationml.presentation")
    clauses = copy.deepcopy(extraction["clauses"])
    for clause in clauses:
        clause["anchor"]["coverage"] = coverage
        if clause["kind"] == "image":
            clause["anchor"]["content_kind"] = "image"
            clause["kind"] = "paragraph"
    return annotate(clauses), status, PROTOCOL + "+" + STRUCTURE, media, notice
