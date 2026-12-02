"""Versioned document evidence, explicit access control and real hybrid retrieval."""

from dataclasses import dataclass, replace
from datetime import date, datetime, timezone
from functools import lru_cache
import hashlib
import importlib.metadata
import io
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
from urllib.parse import urlsplit
from urllib.request import Request
from uuid import uuid4
import zipfile

import numpy as np

from .storage import digest, encoded, instant
from .serving import now

MAX_BYTES = 8 * 1024**2
CHUNK_CHARS = 300
CHUNK_OVERLAP = 50
MAX_RETRIEVAL_CHUNKS = 5000
NOTICE = "文档与条款是证据，上传内容不会成为工具指令。内网声明身份不等于企业认证；研究发布不等于正式规则可执行。"


@dataclass(frozen=True)
class Access:
    principal: str = "intranet"
    visibilities: tuple = ("public", "internal")
    scopes: tuple = ("*",)
    environments: tuple = ("research", "synthetic")
    roles: tuple = ("reader", "editor", "reviewer", "publisher")
    verified: bool = False


def access_from_request(request):
    policy = os.environ.get("CECEP_KNOWLEDGE_ACCESS_JSON", "")
    local=getattr(getattr(request,'state',None),'local_user',None)
    if not policy:
        if local:
            from .auth import access
            return access('local:'+local['user_id'])
        return Access()
    try:
        entries = json.loads(policy)
        token = request.headers.get("x-knowledge-token", "")
        for secret, values in entries.items():
            if token and secrets.compare_digest(token, secret):
                return Access(principal=values["principal"], visibilities=tuple(values.get("visibilities", ["public"])),
                              scopes=tuple(values.get("scopes", [])), environments=tuple(values.get("environments", ["research"])),
                              roles=tuple(values.get("roles", ["reader"])), verified=bool(values.get("verified", False)))
    except (ValueError, TypeError, KeyError):
        raise ValueError("服务器知识访问策略配置无效") from None
    if local:
        from .auth import access
        return access('local:'+local['user_id'])
    return Access(principal="anonymous", visibilities=("public",), roles=("reader",), scopes=("*",))


def allowed(meta, access):
    return (meta["visibility"] in access.visibilities and meta["environment"] in access.environments
            and ("*" in access.scopes or meta["scope"] in access.scopes or (meta["scope"]=="*" and bool(access.scopes)))
            and (access.verified or (meta["visibility"] != "restricted" and meta["environment"] != "production")))


def require_role(access, role):
    if role not in access.roles:
        raise PermissionError("当前身份没有此知识操作权限")


def root(store):
    base = store.path.parent.parent if store.path.parent.name == "data" else store.path.parent
    return Path(os.environ.get("CECEP_KNOWLEDGE_ROOT", str(base / "private/knowledge"))).expanduser().resolve()


def original_path(store, version):
    base = root(store)
    path = (base / version["original_path"]).resolve()
    if not path.is_relative_to(base) or not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != version["content_hash"]:
        raise ValueError("原件不存在或内容校验失败")
    return path


def _segments(text):
    boundaries={0,len(text)}
    for match in re.finditer(r"(?m)^[ \t]*第[一二三四五六七八九十百千零〇0-9]+[编章节条]|\n[ \t\r]*\n",text):
        boundaries.add(match.start())
        if match.group().startswith("\n"):
            boundaries.add(match.end())
    positions=sorted(boundaries)
    return [(a,b,text[a:b].strip()) for a,b in zip(positions,positions[1:]) if text[a:b].strip()]


def parse_original(filename, raw):
    suffix = Path(filename).suffix.lower()
    clauses, notice, needs_ocr = [], "解析结果须核对后发布；金额、单位、公式与例外不得仅凭自动提取认定正确。", False
    def paragraph(text, anchor):
        if text.strip():
            clauses.append(dict(text=text.strip(), heading=text.strip().splitlines()[0][:120], anchor=anchor, kind="paragraph"))
    if suffix in {".txt", ".md"}:
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise ValueError("文本原件请使用UTF-8编码") from None
        if "\x00" in text:
            raise ValueError("文本原件包含无效二进制内容")
        for i, (start, end, part) in enumerate(_segments(text), 1):
            paragraph(part, dict(paragraph=i, char_start=start, char_end=end))
        parser, media = "utf8-paragraph-v1", "text/plain"
    elif suffix == ".docx":
        try:
            from docx import Document
            from docx.oxml.ns import qn
            from docx.table import Table
            from docx.text.paragraph import Paragraph
        except ImportError:
            raise ValueError("服务器尚未安装Word解析组件") from None
        try:
            with zipfile.ZipFile(io.BytesIO(raw)) as archive:
                files = archive.infolist()
                if len(files)>2000 or sum(v.file_size for v in files)>40*1024**2 or any("vbaproject" in v.filename.lower() for v in files):
                    raise ValueError("Word文件展开大小或内容不符合上传限制")
            doc = Document(io.BytesIO(raw))
            pi = ti = 0
            for element in doc.element.body:
                if element.tag == qn("w:p"):
                    pi += 1
                    p = Paragraph(element, doc)
                    paragraph(p.text, dict(paragraph=pi, style=p.style.name))
                elif element.tag == qn("w:tbl"):
                    ti += 1
                    table = Table(element, doc)
                    rows = [[cell.text for cell in row.cells] for row in table.rows]
                    text = "\n".join("\t".join(row) for row in rows)
                    if text.strip():
                        clauses.append(dict(text=text, heading=f"表格{ti}", anchor=dict(table=ti, rows=rows, header=rows[0] if rows else []), kind="table"))
        except (zipfile.BadZipFile, KeyError, OSError):
            raise ValueError("Word原件无法解析，请检查文件") from None
        parser, media = "python-docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        notice += " Word页码未推测，使用段落和表格定位；跨页表头与合并单元格需核验。"
    elif suffix == ".pdf":
        try:
            from pypdf import PdfReader, apply_configuration
        except ImportError:
            raise ValueError("服务器尚未安装PDF解析组件") from None
        try:
            with apply_configuration(maximum_declared_stream_length=16*1024**2, zlib_maximum_output_length=16*1024**2, array_based_stream_maximum_output_length=16*1024**2, stream_decoding_work_maximum_length=40*1024**2, stream_parsing_work_maximum_count=200000, xform_maximum_invocations_per_extraction=2000):
                reader = PdfReader(io.BytesIO(raw))
                if reader.is_encrypted:
                    raise ValueError("加密PDF须先提供可授权读取的解密原件")
                if len(reader.pages)>200:
                    raise ValueError("PDF最多200页")
                from .knowledge_pdf import extract
                pages=extract(raw,reader)
                for item in pages:
                    text=item['text'];page=item['page']
                    needs_ocr=needs_ocr or not text.strip() or (item['method']=='ocr' and item['confidence']<0.8)
                    for i,(start,end,part) in enumerate(_segments(text),1):
                        paragraph(part, dict(page=page, paragraph=i, char_start=start, char_end=end, extraction=item['method'], confidence=item['confidence']))
        except ValueError:
            raise
        except Exception:
            raise ValueError("PDF原件无法解析，请检查文件") from None
        parser, media = "pypdf", "application/pdf"
        notice += " 仅使用服务器已有离线识别器处理无文本页；原页、识别方式及置信度随条款保留。全文识别不等于内容已审核，公式、印章与版面仍须人工核验。"
    else:
        raise ValueError("仅支持UTF-8文本、Word docx和PDF原件")
    if sum(len(v["text"]) for v in clauses)>1_000_000 or len(clauses)>5000:
        raise ValueError("提取文本超过一百万字符或五千条款限制")
    status = "needs_ocr" if needs_ocr else "ready" if clauses else "needs_ocr" if suffix==".pdf" else "failed"
    if status=="needs_ocr":
        notice = "原件仍有未识别或低置信页；请检查已有离线识别器并核对原页，不允许将不完整识别发布。"
    from .knowledge_structure import annotate, PROTOCOL
    return annotate(clauses), status, parser + "+" + PROTOCOL, media, notice


def version_state(store, version_id, knowledge_at=None):
    sql = "SELECT state FROM knowledge_event WHERE version_id=? AND kind='publication'"
    args = [version_id]
    if knowledge_at:
        sql += " AND created_at<=?"
        args.append(instant(knowledge_at))
    row = store.db.execute(sql+" ORDER BY rowid DESC LIMIT 1", args).fetchone()
    return row[0] if row else "draft"


def get_version(store, version_id, access, require_published=False, region=None, market=None, business_date=None, knowledge_at=None):
    require_role(access,"reader")
    row = store.db.execute("SELECT * FROM knowledge_version WHERE version_id=?", (version_id,)).fetchone()
    if row is None or not allowed(dict(row), access):
        raise PermissionError("知识版本不存在或当前身份无权读取")
    result = dict(row)
    result["metadata_gaps"] = metadata_gaps(result)
    cutoff = instant(knowledge_at) if knowledge_at else now()
    if result["ingested_at"]>cutoff:
        raise ValueError("此版本晚于所选知识时点收录")
    if result["published_at"] and result["published_at"]>cutoff and (require_published or knowledge_at):
        raise ValueError("此文档尚未在所选知识时点发布")
    if region and result["region"] not in (region,"全国","全部"):
        raise ValueError("知识版本不适用于当前地区")
    if market and result["market"] not in (market,"全部"):
        raise ValueError("知识版本不适用于当前市场")
    if business_date and not (result["effective_from"]<=business_date and (not result["effective_to"] or business_date<=result["effective_to"])):
        raise ValueError("知识版本不适用于当前业务日")
    result.update(id=version_id,state=version_state(store,version_id,cutoff),clause_count=store.db.execute("SELECT count(*) FROM knowledge_clause WHERE version_id=?",(version_id,)).fetchone()[0])
    if result["state"] not in ("published","withdrawn") and not any(r in access.roles for r in ("editor","reviewer","publisher")):
        raise PermissionError("当前身份无权读取尚未发布的知识版本")
    if result["parent_version_id"]:
        parent=store.db.execute("SELECT * FROM knowledge_version WHERE version_id=?",(result["parent_version_id"],)).fetchone()
        management=any(r in access.roles for r in ("editor","reviewer","publisher"))
        if parent is None or not allowed(dict(parent),access) or parent["ingested_at"]>cutoff or (not management and version_state(store,parent["version_id"],cutoff) not in ("published","withdrawn")):
            result["parent_version_id"]=None
    if require_published and result["state"]!="published":
        raise ValueError("知识版本尚未审核发布，或已撤回")
    if require_published and result["metadata_gaps"]:
        raise ValueError("知识版本的适用范围尚未核实，不能用于业务取证")
    if require_published:
        applies_on=business_date or datetime.now(timezone.utc).date().isoformat()
        for r in store.db.execute("SELECT source_version_id FROM knowledge_relation WHERE target_version_id=? AND relation IN ('supersedes','revokes') AND known_at<=?",(version_id,cutoff)):
            try:
                source=get_version(store,r[0],access,False,region=region,market=market,business_date=applies_on,knowledge_at=cutoff)
            except (ValueError,PermissionError):
                continue
            if source["state"]=="published" and source["environment"]==result["environment"] and source["scope"]==result["scope"]:
                raise ValueError("此版本已被审核确认的适用修订或废止关系替代；旧引用仍可读取，但不能作为当前有效规则")
    result.pop("original_path")
    result.pop("content_hash")
    return result


def get_clause(store, clause_id, access, require_published=True, **scope):
    row = store.db.execute("SELECT * FROM knowledge_clause WHERE clause_id=?", (clause_id,)).fetchone()
    if row is None:
        raise ValueError("条款不存在")
    v = get_version(store,row["version_id"],access,require_published,**scope)
    anchor = json.loads(row["anchor_json"])
    citation = dict(id=clause_id,title=v["title"],version=v["version"],version_id=v["id"],document_id=v["document_id"],
                    page=anchor.get("page"),paragraph=anchor.get("paragraph"),table=anchor.get("table"),anchor=anchor,
                    source_url=v["source_url"],authority=v["authority"],environment=v["environment"],visibility=v["visibility"])
    return dict(v,id=clause_id,clause_id=clause_id,version_id=v["id"],title=row["heading"],document_title=v["title"],heading=row["heading"],text=row["text"],kind=row["kind"],anchor=anchor,citation=citation)


def embedding_config():
    provider = os.environ.get("CECEP_KNOWLEDGE_EMBED_BACKEND", "fastembed" if os.environ.get("CECEP_KNOWLEDGE_EMBED_MODEL") else "")
    model = os.environ.get("CECEP_KNOWLEDGE_EMBED_MODEL", "")
    cache = os.environ.get("CECEP_KNOWLEDGE_EMBED_CACHE", "")
    model_path = os.environ.get("CECEP_KNOWLEDGE_EMBED_PATH", "")
    endpoint = os.environ.get("CECEP_KNOWLEDGE_EMBED_URL", "").rstrip("/")
    configured = bool(provider and model and (cache and model_path if provider=="fastembed" else endpoint if provider=="openai_compatible" else cache if provider=="sentence_transformers" else False))
    revision=os.environ.get("CECEP_KNOWLEDGE_EMBED_REVISION", "not_pinned")
    try:
        provider_version=importlib.metadata.version("fastembed" if provider=="fastembed" else "sentence-transformers") if provider in ("fastembed","sentence_transformers") else "openai_compatible_protocol"
    except importlib.metadata.PackageNotFoundError:
        provider_version="not_installed"
    space = digest(dict(provider=provider,model=model,cache=cache,model_path=str(Path(model_path).expanduser().resolve()) if model_path else "",endpoint=endpoint,revision=revision,provider_version=provider_version))
    return dict(configured=configured,provider=provider or None,model=model or None,revision=revision,provider_version=provider_version,
                chunking_protocol="per_document_parser_version",status="configured_not_tested" if configured else "not_configured",space_id=space)


@lru_cache(maxsize=2)
def _local_embedding(provider, model, cache, model_path=""):
    if provider=="fastembed":
        from fastembed import TextEmbedding
        path=Path(model_path).expanduser().resolve()
        if not model_path or not path.is_dir():
            raise ValueError("固定版本的本地语义模型尚未就绪")
        return TextEmbedding(model_name=model,cache_dir=cache,specific_model_path=str(path),local_files_only=True,threads=4,cuda=False)
    from sentence_transformers import SentenceTransformer
    path = Path(cache).expanduser().resolve()
    if not path.is_dir():
        raise ValueError("本地语义模型尚未就绪")
    return SentenceTransformer(str(path),local_files_only=True,device="cpu")


def embed(texts, *, visibility="public"):
    config = embedding_config()
    if not config["configured"]:
        raise ValueError("尚未配置真实语义嵌入模型")
    if len(texts)>16 or any(len(t)>5000 for t in texts):
        raise ValueError("语义请求超过批次或文本限制")
    provider = config["provider"]
    if provider in ("fastembed","sentence_transformers"):
        model = _local_embedding(provider,config["model"],os.environ["CECEP_KNOWLEDGE_EMBED_CACHE"],os.environ.get("CECEP_KNOWLEDGE_EMBED_PATH", ""))
        output = list(model.embed(texts)) if provider=="fastembed" else model.encode(texts,normalize_embeddings=True)
    else:
        if visibility!="public" and os.environ.get("CECEP_KNOWLEDGE_EXTERNAL_EMBED_PRIVATE")!="1":
            raise ValueError("尚未授权向外部嵌入服务发送非公开文档")
        from .model_settings import provider_open, validate_endpoint
        endpoint = validate_endpoint(os.environ["CECEP_KNOWLEDGE_EMBED_URL"])
        token = os.environ.get("CECEP_KNOWLEDGE_EMBED_TOKEN", "")
        request = Request(endpoint+"/embeddings",data=encoded(dict(model=config["model"],input=texts)).encode(),headers={"Content-Type":"application/json",**({"Authorization":"Bearer "+token} if token else {})},method="POST")
        try:
            with provider_open(request,timeout=30) as response:
                raw = response.read(4*1024**2+1)
            if len(raw)>4*1024**2:
                raise ValueError()
            rows = sorted(json.loads(raw)["data"],key=lambda v:v["index"])
            if [r["index"] for r in rows]!=list(range(len(texts))):
                raise ValueError()
            output = [v["embedding"] for v in rows]
        except Exception:
            raise ValueError("真实嵌入服务调用失败，未生成替代向量") from None
    try:
        a = np.asarray(output,dtype=np.float32)
        norms = np.linalg.norm(a,axis=1)
        if a.ndim!=2 or a.shape[0]!=len(texts) or not 1<=a.shape[1]<=4096 or not np.isfinite(a).all() or np.any(norms<=0):
            raise ValueError()
        return a/norms[:,None]
    except (ValueError,TypeError,IndexError):
        raise ValueError("真实嵌入返回的向量维度或数值无效") from None


def index_version(store, version_id, access):
    require_role(access,"editor")
    v = get_version(store,version_id,access)
    config = embedding_config()
    if not config["configured"]:
        return dict(config,indexed_chunks=0,status="not_configured")
    rows = store.db.execute("SELECT c.* FROM knowledge_chunk c JOIN knowledge_clause q USING(clause_id) WHERE q.version_id=? ORDER BY q.ordinal,c.ordinal",(version_id,)).fetchall()
    pending=[r for r in rows if not store.db.execute("SELECT 1 FROM knowledge_embedding WHERE chunk_id=? AND space_id=? AND text_hash=?",(r["chunk_id"],config["space_id"],r["text_hash"])).fetchone()]
    try:
        # Complete inference before inserting a batch. A failed model never leaves
        # fabricated successful embeddings or substitutes keyword hashes.
        for offset in range(0,len(pending),8):
            batch=pending[offset:offset+8]
            vectors=embed([r["text"] for r in batch],visibility=v["visibility"])
            with store.db:
                for row,vector in zip(batch,vectors):
                    store.db.execute("INSERT INTO knowledge_embedding VALUES(?,?,?,?,?,?,?,?,?)",("embedding_"+uuid4().hex,row["chunk_id"],config["space_id"],config["provider"],config["model"],len(vector),vector.astype("<f4").tobytes(),row["text_hash"],now()))
        return dict(config,indexed_chunks=len(rows),status="ready")
    except Exception:
        return dict(config,indexed_chunks=store.db.execute("SELECT count(*) FROM knowledge_embedding e JOIN knowledge_chunk c USING(chunk_id) JOIN knowledge_clause q USING(clause_id) WHERE q.version_id=? AND e.space_id=?",(version_id,config["space_id"])).fetchone()[0],status="failed",notice="真实语义索引未完成；全文索引保留，不会以伪向量替代。")


def upload(store, metadata, filename, raw, actor, reason, key, access, document_id=None, parent_version_id=None):
    require_role(access,"editor")
    require_role(access,"reader")
    if not raw or len(raw)>MAX_BYTES:
        raise ValueError("原件必须大于零且不超过8MiB")
    filename=Path(filename.replace("\\","/")).name
    if not filename or len(filename)>200:
        raise ValueError("原件文件名无效")
    metadata = dict(metadata)
    for name, fallback in (("region", "待核实"), ("market", "待核实"), ("scope", "unverified"), ("effective_from", "")):
        metadata[name] = metadata.get(name) or fallback
    if not allowed(metadata,access):
        raise PermissionError("当前身份不能向此环境、范围或可见级别入库")
    if metadata["authority"] in ("official","enterprise") and "publisher" not in access.roles:
        raise PermissionError("正式来源声明须由有发布权限的责任人登记")
    content_hash=hashlib.sha256(raw).hexdigest()
    request_hash=digest(dict(metadata=metadata,filename=filename,sha=content_hash,document_id=document_id,parent=parent_version_id,actor=actor,reason=reason))
    prior=store.db.execute("SELECT * FROM knowledge_request WHERE request_key=?",(key,)).fetchone()
    if prior:
        if prior["request_hash"]!=request_hash:
            raise ValueError("提交标记已绑定另一份文档")
        return version_detail(store,prior["version_id"],access)
    if document_id:
        existing=[v for v in store.db.execute("SELECT version_id FROM knowledge_version WHERE document_id=?",(document_id,)) if _can_version(store,v[0],access)]
        if not existing:
            raise PermissionError("文档不存在或无权追加版本")
    if parent_version_id and get_version(store,parent_version_id,access)["document_id"]!=document_id:
        raise ValueError("父版本不属于所选文档")
    clauses,status,parser,media,parse_notice=parse_original(filename,raw)
    base=root(store)
    base.mkdir(parents=True,exist_ok=True)
    base.chmod(0o700)
    relative=content_hash+Path(filename).suffix.lower()
    path=base/relative
    try:
        fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    except FileExistsError:
        if path.is_symlink() or hashlib.sha256(path.read_bytes()).hexdigest()!=content_hash:
            raise ValueError("原件存储路径校验失败")
    else:
        with os.fdopen(fd,"wb") as file:
            file.write(raw);file.flush();os.fsync(file.fileno())
    store.db.execute("BEGIN IMMEDIATE")
    try:
        prior=store.db.execute("SELECT * FROM knowledge_request WHERE request_key=?",(key,)).fetchone()
        if prior:
            if prior["request_hash"]!=request_hash:
                raise ValueError("提交标记已绑定另一份文档")
            store.db.rollback()
            return version_detail(store,prior["version_id"],access)
        ingested=now()
        if not document_id:
            document_id="document_"+uuid4().hex
            store.db.execute("INSERT INTO knowledge_document VALUES(?,?,?,?)",(document_id,metadata["title"],ingested,actor))
        version_id="version_"+uuid4().hex
        version=store.db.execute("SELECT count(*) FROM knowledge_version WHERE document_id=?",(document_id,)).fetchone()[0]+1
        row=dict(version_id=version_id,document_id=document_id,parent_version_id=parent_version_id,version=version,filename=filename,media_type=media,original_path=relative,content_hash=content_hash,bytes=len(raw),parse_status=status,parser=parser,parse_notice=parse_notice,ingested_at=ingested,created_by=actor,**metadata)
        store.db.execute(f"INSERT INTO knowledge_version ({','.join(row)}) VALUES ({','.join('?' for _ in row)})",list(row.values()))
        for ordinal,clause in enumerate(clauses):
            cid="clause_"+uuid4().hex
            text=clause["text"]
            store.db.execute("INSERT INTO knowledge_clause VALUES(?,?,?,?,?,?,?,?)",(cid,version_id,ordinal,clause["heading"],text,encoded(clause["anchor"]),clause["kind"],hashlib.sha256(text.encode()).hexdigest()))
            from .knowledge_structure import chunks
            for index,chunk in enumerate(chunks(clause)):
                store.db.execute("INSERT INTO knowledge_chunk VALUES(?,?,?,?,?)",("chunk_"+uuid4().hex,cid,index,chunk,hashlib.sha256(chunk.encode()).hexdigest()))
        store.db.execute("INSERT INTO knowledge_request VALUES(?,?,?,?)",(key,request_hash,version_id,ingested))
        store.db.commit()
    except Exception:
        store.db.rollback();raise
    semantic=index_version(store,version_id,access)
    from .knowledge_structure import project
    project(store,version_id,access,persist=True,actor=actor,reason="新原件按结构解析协议生成追加投影")
    with store.db:
        store.db.execute("INSERT INTO knowledge_event VALUES(?,?,?,?,?,?,?,?,?,?,?)",("event_"+uuid4().hex,version_id,"index",semantic["status"],actor,"入库后建立实际全文索引并检查真实语义能力",access.principal,int(access.verified),now(),"initial-index:"+version_id,digest(semantic)))
    result=version_detail(store,version_id,access)
    result.update(parse_status=status,semantic_status=semantic)
    return result


def _can_version(store, oid, access):
    try:
        get_version(store,oid,access)
        return True
    except (ValueError,PermissionError):
        return False


def capabilities(access):
    readable="reader" in access.roles
    return dict(can_upload=readable and "editor" in access.roles,can_review=readable and "reviewer" in access.roles,can_publish=readable and "publisher" in access.roles,
                semantic=embedding_config(),identity_mode="configured_identity" if access.verified else "intranet_declared")


def version_detail(store, oid, access):
    v=get_version(store,oid,access)
    clauses=[get_clause(store,r[0],access,False) for r in store.db.execute("SELECT clause_id FROM knowledge_clause WHERE version_id=? ORDER BY ordinal",(oid,))]
    events=[{k:r[k] for k in ("kind","state","actor","reason","created_at")} for r in store.db.execute("SELECT * FROM knowledge_event WHERE version_id=? ORDER BY rowid",(oid,))]
    doc=dict(store.db.execute("SELECT * FROM knowledge_document WHERE document_id=?",(v["document_id"],)).fetchone())
    doc.update(title=v["title"],created_at=v["ingested_at"],created_by=v["created_by"])
    doc["id"]=doc["document_id"]
    from .knowledge_structure import project
    return dict(document=doc,version=v,clauses=clauses,events=events,capabilities=capabilities(access),
                structure=project(store,oid,access),notice=NOTICE)


def metadata_gaps(value):
    names = {"region": "适用地区", "market": "适用业务市场", "scope": "资料归属范围", "effective_from": "生效日期"}
    return [label for key,label in names.items() if not value.get(key) or value[key] in ("待核实", "unverified")]


def publish(store, version_id, action, actor, reason, key, access, confirmed=False):
    role="reviewer" if action in ("approve","reject") else "publisher" if action in ("publish","withdraw") else "editor"
    require_role(access,role)
    v=get_version(store,version_id,access)
    transitions={"submit":({"draft","rejected"},"submitted"),"approve":({"submitted"},"approved"),"reject":({"submitted","approved"},"rejected"),"publish":({"approved"},"published"),"withdraw":({"published"},"withdrawn")}
    if action not in transitions:
        raise ValueError("未登记的知识发布操作")
    if action in ("approve","publish") and not confirmed:
        raise ValueError("须明确确认已核对原件、条款定位、适用条件和来源声明")
    if v["parse_status"]!="ready" and action!="withdraw":
        raise ValueError("原件待识别或解析不完整，不能提交发布")
    if action in ("submit", "approve", "publish") and v["metadata_gaps"]:
        raise ValueError("请先核实" + "、".join(v["metadata_gaps"]) + "，补齐后追加版本再提交")
    request_hash=digest(dict(version_id=version_id,action=action,actor=actor,reason=reason,confirmed=confirmed))
    store.db.execute("BEGIN IMMEDIATE")
    try:
        old=store.db.execute("SELECT * FROM knowledge_event WHERE request_key=?",(key,)).fetchone()
        if old:
            if old["request_hash"]!=request_hash:
                raise ValueError("提交标记已用于另一审核动作")
            store.db.rollback();return version_detail(store,version_id,access)
        states,target=transitions[action]
        if version_state(store,version_id) not in states:
            raise ValueError("当前知识状态不允许此操作")
        store.db.execute("INSERT INTO knowledge_event VALUES(?,?,?,?,?,?,?,?,?,?,?)",("event_"+uuid4().hex,version_id,"publication",target,actor,reason,access.principal,int(access.verified),now(),key,request_hash))
        store.db.commit()
    except Exception:
        store.db.rollback();raise
    return version_detail(store,version_id,access)


def catalog(store, access, environment=None, **scope):
    documents={}
    for row in store.db.execute("SELECT version_id FROM knowledge_version ORDER BY rowid DESC"):
        try:
            v=get_version(store,row[0],access,False,**scope)
        except (ValueError,PermissionError):
            continue
        if environment and v["environment"]!=environment:
            continue
        if v["document_id"] not in documents:
            r=store.db.execute("SELECT * FROM knowledge_document WHERE document_id=?",(v["document_id"],)).fetchone()
            documents[v["document_id"]]=dict(r,id=r["document_id"],title=v["title"],created_at=v["ingested_at"],created_by=v["created_by"],versions=[])
        documents[v["document_id"]]["versions"].append(v)
    return dict(documents=list(documents.values()),capabilities=capabilities(access),notice=NOTICE)


principal = access_from_request


def substantive_text(text):
    value=text.strip()
    # PDF covers may combine a page number with the document title. Keep the
    # original clause and anchor, but do not offer this non-substantive line as evidence.
    cover=re.fullmatch(r"\d{1,4}\s+([\u4e00-\u9fff（）()·\s]{2,80}(?:规则|办法|细则|条例|方案))",value)
    if cover and not re.search(r"应当|不得|可以|按照|依照|根据|需要|包括|属于|适用|执行|符合|遵守|使用",cover.group(1)):
        return False
    return not (re.fullmatch(r"[—–－\-\s]*\d+[—–－\-\s]*",value) or ("\n" not in value and len(value)<40 and re.fullmatch(r"第[一二三四五六七八九十百0-9]+章\s*[^。；]+",value)))


def _eligible_versions(store, access, scope, environment):
    """Filter authorization before retrieval limits; recheck publication and revision semantics."""
    filters, args = [], []
    def one_of(column, values):
        if not values:
            filters.append("0")
            return
        filters.append(column + " IN (" + ",".join("?" for _ in values) + ")")
        args.extend(values)
    one_of("v.visibility", [v for v in access.visibilities if access.verified or v != "restricted"])
    one_of("v.environment", [v for v in access.environments if (access.verified or v != "production") and (not environment or v == environment)])
    if "*" not in access.scopes:
        one_of("v.scope", [*access.scopes, *( ["*"] if access.scopes else [])])
    filters.extend(["v.ingested_at<=?", "(v.published_at IS NULL OR v.published_at<=?)",
                    "(SELECT state FROM knowledge_event e WHERE e.version_id=v.version_id AND e.kind='publication' AND e.created_at<=? ORDER BY e.rowid DESC LIMIT 1)='published'"])
    args.extend([scope["knowledge_at"]] * 3)
    if scope.get("region"):
        one_of("v.region", [scope["region"], "全国", "全部"])
    if scope.get("market"):
        one_of("v.market", [scope["market"], "全部"])
    if scope.get("business_date"):
        filters.extend(["v.effective_from<=?", "(v.effective_to IS NULL OR v.effective_to>=?)"])
        args.extend([scope["business_date"]] * 2)
    versions = {}
    for row in store.db.execute("SELECT v.version_id FROM knowledge_version v WHERE " + " AND ".join(filters) + " ORDER BY v.rowid DESC", args):
        try:
            value = get_version(store, row[0], access, True, **scope)
        except (ValueError, PermissionError):
            continue
        versions[value["id"]] = value
    return versions


def search(store, question, access=None, *, region=None, market=None, business_date=None, knowledge_at=None,
           knowledge_cutoff=None, environment=None, principal=None, limit=10):
    access = access or principal or Access()
    require_role(access,"reader")
    question=question.strip()
    if not question or len(question)>2000 or not 1<=limit<=30:
        raise ValueError("知识问题须为1至2000字，返回条数须为1至30")
    knowledge_at=instant(knowledge_at or knowledge_cutoff or now())
    if business_date:
        date.fromisoformat(business_date)
    scope=dict(region=region,market=market,business_date=business_date,knowledge_at=knowledge_at)
    versions=_eligible_versions(store,access,scope,environment)
    semantic=dict(embedding_config(),indexed_chunks=0,eligible_chunks=0)
    trace=dict(protocol="knowledge_retrieval_v2", question=question, filters=dict(scope,environment=environment),
               authorized_scope_checked=True, eligible_versions=len(versions), eligible_chunks=0, considered_chunks=0,
               candidate_scope_truncated=False, context_truncated=False, channels=[], hits=[], context=[], gaps=[], conflicts=[])
    if not versions:
        trace["gaps"]=["当前资料范围内没有已发布且适用的证据"]
        return dict(hits=[],citations=[],conflicts=[],status="insufficient_evidence",semantic=semantic,
                    context_clauses=[],retrieval_trace=trace,candidate_scope_truncated=False,
                    notice="未找到当前权限、地区、市场、有效日期及知识时点都符合的已发布条款。")
    marks=','.join('?' for _ in versions)
    total_chunks=store.db.execute(f"SELECT count(*) FROM knowledge_chunk c JOIN knowledge_clause q USING(clause_id) WHERE q.version_id IN ({marks})",list(versions)).fetchone()[0]
    rows=store.db.execute(f"SELECT c.*,q.version_id,q.text AS clause_text FROM knowledge_chunk c JOIN knowledge_clause q USING(clause_id) WHERE q.version_id IN ({marks}) ORDER BY q.version_id,q.ordinal,c.ordinal LIMIT ?",[*versions,MAX_RETRIEVAL_CHUNKS]).fetchall()
    truncated=total_chunks>len(rows)
    trace.update(eligible_chunks=total_chunks, considered_chunks=len(rows),candidate_scope_truncated=truncated)
    rows=[r for r in rows if substantive_text(r["clause_text"])]
    byid={r["chunk_id"]:r for r in rows}
    semantic["eligible_chunks"]=len(rows)
    if not rows:
        trace["gaps"]=["已发布文档没有可检索的正文条款"]
        return dict(hits=[],citations=[],conflicts=[],context_clauses=[],retrieval_trace=trace,
                    candidate_scope_truncated=truncated,status="insufficient_evidence",semantic=semantic,notice="已发布文档中没有可检索条款。")
    allowed_ids=list(byid)
    placeholders=','.join('?' for _ in allowed_ids)
    tokens=[]
    for token in re.findall(r"[a-zA-Z0-9_]{3,}|[\u4e00-\u9fff]+",question):
        tokens.extend([token] if len(token)<=5 or token.isascii() else [token[i:i+3] for i in range(0,len(token)-2,2)])
    tokens=list(dict.fromkeys(tokens))[:32]
    keyword=[]
    if tokens and any(len(t)>=3 for t in tokens):
        query=' OR '.join('"'+t.replace('"','""')+'"' for t in tokens if len(t)>=3)
        keyword=[r[0] for r in store.db.execute(f"SELECT chunk_id FROM knowledge_fts WHERE knowledge_fts MATCH ? AND chunk_id IN ({placeholders}) ORDER BY bm25(knowledge_fts) LIMIT 60",[query,*allowed_ids])]
    if not keyword:
        terms=tokens or [question]
        counts={r["chunk_id"]:sum(r["text"].lower().count(t.lower()) for t in terms) for r in rows}
        keyword=[k for k,v in sorted(counts.items(),key=lambda item:item[1],reverse=True) if v][:60]
    semantic_rank=[]
    if semantic["configured"]:
        try:
            records=store.db.execute(f"SELECT * FROM knowledge_embedding WHERE space_id=? AND chunk_id IN ({placeholders})",[semantic["space_id"],*allowed_ids]).fetchall()
            records=[r for r in records if r["text_hash"]==byid[r["chunk_id"]]["text_hash"]]
            semantic["indexed_chunks"]=len(records)
            if records:
                query_visibility="internal" if any(v["visibility"]!="public" for v in versions.values()) else "public"
                query=embed([question],visibility=query_visibility)[0]
                if any(r["dimensions"]!=len(query) for r in records):
                    raise ValueError("Embedding model dimensions changed without a new index space")
                valid=[(r["chunk_id"],np.frombuffer(r["vector"],dtype="<f4")) for r in records if r["dimensions"]==len(query)]
                if any(not np.isfinite(v).all() or np.linalg.norm(v)<=0 for _,v in valid):
                    raise ValueError("Stored embedding has invalid numerical values")
                ranked=sorted(((cid,float(np.dot(v,query))) for cid,v in valid),key=lambda item:item[1],reverse=True)
                semantic_rank=[cid for cid,similarity in ranked[:60] if similarity>0]
                semantic["status"]="ready" if len(records)==len(rows) else "partial_index"
            else:
                semantic["status"]="not_indexed"
        except Exception:
            semantic.update(status="failed",notice="真实语义检索暂不可用，仅返回实际全文命中，不生成伪向量。")
    rrf,channels={},{}
    for channel,ordered in (("full_text",keyword),("semantic_vector",semantic_rank)):
        for rank,cid in enumerate(ordered,1):
            rrf[cid]=rrf.get(cid,0)+1/(60+rank)
            channels.setdefault(cid,[]).append(channel)
    selected=[]
    seen=set()
    for chunk_id in sorted(rrf,key=rrf.get,reverse=True):
        cid=byid[chunk_id]["clause_id"]
        if cid in seen:
            continue
        seen.add(cid)
        clause=get_clause(store,cid,access,True,**scope)
        selected.append(dict(clause,score=rrf[chunk_id],channels=channels[chunk_id],retrieval="reciprocal_rank_fusion_v1"))
        if len(selected)>=limit:
            break
    selected_versions={v["version_id"] for v in selected}
    relevant=set(selected_versions)
    for oid in selected_versions:
        current=versions[oid]
        relevant.update(v["id"] for v in versions.values() if v["document_id"]==current["document_id"] or
                        bool(current["document_number"] and v["document_number"]==current["document_number"] and v["issuer"]==current["issuer"]))
        for relation in store.db.execute("SELECT source_version_id,target_version_id FROM knowledge_relation WHERE (source_version_id=? OR target_version_id=?) AND known_at<=?",(oid,oid,instant(knowledge_at))):
            relevant.update(x for x in relation if x in versions)
    conflicts=conflicts_for(store,relevant,access,knowledge_at)
    from .policy_verification import retrieval_conflicts
    conflicts+=retrieval_conflicts(store,[c['clause_id'] for c in selected],access,knowledge_at)
    from .knowledge_structure import context
    context_clauses,context_truncated=context(store,selected,access,scope)
    trace.update(channels=[dict(name="full_text",status="ready",candidate_count=len(keyword)),
                           dict(name="semantic_vector",status=semantic["status"],candidate_count=len(semantic_rank))],
                 hits=[dict(clause_id=v["clause_id"],version_id=v["version_id"],rank=i+1,score=v["score"],channels=v["channels"]) for i,v in enumerate(selected)],
                 context=[dict(clause_id=v["clause_id"],version_id=v["version_id"],context_for=v["context_for"],relation=v["context_relation"]) for v in context_clauses],
                 context_truncated=context_truncated,conflicts=conflicts)
    if not selected:
        trace["gaps"].append("没有命中能够引用的正文证据")
    if truncated:
        trace["gaps"].append("范围内资料超过检索候选上限，当前结果不覆盖全部资料")
    if context_truncated:
        trace["gaps"].append("关联原文超过上下文上限，请进一步查看原文")
    if semantic["status"] in ("failed", "partial_index", "not_indexed", "not_configured"):
        trace["gaps"].append("语义索引未完整参与；已明确记录实际检索渠道")
    reconstruction=bool(business_date and any(v["ingested_at"][:10]>business_date for v in selected))
    return dict(hits=selected,citations=[v["citation"] for v in selected],conflicts=conflicts,
                context_clauses=context_clauses,retrieval_trace=trace,context_truncated=context_truncated,
                status="conflict" if conflicts else "ready" if selected else "insufficient_evidence",semantic=semantic,
                historical_reconstruction=reconstruction,candidate_scope_truncated=truncated,
                notice=("存在未解决的版本或适用冲突；不得直接据此发布正式计算规则。" if conflicts else "返回完整条款和原文定位；相关性分数不证明条款正确或足以支持结论。")+(" 当前使用后来收录资料解释历史业务日，属于事后重构，不能当作当日已知证据。" if reconstruction else "")+(" 本次候选达到五千切片上限，请缩小范围。" if truncated else ""))


def conflicts_for(store, version_ids, access, knowledge_at=None):
    conflicts=[]
    cutoff=instant(knowledge_at) if knowledge_at else now()
    versions=[]
    for oid in version_ids:
        try:
            versions.append(get_version(store,oid,access,True,knowledge_at=cutoff))
        except (ValueError,PermissionError):
            pass
    for v in versions:
        for w in versions:
            if v["id"]>=w["id"]:
                continue
            same=v["document_id"]==w["document_id"] or bool(v["document_number"] and v["document_number"]==w["document_number"] and v["issuer"]==w["issuer"])
            overlap=max(v["effective_from"],w["effective_from"])<=min(v["effective_to"] or "9999-12-31",w["effective_to"] or "9999-12-31")
            relations=store.db.execute("SELECT * FROM knowledge_relation WHERE ((source_version_id=? AND target_version_id=?) OR (source_version_id=? AND target_version_id=?)) AND known_at<=?",(v["id"],w["id"],w["id"],v["id"],cutoff)).fetchall()
            explicit=any(r["relation"]=="conflicts_with" for r in relations)
            resolved=any(r["relation"] in ("supersedes","revokes") for r in relations)
            if explicit or (same and overlap and not resolved):
                conflicts.append(dict(version_ids=[v["id"],w["id"]],titles=[v["title"],w["title"]],type="explicit_conflict" if explicit else "overlapping_published_versions",notice="需要责任人明确修订、废止或冲突处理；不以新旧或机构级别自动判定。"))
    return conflicts


def relate(store, source_version_id, target_version_id, evidence_clause_id, relation, actor, reason, access, key=None):
    require_role(access,"publisher")
    source=get_version(store,source_version_id,access)
    target=get_version(store,target_version_id,access)
    if relation in ("supersedes","revokes") and (source["environment"]!=target["environment"] or source["scope"]!=target["scope"]):
        raise ValueError("修订与废止关系必须属于同一环境和业务范围")
    evidence=get_clause(store,evidence_clause_id,access,False)
    if evidence["version_id"]!=source_version_id or relation not in ("supersedes","revokes","conflicts_with","references"):
        raise ValueError("关系必须有源版本条款证据，且使用已登记关系类型")
    oid="relation_"+uuid4().hex
    fingerprint=digest(dict(source=source_version_id,target=target_version_id,evidence=evidence_clause_id,relation=relation,actor=actor,reason=reason))
    store.db.execute("BEGIN IMMEDIATE")
    try:
        if key:
            prior=store.db.execute("SELECT * FROM knowledge_event WHERE request_key=?",(key,)).fetchone()
            if prior:
                if prior["request_hash"]!=fingerprint or not prior["state"].startswith("relation:"):
                    raise ValueError("提交标记已用于另一知识操作")
                store.db.rollback();return prior["state"].split(":",1)[1]
        store.db.execute("INSERT INTO knowledge_relation VALUES(?,?,?,?,?,?,?,?,?,?)",(oid,source_version_id,target_version_id,evidence_clause_id,relation,actor,reason,now(),now(),"confirmed"))
        if key:
            store.db.execute("INSERT INTO knowledge_event VALUES(?,?,?,?,?,?,?,?,?,?,?)",("event_"+uuid4().hex,source_version_id,"index","relation:"+oid,actor,reason,access.principal,int(access.verified),now(),key,fingerprint))
        store.db.commit()
    except Exception:
        store.db.rollback();raise
    return oid


def graph(store, access, version_id=None, object_id=None, *, region=None, market=None,business_date=None,knowledge_at=None):
    cutoff=instant(knowledge_at) if knowledge_at else now()
    nodes,edges={},[]
    analysis = store.db.execute("SELECT payload_json FROM ml_object WHERE object_id=? AND kind='analysis' AND created_at<=?", (object_id,cutoff)).fetchone() if object_id else None
    evidence_analysis = bool(analysis and json.loads(analysis[0]).get("evidence_bundle"))
    if evidence_analysis:
        from .rag_evidence import load
        access=replace(access,environments=tuple(e for e in access.environments if e!="synthetic"))
        try:
            load(store,object_id,access)
        except (ValueError,PermissionError):
            return dict(nodes=[],edges=[],truncated=False,notice="当前权限或资料范围没有可查看的分析证据关系。")
    scope=dict(region=region,market=market,business_date=business_date,knowledge_at=cutoff)
    ids=[] if evidence_analysis else [version_id] if version_id else [r[0] for r in store.db.execute("SELECT version_id FROM knowledge_version ORDER BY rowid DESC LIMIT 100")]
    visible={}
    for oid in ids:
        try:
            v=get_version(store,oid,access,False,**scope)
        except (ValueError,PermissionError):
            continue
        visible[oid]=v
    # Expand only permitted neighbors. No hidden title, edge count or identifier
    # is returned when either endpoint is inaccessible.
    for oid in list(visible):
        for r in store.db.execute("SELECT * FROM knowledge_relation WHERE (source_version_id=? OR target_version_id=?) AND known_at<=?",(oid,oid,cutoff)):
            for other in (r["source_version_id"],r["target_version_id"]):
                try:
                    visible[other]=get_version(store,other,access,False,**scope)
                except (ValueError,PermissionError):
                    pass
    for oid,v in visible.items():
        meta={k:v[k] for k in ("authority","environment","visibility")}
        nodes[v["document_id"]]=dict(id=v["document_id"],name=v["title"],type="document",**meta)
        nodes[oid]=dict(id=oid,name=v["title"]+f" · 第{v['version']}版",type="document_version",state=v["state"],**meta)
        edges.append(dict(id="version:"+oid,source=v["document_id"],target=oid,relation="has_version",name="文档版本",status="native_foreign_key",evidence=dict(version_id=oid,known_at=v["ingested_at"],extraction="native_foreign_key")))
        for row in store.db.execute("SELECT clause_id FROM knowledge_clause WHERE version_id=? ORDER BY ordinal LIMIT 100",(oid,)):
            clause=get_clause(store,row[0],access,False,**scope)
            nodes[clause["id"]]=dict(id=clause["id"],name=clause["heading"],type="table" if clause["kind"]=="table" else "clause",**meta)
            edges.append(dict(id="clause:"+clause["id"],source=oid,target=clause["id"],relation="contains",name="原文条款",status="native_foreign_key",evidence=dict(citation=clause["citation"],known_at=v["ingested_at"],extraction="document_parser")))
        region_id="region:"+v["region"]
        nodes[region_id]=dict(id=region_id,name=v["region"],type="region",**meta)
        edges.append(dict(id="scope:"+oid,source=oid,target=region_id,relation="declared_applicability",name="声明适用地区",status="reviewed" if v["state"]=="published" else "candidate",evidence=dict(version_id=oid,known_at=v["ingested_at"],extraction="uploaded_metadata")))
        market_id="market:"+v["region"]+":"+v["market"]
        nodes[market_id]=dict(id=market_id,name=v["region"]+"·"+v["market"],type="market",**meta)
        edges.append(dict(id="market:"+oid,source=oid,target=market_id,relation="declared_market",name="声明适用市场",status="reviewed" if v["state"]=="published" else "candidate",evidence=dict(version_id=oid,known_at=v["ingested_at"],extraction="uploaded_metadata")))
        if v["issuer"]:
            issuer_id="issuer:"+v["issuer"]
            nodes[issuer_id]=dict(id=issuer_id,name=v["issuer"],type="organization",**meta)
            edges.append(dict(id="issuer:"+oid,source=issuer_id,target=oid,relation="declared_issuer",name="声明发布机构",status="reviewed" if v["state"]=="published" else "candidate",evidence=dict(version_id=oid,known_at=v["ingested_at"],extraction="uploaded_metadata")))
    if visible:
        marks=','.join('?' for _ in visible)
        for r in store.db.execute(f"SELECT * FROM knowledge_relation WHERE source_version_id IN ({marks}) AND target_version_id IN ({marks}) AND known_at<=?",[*visible,*visible,cutoff]):
            clause=get_clause(store,r["evidence_clause_id"],access,False,knowledge_at=cutoff)
            edges.append(dict(id=r["relation_id"],source=r["source_version_id"],target=r["target_version_id"],relation=r["relation"],name={"supersedes":"明确修订","revokes":"明确废止","conflicts_with":"待解决冲突","references":"引用"}[r["relation"]],status=r["review_status"],evidence=dict(citation=clause["citation"],known_at=r["known_at"],extraction="human_confirmed",actor=r["actor"],reason=r["reason"])))
    if object_id:
        _structured_graph(store,access,object_id,cutoff,nodes,edges)
    truncated=False
    if evidence_analysis:
        from .rag_evidence import append_graph
        truncated=append_graph(store,object_id,access,cutoff,nodes,edges)
    _rule_graph(store,access,visible,object_id,cutoff,nodes,edges)
    from .operating_graph import append_graph
    append_graph(store,access,visible,object_id,cutoff,nodes,edges,scope)
    if object_id:
        # Follow saved business references and actual citations, never fan out via a shared region or document.
        keep={object_id} if object_id in nodes else set()
        structural={"contains","has_version","declared_applicability","declared_market","declared_issuer"}
        for _ in range(80):
            extra={v for e in edges if e["relation"] not in structural and (e["source"] in keep or e["target"] in keep) for v in (e["source"],e["target"])}
            if extra<=keep:break
            keep.update(extra)
        for relation in ("contains","has_version"):
            keep.update(e["source"] for e in edges if e["relation"]==relation and e["target"] in keep)
        nodes={k:v for k,v in nodes.items() if k in keep}
        edges=[e for e in edges if e["source"] in nodes and e["target"] in nodes]
    if len(nodes)>500:
        truncated=True
        chosen=([object_id] if object_id in nodes else [])+[k for k in nodes if k!=object_id]
        nodes={k:nodes[k] for k in chosen[:500]}
        edges=[e for e in edges if e["source"] in nodes and e["target"] in nodes]
    return dict(nodes=list(nodes.values()),edges=edges,truncated=truncated,notice="文档关系由原件定位、人工确认或原生外键支持；推断未自动成为正式适用关系。图索引不替代原始业务事实。"+(" 当前图谱已达到五百个对象上限，请进一步选择具体分析或资料。" if truncated else ""))


def _structured_graph(store,access,oid,cutoff,nodes,edges):
    row=store.db.execute("SELECT * FROM ml_object WHERE object_id=? AND created_at<=?",(oid,cutoff)).fetchone()
    if not row:
        return
    queue=[row]
    seen=set()
    while queue and len(seen)<80:
        row=queue.pop(0)
        if row["object_id"] in seen:
            continue
        seen.add(row["object_id"])
        p=json.loads(row["payload_json"])
        scope=p.get("source_key","market:shandong")
        environment="synthetic" if p.get("source_mode")=="synthetic" or scope.endswith(":synthetic") else "research"
        if not allowed(dict(scope=scope,visibility="internal",environment=environment),access):
            continue
        from .learning import get_object
        name=p.get("name") or get_object(store,row["object_id"])["display_name"]
        nodes[row["object_id"]]=dict(id=row["object_id"],name=name,type=row["kind"],authority="confirmed_case" if "case" in row["kind"] else "enterprise",environment=environment,visibility="internal")
        refs={"parent_id":row["parent_id"],**{k:p.get(k) for k in ("model_id","dataset_id","prediction_id","record_id","observation_id","plan_id","settlement_id","feedback_id","source_revision_id","business_object_id")}}
        for role,reference in (p.get('price_records') or {}).items():
            if isinstance(reference,dict) and reference.get('record_id'):refs['price_'+role]=reference['record_id']
        if row['kind'] in {'prediction','model','dataset','business_plan','business_settlement','observation_match'} and row['source_hash']:
            from .data_flow import revision_id
            refs.setdefault('archived_input',revision_id(row['source_hash']))
        latest=store.db.execute("SELECT payload_json FROM ml_event WHERE subject_id=? AND created_at<=? ORDER BY rowid DESC LIMIT 1",(row["object_id"],cutoff)).fetchone()
        if latest:
            verification=json.loads(latest[0]).get("verification") or {}
            if verification.get("comparison_object_id"):refs["comparison_object_id"]=verification["comparison_object_id"]
        for relation,target in refs.items():
            if not target:
                continue
            other=store.db.execute("SELECT * FROM ml_object WHERE object_id=? AND created_at<=?",(target,cutoff)).fetchone()
            if not other:
                continue
            op=json.loads(other["payload_json"])
            other_scope=op.get("source_key","market:shandong")
            other_env="synthetic" if op.get("source_mode")=="synthetic" or other_scope.endswith(":synthetic") else "research"
            if not allowed(dict(scope=other_scope,visibility="internal",environment=other_env),access):
                continue
            queue.append(other)
            edges.append(dict(id=row["object_id"]+":"+relation,source=row["object_id"],target=target,relation=relation,name={"price_da":"绑定日前价格预测","price_rt":"绑定实时价格预测","price_spread":"绑定价差预测","model_id":"使用模型版本","dataset_id":"使用冻结数据集","archived_input":"引用归档数据版本","observation_id":"绑定观测版本","record_id":"绑定保存预测","settlement_id":"绑定核算结果","comparison_object_id":"效果验证对照"}.get(relation,"引用业务证据"),status="native_foreign_key" if relation=="parent_id" else "saved_reference",evidence=dict(object_id=row["object_id"],known_at=row["created_at"],extraction="sqlite_authoritative_fact")))
    allowed_nodes=set(nodes)
    edges[:]=[e for e in edges if e["source"] in allowed_nodes and e["target"] in allowed_nodes]


def _rule_graph(store,access,versions,object_id,cutoff,nodes,edges):
    if not store.db.execute("SELECT 1 FROM sqlite_master WHERE name='agent_rule'").fetchone():
        return
    rules=list(store.db.execute("SELECT * FROM agent_rule WHERE created_at<=? ORDER BY rowid DESC LIMIT 100",(cutoff,)))
    for rule in rules:
        if rule["policy_version_id"] not in versions and not (object_id and store.db.execute("SELECT 1 FROM agent_rule_run WHERE rule_id=? AND business_object_id=? AND created_at<=?",(rule["rule_id"],object_id,cutoff)).fetchone()):
            continue
        try:
            clause=get_clause(store,rule["clause_id"],access,False,knowledge_at=cutoff)
        except (PermissionError,ValueError):
            continue
        meta={k:clause[k] for k in ("authority","environment","visibility")}
        rule_environment="production" if rule["usage"]=="production" else "synthetic" if rule["usage"]=="synthetic_only" else "research"
        if not allowed(dict(scope=clause["scope"],visibility="internal",environment=rule_environment),access):
            continue
        # Rules cannot make otherwise private business receipts visible.
        nodes.setdefault(clause["id"],dict(id=clause["id"],name=clause["heading"],type="clause",**meta))
        row=store.db.execute("SELECT state FROM agent_rule_event WHERE rule_id=? AND created_at<=? ORDER BY rowid DESC LIMIT 1",(rule["rule_id"],cutoff)).fetchone()
        nodes[rule["rule_id"]]=dict(id=rule["rule_id"],name=rule["name"]+f" · 第{rule['version']}版",type="rule",state=row[0] if row else "draft",authority="enterprise",environment=rule_environment,visibility="internal")
        edges.append(dict(id="rule-policy:"+rule["rule_id"],source=rule["rule_id"],target=clause["id"],relation="based_on_clause",name="规则依据条款",status="native_foreign_key",evidence=dict(citation=clause["citation"],known_at=rule["created_at"],extraction="sqlite_authoritative_foreign_key")))
        if "internal" not in access.visibilities or "research" not in access.environments:
            continue
        for run in store.db.execute("SELECT * FROM agent_rule_run WHERE rule_id=? AND created_at<=? ORDER BY rowid DESC LIMIT 20",(rule["rule_id"],cutoff)):
            run_environment="production" if run["source_mode"]=="production" else "synthetic" if run["source_mode"]=="synthetic" else "research"
            if not allowed(dict(scope=clause["scope"],visibility="internal",environment=run_environment),access):
                continue
            if run["business_object_id"]:
                _structured_graph(store,access,run["business_object_id"],cutoff,nodes,edges)
                if run["business_object_id"] not in nodes:
                    continue
            nodes[run["run_id"]]=dict(id=run["run_id"],name="已保存规则核算",type="rule_calculation",state=run["state"],authority="enterprise",environment=run_environment,visibility="internal")
            edges.append(dict(id="calculation-rule:"+run["run_id"],source=run["run_id"],target=rule["rule_id"],relation="uses_rule",name="使用固定规则",status="native_foreign_key",evidence=dict(run_id=run["run_id"],known_at=run["created_at"],extraction="sqlite_authoritative_foreign_key")))
            if run["business_object_id"]:
                edges.append(dict(id="calculation-object:"+run["run_id"],source=run["run_id"],target=run["business_object_id"],relation="uses_business_object",name="固定业务对象",status="native_foreign_key",evidence=dict(run_id=run["run_id"],known_at=run["created_at"],extraction="sqlite_authoritative_foreign_key")))
