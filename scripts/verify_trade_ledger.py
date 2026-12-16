"""Replay an explicitly synthetic transaction against an isolated prediction receipt."""
import argparse
import json
import os
from pathlib import Path
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
from cecep_console.energy_trade_scope import advance_exercise,event
from cecep_console.energy_trade_documents import register,verify as approve
from cecep_console.energy_trade_decisions import adopt as activate

from cecep_console import energy_simulation as sim, energy_period_report as reports
from cecep_console.energy_store import opened,initialize,connect,ident
from cecep_console.energy_workflow import create_plan
from cecep_console.energy_trade_scope import create_exercise,perform,context,balance,one
from cecep_console.energy_trade_decisions import preview
from cecep_console.energy_runtime import task_access


def exercise(db,f):
    roles={'writer':['register','draft','submit','withdraw','allocate','reconcile','payment'],
           'reviewer':['verify','review','close','opening'],'acceptor':['adopt','advance'],'reader':[]}
    os.environ['CECEP_KNOWLEDGE_ACCESS_JSON']=json.dumps({x:dict(principal='exercise:'+x,
        roles=['reader','editor','reviewer'] if x!='reader' else ['reader'],
        visibilities=['internal','public'],scopes=[f['source']],environments=['research'],verified=True) for x in roles})
    users={x:task_access('exercise:'+x,role='reader') for x in roles}
    with opened(db) as c:
        state=sim.get_state(c,f['session'])
        job=one(c,'SELECT * FROM energy_job WHERE id=?',state['report_job_id'])
        body=json.loads(job['payload_json'])['body']
        assert body['bundle_id']==state['bundle_id']
        for role,entry in f['results'].items():
            if not role.startswith('price'):
                continue
            q=one(c,'SELECT input_json FROM energy_run WHERE id=?',entry['run'])
            inp=json.loads(q['input_json'])['native_input']
            target=inp['future_names'].index('coupled_power_revision_mw' if role=='price_update' else 'coupled_solar_supply_mw')
            values=inp['past_future'][target][-inp['horizon']:]
            pts=c.execute('SELECT start_at FROM energy_prediction WHERE run_id=? ORDER BY start_at',(entry['run'],)).fetchall()
            for point,i in zip(pts,inp['indices'],strict=True):
                def read(k):
                    return one(c,'SELECT predicted FROM energy_prediction WHERE run_id=? AND start_at=?',
                               f['results'][k]['run'],point[0])['predicted']
                expected=read('pv_update')-read('pv_day') if role=='price_update' else read('pv_day')
                assert abs(values[i]-expected)<max(1e-5,abs(expected)*1e-6)
    print('coupling checked',flush=True)
    result=create_plan(db,body,users['writer'].principal,'exercise-plan',llm=False,access=users['writer'])
    pid=result['plan_id']
    with opened(db,write=True) as c:
        plan=one(c,'SELECT * FROM energy_plan WHERE id=?',pid)
        assert all(json.loads(plan['runs_json'])[m]==r for m,r in state['runs'].items())
        scope,slots=create_exercise(c,plan['bundle_id'],'synthetic-transaction',
            {users[x].principal:['read',*v] for x,v in roles.items()})
    print('plan ready',flush=True)
    log=[]
    def call(op,body,role='writer',key=None):
        return perform(db,scope,users[role],key or ident('test'),op,dict(reason='隔离验证业务分项',**body))
    def verify(kind,number,rev=1,**kw):
        doc=call('register',dict(kind=kind,issuer='隔离演练',number=number,revision=rev,**kw))
        return call('verify',dict(revision=doc['revision'],decision='approved'),'reviewer')
    day=f['day']
    pool=verify('contract','demo',resource='physical',start=day+'T00:00:00Z',end='2026-01-01T00:00:00Z',cap_mwh='100')['pool']
    def slot(hour):
        return slots[day+f'T{hour:02d}:00:00+00:00']
    def check(label,expected):
        with opened(db) as c:
            val=balance(c,scope,pool)
            actual=[val[k]/1000000 for k in ('fulfilled','committed','reserved','available_wh')]
            assert actual==expected,(label,actual)
            log.append([label,actual])
    def draft(rev,rows):
        return call('draft',dict(plan_id=pid,expected_revision=rev,groups=[
            [dict(slot=slot(h),pool=pool,quantity_mwh=str(q)) for h,q in g] for g in rows]))
    def confirmed(d,submission=None):
        b=dict(edition=d['edition'],groups=d['groups'])
        if submission:b['submission']=submission
        with opened(db) as c:
            v=preview(c,context(c,scope,users['writer']),b,submission is not None)
        return dict(**b,token=v['token'],confirmed=True)
    def submit(d):
        s=call('submit',confirmed(d))
        for sub in s['submitted'].values():
            call('review',dict(submitted=sub,expected_revision=1,decision='approved'),'reviewer')
        return s['submission']
    def adopt(d,s):
        b=confirmed(d,s)
        key=ident('confirm')
        a=call('adopt',b,'acceptor',key)
        assert a==call('adopt',b,'acceptor',key)
        return a
    def voucher(kind,number,h,rev=1,**fields):
        return verify(kind,number,rev,lines=[dict(slot=slot(h),**fields)])['lines'][0]
    def deliver(a,h,q):
        with opened(db) as c:
            effect=one(c,'SELECT id FROM energy_trade_effect WHERE adoption_id=? AND slot_id=?',a['adoption'],slot(h))
        proof=voucher('delivery','proof'+str(h),h,quantity_mwh=str(q))
        call('allocate',dict(kind='delivery',line=proof,effect=effect['id'],quantity_mwh=str(q)))
    def denied(fn):
        try:fn()
        except (PermissionError,ValueError):return
        raise AssertionError('unexpected permission')
    opening=dict(pool=pool,line=voucher('delivery','opening-12',12,quantity_mwh='12'))
    denied(lambda:call('opening',opening,'reader'))
    call('opening',opening,'reviewer')
    denied(lambda:call('opening',opening,'reviewer'))
    denied(lambda:voucher('delivery','too-early',17,quantity_mwh='12'))
    denied(lambda:draft(0,[[(13,10)]]))
    original=draft(0,[[(14,40),(15,20)],[(16,18)]])
    first_sid=submit(original)
    for group in original['groups']:
        adopt(dict(original,groups=[group]),first_sid)
    check('opening',[12,78,0,10])
    excessive=draft(1,[[(15,38)]])
    try:confirmed(excessive)
    except ValueError as exc:assert '余额不足' in str(exc)
    else:raise AssertionError('over limit')
    d=draft(2,[[(14,30),(15,38)]])
    check('draft',[12,78,0,10])
    request=confirmed(d)
    def compete(_):
        try:return call('submit',request)
        except ValueError as exc:
            assert '已经送审' in str(exc)
    with ThreadPoolExecutor(2) as executor:
        winner,=[x for x in executor.map(compete,range(2)) if x]
    s=winner['submission']
    decision=dict(submitted=next(iter(winner['submitted'].values())),expected_revision=1,decision='approved')
    denied(lambda:call('review',decision))
    call('review',decision,'reviewer')
    check('approved',[12,78,8,2])
    body=dict(confirmed(d,s),reason='核对合同额度变化')
    with opened(db,write=True) as c:
        ctx=context(c,scope,users['acceptor'],'adopt')
        def cut():
            doc=register(c,ctx,'exercise:writer',event(c,'exercise:writer','register',scope,{}),dict(
                kind='contract',issuer='隔离演练',number='demo',revision=2,resource='physical',start=day+'T00:00:00Z',
                end='2026-01-01T00:00:00Z',cap_mwh='94',reason='合同降额'))
            return approve(c,ctx,'exercise:reviewer',event(c,'exercise:reviewer','verify',scope,{}),
                           dict(revision=doc['revision'],decision='approved',reason='核对变更'))['available_wh']
        def accept():
            activate(c,ctx,users['acceptor'].principal,event(c,users['acceptor'].principal,'adopt',scope,{}),body)
        c.execute('SAVEPOINT scenario')
        assert cut()==4000000
        denied(accept)
        c.execute('ROLLBACK TO scenario')
        accept()
        assert cut()==-4000000
        c.execute('ROLLBACK TO scenario')
        advance_exercise(c,scope,users['acceptor'],day+'T14:00:00Z')
        denied(lambda:preview(c,context(c,scope,users['writer']),body,True))
        assert balance(c,scope,pool)['reserved']==0
        c.execute('ROLLBACK TO scenario')
        c.execute('RELEASE scenario')
    a=adopt(d,s)
    check('adopted',[12,86,0,2])
    with opened(db,write=True) as c:
        advance_exercise(c,scope,users['acceptor'],day+'T16:00:00Z')
    deliver(a,15,38)
    check('delivered',[50,48,0,2])
    print(log,flush=True)
    def priced(kind,q,p):
        return voucher(kind,kind,15,quantity_mwh=str(q),price=str(p),currency='USD')
    base=dict(submission=priced('submission',10,39),trade=priced('trade',9,40),meter=priced('meter',46,35),
              basis='spot_separate_usd_half_up',meter_includes_contract=True)
    bill=voucher('bill','invoice',15,amount='327',currency='USD')
    old=call('reconcile',dict(**base,bill=bill))
    assert (old['spot_wh'],old['amount_minor'],old['difference_minor'])==(8000000,32500,200)
    bill=voucher('bill','invoice',15,2,amount='325',currency='USD')
    new=call('reconcile',dict(**base,bill=bill))
    assert new['difference_minor']==0
    call('close',dict(calc=old['calc'],corrected=new['calc']),'reviewer')
    paid=voucher('payment','receipt',15,amount='300',currency='USD')
    settle=dict(payment=paid,bill=bill,amount='300')
    payment=call('payment',settle)
    assert payment['unpaid_minor']==2500
    assert call('payment',dict(**settle,reversal_of=payment['link']))['unpaid_minor']==32500
    return dict(scope=scope,plan=pid,source_mode='synthetic',balances=log,amount_minor=old['amount_minor'],
                difference_minor=[old['difference_minor'],new['difference_minor']],unpaid_minor=payment['unpaid_minor'])


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('forecast',type=Path)
    parser.add_argument('output',type=Path)
    args=parser.parse_args()
    if not __debug__:raise ValueError('请启用断言')
    args.output.mkdir(mode=0o700,exist_ok=False)
    db=args.output/'ledger.sqlite3'
    with opened(args.forecast/'isolated.sqlite3') as src,closing(connect(db)) as dst:
        src.backup(dst)
    initialize(db)
    reports.initialize(db)
    result=exercise(db,json.loads((args.forecast/'forecast.json').read_text(encoding='utf-8')))
    with opened(db) as c:
        assert not c.execute('PRAGMA foreign_key_check').fetchone()
    (args.output/'ledger.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(result)
