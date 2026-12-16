"""Controlled transfers within one approved contract, requiring both unit grants."""
from .energy_store import ident,digest
from .energy_trade_scope import context,balance,one,scaled,reason


def transfer(c,src,access,body,ev=None):
    dst=context(c,body['to_scope'],access,'transfer')
    if (src['book_id']!=dst['book_id'] or src['unit_id']==dst['unit_id']
            or any(src[x]!=dst[x] for x in ('day','product','node','clock_us'))):
        raise ValueError('须选择同账簿、品种、节点、日期及进度的另一个交易单元')
    source=body['pool']
    pool=one(c,'SELECT * FROM energy_trade_pool WHERE scope_id=? AND id=?',src['id'],source)
    if pool['resource_kind']=='financial':
        raise ValueError('差价合同不分配实物权益')
    original=balance(c,src['id'],source)
    qty=scaled(body['quantity_mwh'])
    if not qty or qty>original['available_wh']:
        raise ValueError('可转出额度不足')
    target=c.execute('SELECT id FROM energy_trade_pool WHERE doc_id=? AND scope_id=?',
                     (pool['doc_id'],dst['id'])).fetchone()
    old=balance(c,dst['id'],target[0]) if target else None
    if old and old['doc_rev_id']!=original['doc_rev_id']:
        raise ValueError('两个单元的合同版本不一致')
    reversal=body.get('reversal_of')
    if reversal is not None:
        one(c,"""SELECT id FROM energy_trade_transfer t WHERE id=? AND from_pool=? AND to_pool=?
            AND quantity_wh=? AND reversal_of IS NULL AND NOT EXISTS
            (SELECT 1 FROM energy_trade_transfer u WHERE u.reversal_of=t.id)""",
            reversal,target[0] if target else None,source,qty)
    preview=dict(transfer_wh=qty,from_available_wh=original['available_wh']-qty,
                 to_available_wh=(old['available_wh'] if old else 0)+qty,
                 token=digest([source,dst['id'],original,old,qty,reversal]))
    if ev is None:
        return preview
    if body.get('confirmed') is not True or body.get('token')!=preview['token']:
        raise ValueError('调拨余额已变化，请核对最新试算')
    reason(body)
    to=target[0] if target else ident('pool')
    if not target:
        c.execute('INSERT INTO energy_trade_pool VALUES(?,?,?,?,?)',
                  (to,dst['id'],pool['doc_id'],pool['resource_kind'],dst['unit_id']))
        c.execute('INSERT INTO energy_trade_limit_rev VALUES(?,?,?,?,?,?,0,?)',
                  (ident('limit'),to,original['rev'],original['doc_rev_id'],original['start_us'],original['end_us'],ev))
    tid=ident('transfer')
    c.execute('INSERT INTO energy_trade_transfer VALUES(?,?,?,?,?,?)',(tid,source,to,qty,reversal,ev))
    return dict(**preview,transfer=tid,to_pool=to)
