"""Restricted rehearsal views. No book creation, clock control or market submission over HTTP."""
from datetime import datetime,timezone,timedelta
from decimal import Decimal
import csv
import io
import json

from fastapi import Request,Response
from .energy_store import digest,opened
from .energy_trade_scope import context,one,perform,balance
from .energy_trade_decisions import lines,latest,current,preview,participated
from .energy_trade_reports import read


def stamp(us):
    return (datetime(1970,1,1,tzinfo=timezone.utc)+timedelta(microseconds=us)).strftime('%Y-%m-%d %H:%M')


def quantity(wh):
    return format(Decimal(wh).scaleb(-6).normalize(),'f')


def allowed(c,scope,access,op):
    try:context(c,scope,access,op)
    except PermissionError:return False
    return True


def active_schedule(c,sid,pid):
    """Count confirmed lines across editions. A replaced line never contributes twice."""
    rows=c.execute("""SELECT t.start_us, p.resource_kind, e.quantity_wh, o.quantity_wh offer, d.rev
        FROM energy_trade_effect e JOIN energy_trade_slot t ON t.id=e.slot_id
        JOIN energy_trade_pool p ON p.id=e.pool_id
        JOIN energy_trade_adoption a ON a.id=e.adoption_id
        JOIN energy_trade_submission s ON s.id=a.submission_id
        JOIN energy_trade_edition d ON d.id=s.edition_id
        LEFT JOIN energy_trade_offer o ON o.line_id=e.line_id
        WHERE t.scope_id=? AND d.plan_id=? AND NOT EXISTS
        (SELECT 1 FROM energy_trade_effect newer WHERE newer.prev_id=e.id)
        ORDER BY t.start_us,d.rev""",(sid,pid))
    by_hour={}
    for row in rows:
        hour=stamp(row['start_us'])
        entry=by_hour.setdefault(hour,dict(start=hour,physical=0,financial=0,green=0,offer=None,versions=[]))
        entry[row['resource_kind']]+=row['quantity_wh']
        if row['offer'] is not None:
            entry['offer']=(entry['offer'] or 0)+row['offer']
        if row['rev'] not in entry['versions']:entry['versions'].append(row['rev'])
    return [dict(x,**{k:quantity(x[k]) if x[k] is not None else None for k in
                      ('physical','financial','green','offer')}) for x in by_hour.values()]


def workspace(c,pid,access):
    edition=latest(c,pid)
    if not edition:return None
    sid=one(c,'SELECT scope_id FROM energy_trade_evidence_set WHERE id=?',edition['set_id'])['scope_id']
    if not allowed(c,sid,access,'read'):
        return dict(restricted=True)
    ctx=context(c,sid,access)
    from .energy_trade_assessment import assess,saved
    from .energy_workflow import plan_detail
    plan=plan_detail(c,pid)
    groups=[]
    for gid, in c.execute("SELECT group_id FROM energy_trade_group_link WHERE edition_id=? ORDER BY rowid",(edition['id'],)):
        review=c.execute("""SELECT s.id,s.submission_id,r.state,r.reason,r.rev,a.submitted_by,a.edition_id
            FROM energy_trade_sub_group s JOIN energy_trade_review_event r ON s.id=r.sub_group_id
            JOIN energy_trade_submission a ON a.id=s.submission_id WHERE s.group_id=?
            ORDER BY r.event_id DESC LIMIT 1""",(gid,)).fetchone()
        state=review['state'] if review else 'draft'
        items=[]
        group=lines(c,gid)
        for x,fact in zip(group,assess(c,plan,group),strict=True):
            prior=c.execute('SELECT quantity_wh FROM energy_trade_effect WHERE id=?',(x['prev_id'],)).fetchone()
            old=prior[0] if prior else 0
            pool=x['pool_id']
            lim=balance(c,sid,pool)
            active=current(c,pool,x['slot_id'])
            doc=one(c,"""SELECT d.external_key,p.resource_kind FROM energy_trade_document d
                JOIN energy_trade_pool p ON p.doc_id=d.id WHERE p.id=?""",pool)
            items.append(dict(start=stamp(x['start_us']),end=stamp(x['end_us']),contract=doc['external_key'],
                old=quantity(old),planned=quantity(x['quantity_wh']),change=quantity(x['quantity_wh']-old),
                power=fact['reference_mw'],price=fact['reference_price'],spread=fact['spread'],kind=fact['resource'],
                active=quantity(active['quantity_wh']) if active else None,available=quantity(lim['available_wh']),
                offer=quantity(x['offer_wh']) if x['offer_wh'] is not None else None))
        ops=[]
        blocked=None
        token=None
        target=review['edition_id'] if state=='approved' else edition['id']
        if state in ('draft','withdrawn','approved'):
            op='adopt' if state=='approved' else 'submit'
            if allowed(c,sid,access,op):
                try:
                    v=preview(c,ctx,dict(edition=target,groups=[gid],
                        submission=review['submission_id'] if state=='approved' else None),state=='approved')
                    token=v['token']
                    ops.append(op)
                except ValueError as exc:blocked=str(exc)
        if state in ('submitted','approved') and access.principal==review['submitted_by'] and allowed(c,sid,access,'withdraw'):
            ops.append('withdraw')
        if state=='submitted' and allowed(c,sid,access,'review') and access.principal!=review['submitted_by'] and not participated(c,access.principal,gid):
            ops.extend(['approved','returned','rejected'])
        evaluation=saved(c,gid)
        groups.append(dict(id=gid,edition=target,state=state,rows=items,ops=ops,blocked=blocked,token=token,
            optimization=evaluation.get('optimization') if evaluation else None,
            comparison=evaluation['comparison'] if evaluation else None,
            submitted=review['id'] if review else None,revision=review['rev'] if review else None,
            submission=review['submission_id'] if review else None,reason=review['reason'] if review else None))
    batches=[x[0] for x in c.execute("""SELECT b.id FROM energy_trade_adoption b JOIN energy_trade_submission s
        ON s.id=b.submission_id JOIN energy_trade_edition e ON e.id=s.edition_id WHERE e.plan_id=? ORDER BY b.event_id""",(pid,))]
    return dict(scope=sid,edition=edition['id'],revision=edition['rev'],groups=groups,schedule=active_schedule(c,sid,pid),batches=batches,clock=stamp(ctx['clock_us']))


def export(c,sid,batch,access):
    context(c,sid,access)
    row=one(c,"""SELECT a.* FROM energy_trade_adoption a JOIN energy_trade_submission s ON a.submission_id=s.id
        JOIN energy_trade_edition d ON d.id=s.edition_id JOIN energy_trade_evidence_set e ON e.id=d.set_id
        WHERE e.scope_id=? AND a.id=?""",sid,batch)
    frozen=json.loads(row['manifest_json'])
    if digest(frozen)!=row['snapshot_hash']:raise ValueError('采用记录无法核实')
    out=io.StringIO()
    writer=csv.writer(out)
    writer.writerow(['用途','采用组','开始 UTC','结束 UTC','合同编号','合同版次','原安排 MWh','采用 MWh','申报 MWh','出力参考 MW','价格参考 美元/MWh','实时减日前 美元/MWh','复核意见'])
    def safe(s):
        return "'"+s if s.lstrip().startswith(('=','@','+','-')) else s
    for n,(g,review) in enumerate(zip(frozen['groups'],frozen['reviews'],strict=True),1):
        for x,fact in zip(g['lines'],g['facts'],strict=True):
            doc=one(c,"""SELECT d.external_key,r.rev FROM energy_trade_limit_rev r JOIN energy_trade_pool p ON p.id=r.pool_id
                JOIN energy_trade_document d ON d.id=p.doc_id WHERE r.id=?""",x['limit_rev_id'])
            writer.writerow(['隔离演练',n,stamp(x['start_us']),stamp(x['end_us']),safe(doc['external_key']),doc['rev'],
                quantity(x['old_wh']),quantity(x['quantity_wh']),quantity(x['offer_wh']) if x.get('offer_wh') is not None else '',
                fact['reference_mw'],fact['reference_price'],fact['spread'],safe(review['reason'])])
    return out.getvalue().encode('utf-8-sig')


def summaries(c,rid,access):
    result=[]
    for sid, in c.execute("""SELECT DISTINCT t.scope_id FROM energy_trade_report_link r JOIN energy_trade_effect e
        ON e.id=r.effect_id JOIN energy_trade_slot t ON t.id=e.slot_id WHERE r.report_id=?""",(rid,)):
        if not allowed(c,sid,access,'read'):continue
        view=read(c,sid,access,rid)
        rows=[i for i in view['items'] if i['resource_kind']=='physical' and i['adoption_id']]
        active={}
        for x in sorted(view['calculations'],key=lambda x:x.get('event',0)):
            if x.get('current'):active[x['document'],x['line']]=x
        financial=list(active.values())
        cash=dict(bills=len(financial),amount=sum(x['bill_minor'] for x in financial),
                  paid=sum(x['paid_minor'] for x in financial),
                  receivable=sum(max(0,x['bill_minor']-x['paid_minor']) for x in financial),
                  payable=sum(max(0,x['paid_minor']-x['bill_minor']) for x in financial),
                  traded=quantity(sum(x['traded_wh'] for x in financial)),
                  spot=quantity(sum(x['spot_wh'] for x in financial))) if financial else None
        periods={}
        for item in view['items']:
            if not item['adoption_id']:continue
            row=periods.setdefault(stamp(item['start_us']),dict(physical=0,fulfilled=0,financial=0,green=0))
            row[item['resource_kind']]+=item['quantity_wh']
            if item['resource_kind']=='physical':row['fulfilled']+=item['fulfilled_wh']
        hourly=[dict(start=start,**{k:quantity(v) for k,v in row.items()}) for start,row in periods.items()]
        result.append(dict(hourly=hourly,cash=cash,green=quantity(sum(i['fulfilled_wh'] for i in view['items']
            if i['resource_kind']=='green' and i['adoption_id'])),hours=view['adopted_hours'],volume=quantity(sum(i['quantity_wh'] for i in rows)),
            delivered=quantity(sum(i['fulfilled_wh'] for i in rows)),
            issues=sum(x['issue']=='open' for x in view['calculations'])))
    return result


def attach(app,path,report_access,actor,Command):
    @app.get('/api/v1/energy/trade/{sid}/batches/{bid}')
    def download(sid:str,bid:str,request:Request):
        access=report_access(request)
        with opened(path) as c:data=export(c,sid,bid,access)
        return Response(data,media_type='text/csv',headers={'Content-Disposition':'attachment; filename="adoption.csv"','Cache-Control':'no-store'})

    @app.get('/api/v1/energy/trade/plans/{pid}/ledger')
    def books(pid:str,request:Request):
        from .energy_trade_ledger import ledger
        access=report_access(request)
        with opened(path) as c:
            c.execute('BEGIN')
            return dict(plan=pid,ledger=ledger(c,pid,access))

    @app.post('/api/v1/energy/trade/{sid}/{operation}')
    def command(sid:str,operation:str,request:Request,b:Command):
        access=report_access(request)
        if actor(request)!=access.principal or operation not in ('review','submit','withdraw','adopt',
                'draft','register','verify','opening','allocate','payment','close','reconcile','optimize','statement'):
            raise PermissionError('未授权的交易操作')
        try:
            if operation in ('optimize','statement'):
                from .energy_trade_optimizer import optimize
                from .energy_trade_pricing import statement
                with opened(path) as c:
                    c.execute('BEGIN')
                    if operation=='optimize':return optimize(c,sid,access,b.payload)
                    return statement(c,context(c,sid,access),b.payload['pool'],b.payload['month'],b.payload.get('refs'))
            if operation=='draft':
                # Only the complete revision workflow may retire unrelated, already submitted groups.
                return perform(path,sid,access,b.key,operation,dict(b.payload,preserve_open=True))
            return perform(path,sid,access,b.key,operation,b.payload)
        except (KeyError,TypeError):raise ValueError('请核对分组、版本和确认意见') from None
