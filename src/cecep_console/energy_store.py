"""Append-only CAISO research entities; no reads from the retired study stores."""
from contextlib import contextmanager, closing
from datetime import datetime, timezone
from pathlib import Path
import hashlib
import json
import os
import sqlite3
from uuid import uuid4

BASE = Path(__file__).with_name("energy_sql")


def now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value):
    return hashlib.sha256(encoded(value).encode()).hexdigest()


def ident(kind):
    return kind + "_" + uuid4().hex


def location():
    return Path(os.environ.get("CECEP_ENERGY_DB_PATH", str(Path(__file__).resolve().parents[2] / "runtime/data/energy.sqlite3"))).resolve()


def connect(path=None, readonly=False):
    p = Path(path or location()).resolve()
    if readonly and not p.is_file():
        raise ValueError("新版研究资料库正在准备，请稍后查看")
    if not readonly:
        p.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(p.as_uri() + ("?mode=ro" if readonly else "?mode=rwc"), uri=True, timeout=45)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    c.execute("PRAGMA busy_timeout=45000")
    return c


def check_migration_sequence(versions, recorded, exists, name):
    if not versions or (exists and not recorded):
        raise ValueError(f'{name}迁移缺少第1版，请核对完整发布包')
    for series in (versions,sorted(recorded)):
        for expected,actual in enumerate(series,1):
            if actual!=expected:
                raise ValueError(f'{name}迁移缺号或重复，预期第{expected}版，实际第{actual}版')
    if len(recorded)>len(versions):
        raise ValueError(f'{name}存在未知版本，第{len(versions)+1}版未在发布包中')


def initialize(path=None):
    with closing(connect(path)) as c:
        exists = c.execute("SELECT 1 FROM sqlite_master WHERE name='energy_migration'").fetchone()
        if exists:
            recorded = {r["version"]: r["checksum"] for r in c.execute("SELECT * FROM energy_migration")}
        else:
            recorded = {}
        files = sorted(BASE.glob("[0-9]*_*.sql"))
        versions = [int(f.name.split("_",1)[0]) for f in files]
        check_migration_sequence(versions, recorded, exists, '交易资料')
        for file in files:
            version = int(file.name.split("_", 1)[0])
            sql = file.read_text(encoding="utf-8")
            checksum = hashlib.sha256(sql.encode()).hexdigest()
            if version in recorded:
                if recorded[version] != checksum:
                    raise ValueError(f"新版资料结构与已保存版本不一致，请核对第{version}版")
                continue
            c.executescript("BEGIN IMMEDIATE;\n" + sql + "\nINSERT INTO energy_migration VALUES(" + str(version) + ",'" + checksum + "');\nCOMMIT;")


@contextmanager
def opened(path=None, write=False):
    c = connect(path, readonly=not write)
    try:
        if write:
            c.execute("BEGIN IMMEDIATE")
        yield c
        if write:
            c.commit()
    except BaseException:
        if write:
            c.rollback()
        raise
    finally:
        c.close()


def action(c, actor, kind, object_id, detail):
    if not actor or not str(actor).strip():
        raise ValueError("操作须关联已登录身份")
    c.execute("INSERT INTO energy_action(at,actor,kind,object_id,detail) VALUES(?,?,?,?,?)",
              (now(), actor, kind, object_id, encoded(detail)))


def source(c, source_id=None):
    row = c.execute("SELECT * FROM energy_source WHERE id=?", (source_id,)).fetchone() if source_id is not None else c.execute("SELECT * FROM energy_source ORDER BY rowid DESC LIMIT 1").fetchone()
    if not row:
        raise ValueError("尚未导入经过核验的CAISO原型资料")
    result = dict(row)
    result["metadata"] = json.loads(result.pop("meta"))
    return result


def command_result(c, key, actor, payload):
    if not key or len(key) > 160:
        raise ValueError("操作标记无效，请重新发起操作")
    row = c.execute("SELECT * FROM energy_request WHERE key=?", (key,)).fetchone()
    if not row:
        return None
    if row["actor"] != actor or row["payload_hash"] != digest(payload):
        raise ValueError("此操作标记已用于其他内容，请核对当前对象")
    return json.loads(row["result_json"])


def remember(c, key, actor, payload, result):
    c.execute("INSERT INTO energy_request VALUES(?,?,?,?)", (key, actor, digest(payload), encoded(result)))
