"""Project committed changes into replayable, scoped balance receipts."""
from datetime import datetime,timezone,timedelta
import json
from .energy_store import opened,encoded,digest
from .energy_trade_scope import one,context,event,balance


def enqueue(c,scope,ev,result):
    c.execute("INSERT INTO energy_trade_dispatch VALUES(?,?,'balances',?,?)",
              (ev,scope,scope,digest(result)))


def claim(path,scope,access):
    with opened(path,write=True) as c:
        context(c,scope,access,'project')
        row=c.execute("""SELECT d.* FROM energy_trade_dispatch d WHERE scope_id=? AND purpose='balances'
            AND NOT EXISTS(SELECT 1 FROM energy_trade_receipt a WHERE a.event_id=d.event_id AND a.target_key=d.target_key)
            ORDER BY d.event_id LIMIT 1""",(scope,)).fetchone()
        if not row:return None
        ev=row['event_id']
        prev=c.execute("""SELECT t.attempt,t.state,a.at FROM energy_trade_task_event t JOIN energy_action a
            ON t.receipt_event_id=a.id WHERE t.event_id=? AND t.target_key=? ORDER BY t.receipt_event_id DESC LIMIT 1""",
            (ev,scope)).fetchone()
        if prev and prev['state']=='claimed' and datetime.fromisoformat(prev['at'])+timedelta(minutes=2)>datetime.now(timezone.utc):
            return None
        attempt=prev['attempt']+1 if prev else 1
        token=event(c,access.principal,'claim',scope,dict(event=ev,attempt=attempt))
        c.execute("INSERT INTO energy_trade_task_event VALUES(?,'balances',?,?,'claimed',?)",(ev,scope,attempt,token))
        return dict(scope=scope,event=ev,token=token,attempt=attempt)


def cancel(path,ticket,access,reason):
    """Release just this attempt. The committed event remains available for recovery."""
    if not isinstance(reason,str) or not reason.strip():
        raise ValueError('请说明取消本次处理的原因')
    scope,ev=ticket['scope'],ticket['event']
    with opened(path,write=True) as c:
        context(c,scope,access,'project')
        latest=one(c,"""SELECT t.*,a.actor FROM energy_trade_task_event t JOIN energy_action a
            ON a.id=t.receipt_event_id WHERE t.event_id=? AND t.target_key=?
            ORDER BY t.receipt_event_id DESC LIMIT 1""",ev,scope)
        if latest['state']!='claimed' or latest['actor']!=access.principal or latest['receipt_event_id']!=ticket['token']:
            raise PermissionError('本次任务已结束或已被接管')
        token=event(c,access.principal,'cancel_projection',scope,dict(event=ev,reason=reason.strip()))
        c.execute("INSERT INTO energy_trade_task_event VALUES(?,'balances',?,?,'cancelled',?)",
                  (ev,scope,latest['attempt'],token))


def finish(path,ticket,access):
    scope,ev=ticket['scope'],ticket['event']
    with opened(path,write=True) as c:
        context(c,scope,access,'project')
        latest=one(c,"""SELECT t.*,a.actor,a.at FROM energy_trade_task_event t JOIN energy_action a
            ON a.id=t.receipt_event_id WHERE t.event_id=? AND t.target_key=? AND t.state='claimed'
            ORDER BY t.attempt DESC LIMIT 1""",ev,scope)
        if latest['actor']!=access.principal or latest['receipt_event_id']!=ticket['token']:
            raise PermissionError('处理任务已被接管')
        old=c.execute('SELECT receipt_json FROM energy_trade_receipt WHERE event_id=? AND target_key=?',(ev,scope)).fetchone()
        if old:return json.loads(old[0])
        if c.execute("""SELECT 1 FROM energy_trade_task_event WHERE event_id=? AND target_key=?
                AND attempt=? AND state='cancelled'""",(ev,scope,latest['attempt'])).fetchone():
            raise ValueError('本次任务已取消')
        if datetime.fromisoformat(latest['at'])+timedelta(minutes=2)<=datetime.now(timezone.utc):
            raise ValueError('处理超时，请重新领取')
        pools=c.execute("""SELECT DISTINCT p.id FROM energy_trade_pool p JOIN energy_trade_limit_rev r ON r.pool_id=p.id
            WHERE p.scope_id=? AND r.event_id<=? ORDER BY p.id""",(scope,ev))
        receipt={p[0]:balance(c,scope,p[0],ev) for p in pools}
        token=event(c,access.principal,'projected',scope,dict(event=ev,hash=digest(receipt)))
        c.execute("INSERT INTO energy_trade_receipt VALUES(?,'balances',?,?,?)",(ev,scope,encoded(receipt),token))
        c.execute("INSERT INTO energy_trade_task_event VALUES(?,'balances',?,?,'done',?)",(ev,scope,latest['attempt'],token))
        return receipt
