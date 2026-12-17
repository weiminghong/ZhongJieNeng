"""Keep per-effect evidence separate from the public forecast report."""
import json
from .energy_store import encoded
from .energy_trade_scope import context,micros


def projection(c,ctx,boundary,end_us):
    rows=c.execute("""SELECT e.*,p.resource_kind,t.start_us,t.end_us
        FROM energy_trade_effect e JOIN energy_trade_slot t ON t.id=e.slot_id
        JOIN energy_trade_pool p ON p.id=e.pool_id WHERE t.scope_id=? AND t.end_us<=?
        AND e.event_id<=? AND NOT EXISTS (SELECT 1 FROM energy_trade_effect n WHERE n.prev_id=e.id
        AND n.event_id<=?) ORDER BY t.start_us,e.id""",(ctx['id'],end_us,boundary,boundary))
    items=[]
    for row in rows:
        entry=dict(row)
        entry['fulfilled_wh']=c.execute("""SELECT coalesce(sum(delta_wh),0) FROM energy_trade_movement
            WHERE effect_id=? AND account='fulfilled' AND event_id<=?""",(row['id'],boundary)).fetchone()[0]
        entry['allocations']=[dict(a) for a in c.execute("""SELECT * FROM energy_trade_allocation
            WHERE effect_id=? AND event_id<=? ORDER BY event_id""",(row['id'],boundary))]
        entry['calculations']=[]
        for calc in c.execute("""SELECT * FROM energy_trade_calc WHERE slot_id=? AND scope_id=?
            AND event_id<=? ORDER BY event_id""",(row['slot_id'],ctx['id'],boundary)):
            if not any(x['effect_id']==row['id'] for x in json.loads(calc['inputs_json'])['allocations']):
                continue
            status=c.execute("""SELECT state FROM energy_trade_issue_event WHERE calc_id=? AND event_id<=?
                ORDER BY rev DESC LIMIT 1""",(calc['id'],boundary)).fetchone()
            paid=c.execute("""SELECT coalesce(sum(a.amount_minor),0) FROM energy_trade_line_link a
                JOIN energy_trade_doc_line l ON l.id=a.bill_id JOIN energy_trade_doc_rev r ON r.id=l.doc_rev_id
                JOIN energy_trade_doc_line b ON b.id=? JOIN energy_trade_doc_rev v ON v.id=b.doc_rev_id
                WHERE v.doc_id=r.doc_id AND b.line_no=l.line_no AND a.event_id<=?""",(calc['bill_line'],boundary)).fetchone()[0]
            bill=c.execute("""SELECT r.doc_id,l.line_no,l.amount_minor,r.rev,
                EXISTS(SELECT 1 FROM energy_trade_doc_rev newer JOIN energy_trade_doc_status z
                ON newer.id=z.doc_rev_id WHERE newer.doc_id=r.doc_id AND newer.rev>r.rev
                AND z.state='approved' AND z.event_id<=?) replaced
                FROM energy_trade_doc_line l JOIN energy_trade_doc_rev r ON r.id=l.doc_rev_id
                WHERE l.id=?""",(boundary,calc['bill_line'])).fetchone()
            data=json.loads(calc['inputs_json'])
            entry['calculations'].append(dict(document=bill['doc_id'],line=bill['line_no'],rev=bill['rev'],
                current=not bill['replaced'],event=calc['event_id'],bill_minor=bill['amount_minor'],
                traded_wh=sum(o['quantity_wh'] for o in data['orders']),spot_wh=data['spot_wh'],
                id=calc['id'],amount_minor=calc['amount_minor'],
                difference_minor=calc['difference_minor'],issue=status[0] if status else None,paid_minor=paid))
        items.append(entry)
    return items


def attach(c,rid,scope,boundary,access):
    if not scope.get('simulation_id') or not boundary:
        return
    for sid, in c.execute("""SELECT DISTINCT e.scope_id FROM energy_trade_evidence_set e
        JOIN energy_trade_evidence_run v ON v.set_id=e.id JOIN energy_run r ON r.id=v.run_id
        WHERE r.source_id=? AND json_extract(r.input_json,'$.session_id')=? AND e.event_id<=?""",
        (scope['source_id'],scope['simulation_id'],boundary)):
        try:
            ctx=context(c,sid,access)
        except PermissionError:
            continue
        end=micros(scope['observed_until'])
        limit=c.execute("""SELECT min(event_id) FROM energy_trade_scope_event
            WHERE scope_id=? AND clock_us>? AND event_id<=?""",(sid,end,boundary)).fetchone()[0]
        cut=limit-1 if limit is not None else boundary
        for item in projection(c,ctx,cut,end):
            c.execute('INSERT INTO energy_trade_report_link VALUES(?,?,?,?)',
                      (rid,item['id'],cut,encoded(dict(item,source_mode=ctx['environment']))))


def read(c,scope,access,rid):
    context(c,scope,access)
    rows=c.execute("""SELECT l.evidence_json FROM energy_trade_report_link l
        JOIN energy_trade_effect e ON e.id=l.effect_id JOIN energy_trade_slot t ON t.id=e.slot_id
        WHERE t.scope_id=? AND l.report_id=? ORDER BY t.start_us,e.id""",(scope,rid))
    items=[json.loads(r[0]) for r in rows]
    calculations={x['id']:x for i in items for x in i['calculations']}
    return dict(items=items,adopted_hours=len({i['start_us'] for i in items if i['adoption_id']}),
                calculations=list(calculations.values()))
