"""Fixed trading scope and append-only commands. Enterprise books remain closed."""
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, localcontext
import json
import re

from .energy_store import opened, action, command_result, remember, ident, digest, encoded
from .energy_contracts import instant
from .knowledge_core import require_role


def micros(value):
    delta = datetime.fromisoformat(instant(value)) - datetime(1970,1,1,tzinfo=timezone.utc)
    return (delta.days*86400 + delta.seconds)*1000000 + delta.microseconds


def scaled(value, places=6, signed=False):
    if not isinstance(value,str) or not re.fullmatch(r'-?[0-9]{1,19}(?:\.[0-9]{1,12})?',value):
        raise ValueError('请按明确单位提供十进制数值')
    try:
        with localcontext() as ctx:
            ctx.prec=40
            number = Decimal(value).scaleb(places)
        if number != number.to_integral_value() or abs(number)>2**63-1 or (not signed and number<0):
            raise ValueError('数量或精度超出允许范围')
        return int(number)
    except InvalidOperation:
        raise ValueError('请核对数值精度') from None


def one(c, query, *args):
    row = c.execute(query, args).fetchone()
    if not row:
        raise ValueError('所选记录不存在或已超出当前办理范围')
    return dict(row)


def event(c, actor, kind, oid, data):
    action(c,actor,'trade_'+kind+'_v1',oid,data)
    return c.execute('SELECT last_insert_rowid()').fetchone()[0]


def context(c, scope, access, permission='read'):
    require_role(access,'reader' if permission=='read' else 'editor')
    if permission in ('review','adopt','verify','close','opening','carry') and 'reviewer' not in access.roles:
        raise PermissionError('需要独立复核权限')
    row = one(c,'''SELECT s.*,u.book_id,b.environment,b.source_id,e.state,e.clock_us
        FROM energy_trade_scope s JOIN energy_trade_unit u ON u.id=s.unit_id
        JOIN energy_trade_book b ON b.id=u.book_id JOIN energy_trade_scope_event e ON e.scope_id=s.id
        WHERE s.id=? ORDER BY e.event_id DESC LIMIT 1''',scope)
    if (not access.verified or 'internal' not in access.visibilities or 'research' not in access.environments
            or not {row['source_id'],'energy_project','*'}.intersection(access.scopes)):
        raise PermissionError('当前身份无权使用该来源')
    for grant in {'read',permission}:
        allowed = c.execute('''SELECT allowed FROM energy_trade_grant_event WHERE scope_id=?
            AND principal=? AND permission=? ORDER BY event_id DESC LIMIT 1''',(scope,access.principal,grant)).fetchone()
        if not allowed or not allowed[0]:
            raise PermissionError('当前交易单元未授予该操作权限')
    if row['environment']!='synthetic':
        raise PermissionError('当前仅开放隔离演练账簿')
    if permission!='read' and row['state']!='active':
        raise PermissionError('此范围暂未开放经营写入')
    return dict(row,principal=access.principal)


def create_exercise(c,bundle,scenario,grants):
    """For controlled isolated rehearsal setup only. No HTTP registration route."""
    b=one(c,'SELECT * FROM energy_bundle WHERE id=?',bundle)
    if b['mode']!='reconstruction' or not scenario.strip():
        raise ValueError('演练必须绑定重建资料和独立场景')
    book,unit,scope,es=[ident(k) for k in ('book','unit','scope','evidence')]
    ev=event(c,'system:exercise','setup',scope,dict(source_mode='synthetic',bundle=bundle))
    c.execute("INSERT INTO energy_trade_book VALUES(?,?,'synthetic',?,'exercise','CAISO NP15',?)",
              (book,b['source_id'],scenario,ev))
    c.execute("INSERT INTO energy_trade_unit VALUES(?,?,'exercise')",(unit,book))
    c.execute("INSERT INTO energy_trade_scope VALUES(?,?,'electricity','NP15',?)",(scope,unit,b['day']))
    cutoff=micros(b['cutoff_at'])
    c.execute("INSERT INTO energy_trade_scope_event VALUES(?,'active',?,?)",(scope,cutoff,ev))
    for principal,permissions in grants.items():
        c.executemany('INSERT INTO energy_trade_grant_event VALUES(?,?,?,1,?)',
                      [(scope,principal,p,ev) for p in set(permissions)])
    rows=list(c.execute('''SELECT m.module,r.id,p.start_at,p.end_at,r.input_hash FROM energy_bundle_module m
        JOIN energy_run r ON r.id=m.run_id JOIN energy_prediction p ON p.run_id=r.id
        WHERE m.bundle_id=? AND m.state='succeeded' AND r.source_id=? AND r.day=? AND r.origin='inference'
        ORDER BY p.start_at,m.module''',(bundle,b['source_id'],b['day'])))
    if not rows:
        raise ValueError('没有可追溯的预测依据')
    c.execute('INSERT INTO energy_trade_evidence_set VALUES(?,?,?,?,?,?)',
              (es,scope,bundle,cutoff,digest([tuple(r) for r in rows]),ev))
    slots={}
    for role,run,start,end,_ in rows:
        if start not in slots:
            slots[start]=ident('slot')
            c.execute('INSERT INTO energy_trade_slot VALUES(?,?,?,?)',(slots[start],scope,micros(start),micros(end)))
        c.execute('INSERT INTO energy_trade_evidence_run VALUES(?,?,?,?,?)',(es,slots[start],role,run,start))
    return scope,slots


def advance_exercise(c,scope,access,business_at):
    """Advance only an isolated rehearsal, never accept a clock from a trading command."""
    from .energy_trade_decisions import expire
    ctx=context(c,scope,access,'advance')
    now=micros(business_at)
    if now<=ctx['clock_us']:
        raise ValueError('演练时钟只能向前推进')
    ev=event(c,access.principal,'advance',scope,dict(clock=now))
    c.execute("INSERT INTO energy_trade_scope_event VALUES(?,'active',?,?)",(scope,now,ev))
    expire(c,dict(ctx,clock_us=now),access.principal,ev)


def perform(path,scope,access,key,operation,body):
    from .energy_trade_decisions import COMMANDS, expire
    from .energy_trade_execution import EXECUTION
    from .energy_trade_transfer import transfer
    from .energy_trade_dispatch import enqueue
    from .energy_trade_replay import carry
    handler={**COMMANDS,**EXECUTION,'carry':carry,'transfer':lambda c,ctx,actor,ev,b:transfer(c,ctx,access,b,ev)}.get(operation)
    if not handler or not isinstance(body,dict):
        raise ValueError('请选择有效操作')
    actor=access.principal
    payload=dict(operation='trade.'+operation,scope=scope,body=body)
    with opened(path,write=True) as c:
        ctx=context(c,scope,access,operation)
        if operation=='transfer':
            context(c,body['to_scope'],access,'transfer')
        prior=command_result(c,key,actor,payload)
        if prior is not None:
            return prior
        ev=event(c,actor,operation,scope,{'request':digest(payload),'source_mode':ctx['environment']})
        expire(c,ctx,actor,ev)
        result=handler(c,ctx,actor,ev,body)
        if operation in ('verify','submit','review','withdraw','draft','adopt','allocate','opening','transfer'):
            enqueue(c,scope,ev,result)
            if operation=='transfer':
                enqueue(c,body['to_scope'],ev,result)
        remember(c,key,actor,payload,result)
        return result


def guard_legacy(c,pid):
    if c.execute("SELECT 1 FROM sqlite_master WHERE name='energy_trade_edition'").fetchone() and c.execute(
            'SELECT 1 FROM energy_trade_edition WHERE plan_id=?',(pid,)).fetchone():
        raise ValueError('本方案已按交易单元分组编制，请按所选组送审及确认采用')


def reason(body):
    value=body.get('reason')
    if not isinstance(value,str) or not value.strip() or len(value)>2000:
        raise ValueError('请填写本次办理理由')
    return value.strip()


def balance(c,scope,pool,boundary=2**63-1):
    limit=one(c,'''SELECT r.*,p.resource_kind FROM energy_trade_limit_rev r
        JOIN energy_trade_pool p ON p.id=r.pool_id WHERE p.scope_id=? AND p.id=? AND r.event_id<=?
        ORDER BY r.rev DESC LIMIT 1''',scope,pool,boundary)
    totals=dict(reserved=0,committed=0,fulfilled=0,disputed=0)
    totals.update(c.execute('''SELECT account,sum(delta_wh) FROM energy_trade_movement
        WHERE pool_id=? AND event_id<=? GROUP BY account''',(pool,boundary)))
    if min(totals.values())<0:
        raise ValueError('额度账目未对平，暂停办理')
    net=c.execute("""SELECT coalesce(sum(CASE WHEN to_pool=? THEN quantity_wh ELSE -quantity_wh END),0)
        FROM energy_trade_transfer WHERE (from_pool=? OR to_pool=?) AND event_id<=?""",(pool,pool,pool,boundary)).fetchone()[0]
    return dict(**limit,**totals,transfer_wh=net,available_wh=limit['cap_wh']+net-sum(totals.values()))


def move(c,pool,account,amount,ev,*,hold=None,effect=None,proof=None):
    if amount:
        c.execute('INSERT INTO energy_trade_movement VALUES(?,?,?,?,?,?,?,?)',
                  (ident('movement'),pool,account,amount,hold,effect,proof,ev))
