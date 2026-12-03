"""Explicit business time and append-only workflow metadata over the existing foundation."""
from dataclasses import dataclass
from datetime import date,datetime,timedelta,timezone
from contextlib import closing
import hashlib,sqlite3
from . import foundation_engine as engine

@dataclass(frozen=True)
class BusinessScope:
    day:str
    cutoff_at:str
    knowledge_mode:str='as_known'
    knowledge_at:str|None=None

    def __post_init__(self):
        date.fromisoformat(self.day)
        value=datetime.fromisoformat(self.cutoff_at.replace('Z','+00:00'))
        if value.tzinfo is None:raise ValueError('信息截止必须包含时区')
        value=value.astimezone(engine.TZ)
        if value.second or value.microsecond or value.minute%15:raise ValueError('信息截止须为15分钟边界')
        if self.knowledge_mode not in {'as_known','retrospective_learning'}:raise ValueError('经验使用方式无效')
        object.__setattr__(self,'cutoff_at',value.isoformat())
        if self.knowledge_mode=='as_known':known=value
        else:
            known=datetime.fromisoformat((self.knowledge_at or engine.now()).replace('Z','+00:00'))
            if known.tzinfo is None or known>datetime.now(timezone.utc):raise ValueError('回顾研究知识截止不能超过实际当前时间')
        object.__setattr__(self,'knowledge_at',known.astimezone(timezone.utc).isoformat(timespec='microseconds').replace('+00:00','Z'))

    @property
    def observed_until(self):
        return (datetime.fromisoformat(self.cutoff_at)-timedelta(hours=1)).isoformat()

    @property
    def knowledge_cutoff(self):
        return self.knowledge_at

def migrate(c):
    """Validate existing migrations, append v3/v4 once; never change prior SQL or data."""
    original=c.execute('SELECT checksum FROM foundation_migration WHERE version=1').fetchone()
    if not original or original[0]!=hashlib.sha256(engine.schema().encode()).hexdigest():raise ValueError('原始业务迁移校验不一致')
    engine.migrate_guards(c)
    for version,name in [(3,'003_product_api.sql'),(4,'004_scoped_workflow.sql'),(5,'005_historical_backcasts.sql')]:
        source=(engine.BASE/name).read_text(encoding='utf-8');checksum=hashlib.sha256(source.encode()).hexdigest()
        c.execute('BEGIN IMMEDIATE')
        previous=c.execute('SELECT checksum FROM foundation_migration WHERE version=?',(version,)).fetchone()
        if previous:
            c.rollback()
            if previous[0]!=checksum:raise ValueError('业务迁移校验不一致')
            continue
        sql=source
        if version>=4:
            tables=[line.split()[2].split('(')[0] for line in source.splitlines() if line.startswith('CREATE TABLE ')]
            for name in tables:
                for op in ('UPDATE','DELETE'):
                    sql+=f"\nCREATE TRIGGER {name}_no_{op.lower()} BEFORE {op} ON {name} BEGIN SELECT RAISE(ABORT,'append-only {name}'); END;"
        try:
            statement=''
            for line in sql.splitlines(True):
                statement+=line
                if sqlite3.complete_statement(statement):c.execute(statement);statement=''
            if statement.strip():raise ValueError('业务迁移语句不完整')
            c.execute('INSERT INTO foundation_migration VALUES(?,?,?)',(version,checksum,engine.now()));c.commit()
        except BaseException:c.rollback();raise

def ensure(scope,c,bid):
    if not c.execute('SELECT 1 FROM standard_interval WHERE batch_id=? AND trading_date=?',(bid,scope.day)).fetchone():raise ValueError('目标业务日期不在当前来源内')
    key='scope_'+engine.digest([bid,scope.day,scope.cutoff_at,scope.knowledge_mode,scope.knowledge_at])[:28]
    # Knowledge actually available at a retrospective creation is frozen on first use.
    c.execute('INSERT OR IGNORE INTO workflow_scope VALUES(?,?,?,?,?,?,?)',(key,bid,scope.day,scope.cutoff_at,scope.knowledge_mode,scope.knowledge_cutoff,engine.now()))
    return key

def read(c,sid):
    row=c.execute('SELECT * FROM workflow_scope WHERE id=?',(sid,)).fetchone()
    if not row:raise ValueError('所选业务范围不存在')
    return dict(row)

def source_name(c,bid):
    ordinal=c.execute("SELECT count(*) FROM processing_batch b JOIN simulation_source s ON s.source_version_id=b.source_version_id WHERE s.site_id='public-data-plant' AND s.protocol='existing_public21' AND b.rowid<=(SELECT rowid FROM processing_batch WHERE id=?)",(bid,)).fetchone()[0]
    return '数据第'+str(ordinal)+'版'

def existing(c,bid,scope):
    return c.execute('SELECT * FROM workflow_scope WHERE batch_id=? AND target_date=? AND information_cutoff=? AND knowledge_mode=? ORDER BY rowid DESC LIMIT 1',(bid,scope.day,scope.cutoff_at,scope.knowledge_mode)).fetchone()

def initialize():
    if not engine.DB.is_file():return False
    with closing(engine.connect(engine.DB)) as c:migrate(c)
    return True
