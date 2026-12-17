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


def cycle(db,f,scope,pid,users,delivery):
    from datetime import datetime,timezone,timedelta
    from cecep_console import energy_agent as agent,energy_report_instances as instances
    from cecep_console import energy_report_experiences as exp,energy_trade_reports as links
    from cecep_console.model_settings import load_settings
    assert not load_settings().ready
    writer,reviewer=users['writer'],users['reviewer']
    actor=reviewer.principal
    sid=f['session']
    def report(end,period='day'):
        req=dict(source_id=f['source'],period=period,date=f['day'],observed_until=end,
                 mode='reconstruction',simulation_id=sid)
        jid=reports.enqueue(db,req,writer.principal,ident('report'),writer)['job_id']
        assert reports.run_one(db,job_id=jid)
        with opened(db) as c:
            job=one(c,'SELECT * FROM energy_period_report_job WHERE id=?',jid)
            assert job['state']=='succeeded',job['error']
            p=reports.detail(c,job['result_id'])
            assert reports.report_evidence(c,p)['status']=='verified'
            assert p['body']['formal_net'] is None
            print('report',end,p['body']['covered_hours'],len(p['body']['instances']),flush=True)
            return p,links.read(c,scope,reviewer,p['id'])
    part,old=report(f['day']+'T12:00:00Z')
    assert not old['items']
    rid=part['id']
    def edit(item,op,user,**kw):
        return instances.mutate(db,rid,dict(item_id=item['id'],expected_token=item['token'],operation=op,
            reason='隔离流程核对已有样本',**kw),user.principal,ident('review'),user,operator_name='隔离演练人员')['instance_review']
    with opened(db) as c:
        state=instances.workspace(c,part)
    original=next(x for x in state['items'] if x['id']=='metric-day_price')
    facts={x['label']:x['text'] for x in original['facts']}
    conclusion=f"日前电价共配对 {facts['共同样本']}，平均绝对误差为 {facts['平均绝对误差']}。"
    fields=dict(original['fields'],conclusion=conclusion,cause='偏差原因尚无独立证据',
                action='按对应小时另核对偏差，保留缺少履约记录的时段。')
    for invalid in ('已确认净收益为325美元','人工调整显著降低偏差','数据未齐但净利润为325美元','已证实云量变化导致误差'):
        try:edit(original,'edit',writer,fields=dict(fields,conclusion=invalid))
        except ValueError:pass
        else:raise AssertionError('unsupported claim approved')
    state=edit(original,'edit',writer,fields=fields)
    changed=next(x for x in state['items'] if x['id']==original['id'])
    assert changed['original_fields']==original['fields'] and changed['facts']==original['facts']
    for item in state['items']:
        if item.get('judgement',{}).get('kind')=='zero_error' and not item['fields']['conclusion']:
            update=edit(item,'edit',writer,fields=dict(item['fields'],conclusion='本次误差为零，没有进一步改善空间'))
            item=next(i for i in update['items'] if i['id']==item['id'])
        state=edit(item,'approve',reviewer)
    reports.confirm(db,rid,dict(confirmed=True,opinion='隔离验证半日样本',content_hash=part['content_hash'],
        workspace_hash=state['hash']),actor,ident('archive'),reviewer)
    chosen=next(i for i in state['items'] if i['fields']['conclusion'].strip())
    lesson=reports.keep_lesson(db,rid,dict(section_key=chosen['section'],instance_id=chosen['id'],
        conclusion='uncertain',purpose='intraday',conditions='同源同日半日观察，仅作日内参考',
        reason='隔离验证固定样本结论',confirmed=True),actor,ident('lesson'),reviewer)['lesson_id']
    with opened(db) as c:
        ctx=sim.current_context(c,sid)
        plan=one(c,'SELECT * FROM energy_plan WHERE id=?',pid)
    def analyze():
        body=dict(source_id=f['source'],day=f['day'],cutoff=f['cutoff'],mode='reconstruction',
                  context_key=ctx['context_key'],purpose='intraday',skill='intraday',plan_id=pid,
                  bundle_id=plan['bundle_id'],question='核对下一时段调整和可参考的复盘经验')
        aid=agent.start(db,body,writer.principal,ident('agent'),writer)
        agent.execute(db,aid,writer)
        return aid
    def used(aid):
        result=agent.get_result(db,aid,writer.principal,writer)['result']
        assert result['status']=='tools_only',result['analysis']['status']
        return next(i for i in result['evidence'] if i.get('report_experience_id')==lesson)
    first=analyze()
    case=used(first)
    assert case['experience_decision']=='eligible' and chosen['fields']['conclusion'] in case['text'],case['experience_reason']
    exp.change(db,f['source'],lesson,dict(action='withdraw',reason='隔离验证撤回后不再引用',confirmed=True),actor,ident('withdraw'))
    excluded=used(analyze())
    assert excluded['experience_decision']=='excluded' and chosen['fields']['conclusion'] not in excluded['text']
    assert used(first)==case
    history=exp.references(db,f['source'],lesson)
    assert [x['decision_name'] for x in history['items']][:2]==['已排除','已引用'],history
    print('withdrawal verified',flush=True)
    policy=json.loads(os.environ['CECEP_KNOWLEDGE_ACCESS_JSON'])
    policy['offline']=dict(policy['writer'],principal='verification:trade-offline')
    os.environ['CECEP_KNOWLEDGE_ACCESS_JSON']=json.dumps(policy)
    lease=(datetime.now(timezone.utc)+timedelta(minutes=10)).isoformat()
    with opened(db,write=True) as c:
        session=sim.get_session(c,sid)
        end=session['policy']['end']
        advance_exercise(c,scope,users['acceptor'],end)
        jid=sim._enqueue(c,session,sim.get_state(c,sid),end,'review')['job_id']
        assert c.execute("UPDATE energy_job SET state='running',lease_until=? WHERE id=? AND state='pending'",(lease,jid)).rowcount==1
        job=one(c,'SELECT * FROM energy_job WHERE id=?',jid)
    sim.run_step(db,job,lease)
    full,new=report(end)
    assert new['adopted_hours']==3 and len(new['items'])==7,new['adopted_hours']
    from cecep_console.energy_trade_api import summaries
    settled=delivery==15
    with opened(db) as c:
        summary,=summaries(c,full['id'],reviewer)
        assert (summary['hours'],summary['volume'],summary['delivered'],summary['issues'])==(3,str(48+delivery),str(63 if settled else delivery),0)
        assert summary['cash']==dict(bills=1,amount=32500,paid=32500 if settled else 0,receivable=0 if settled else 32500,payable=0,traded='9',spot='8')
        assert summary['green']=='4'
        complete=instances.workspace(c,full)
    half_id=rid
    rid=full['id']
    for item in complete['items']:
        assert all(item['fields'].values()),item['id']
        complete=edit(item,'approve',reviewer)
    assert complete['approved']==complete['total']
    rid=half_id
    assert [x['difference_minor'] for x in new['calculations']]==[200,0]
    assert new['calculations'][0]['issue']=='closed' and new['calculations'][1]['paid_minor']==(32500 if settled else 0)
    with opened(db) as c:
        assert reports.detail(c,rid)['content_hash']==part['content_hash']
        assert links.read(c,scope,reviewer,rid)==old
    periods={}
    for period in ('week','month'):
        p,record=report(end,period)
        assert record==new and p['body']['covered_hours']>=24
        periods[period]=dict(paired=p['body']['covered_hours'],adopted=record['adopted_hours'])
    from cecep_console.energy_office import report_file
    from zipfile import ZipFile
    from io import BytesIO
    from xml.etree import ElementTree
    with opened(db) as c:
        archived=reports.detail(c,rid)
        fixed=instances.workspace(c,archived)
        for detailed in (False,True):
            package=report_file(c,rid,fixed['hash'],True,detailed,access=reviewer)
            with ZipFile(BytesIO(package.body)) as z:
                content=''.join(ElementTree.fromstring(z.read('word/document.xml')).itertext())
                header=''.join(ElementTree.fromstring(z.read('word/header1.xml')).itertext())
                assert '已归档' in header and '日报' in content and '归档意见' in content
                if detailed:assert conclusion in content
        for access in (reviewer,None):
            doc=report_file(c,full['id'],instances.workspace(c,full)['hash'],False,access=access)
            with ZipFile(BytesIO(doc.body)) as z:
                content=''.join(ElementTree.fromstring(z.read('word/document.xml')).itertext())
                for label in ('采用 3 小时',f'实物安排 {48+delivery} MWh',f'已交付 {63 if settled else delivery} MWh'):
                    assert (label in content)==(access is not None),label
    reports.confirm(db,full['id'],dict(confirmed=True,opinion='隔离复核全天固定时段与分项',content_hash=full['content_hash'],
        workspace_hash=complete['hash']),actor,ident('archive'),reviewer)
    with opened(db) as c:
        assert instances.workspace(c,reports.detail(c,full['id']))['approved']==complete['total']
    with opened(db) as c:
        saved_full=reports.detail(c,full['id'])
        with ZipFile(BytesIO(report_file(c,full['id'],complete['hash'],True,True,access=reviewer).body)) as z:
            text=''.join(ElementTree.fromstring(z.read('word/document.xml')).itertext())
            assert '有效账单 325.00 美元' in text and '实物交付' in text
    return dict(full_approved=complete['total'],hours=[p['body']['covered_hours'] for p in (part,full)],adopted_hours=new['adopted_hours'],
                periods=periods,verified_docx=['summary','full'],
                references=['cited','excluded'],mode='deterministic_tools_only',old_report_unchanged=True)


def exercise(db,f,follow=False):
    os.environ['CECEP_LLM_SETTINGS_PATH']=str(db.parent/'disabled')
    os.environ.pop('CECEP_LLM_API_KEY',None)
    roles={'writer':['review','register','draft','submit','withdraw','allocate','reconcile','payment','project','transfer'],
           'reviewer':['verify','review','close','opening','transition'],'acceptor':['adopt','advance'],
           'alternate':['carry','submit','withdraw','adopt','project','review'],'reader':[]}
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
    pool=verify('contract','demo',resource='physical',start=day+'T00:00:00Z',end='2026-01-01T00:00:00Z',cap_mwh='100',
        terms=dict(currency='USD',type='fixed',rounding='line_half_up',price='34.25',allocation_fee_per_mwh='0.25'))['pool']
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
            [dict(slot=slot(h),pool=pool,quantity_mwh=str(q),**(dict(offer=dict(currency='USD',quantity_mwh='10',
                bands=[dict(quantity_mwh='10',price='39')])) if h==15 else {})) for h,q in g] for g in rows]))
    def confirmed(d,submission=None,role=None):
        b=dict(edition=d['edition'],groups=d['groups'])
        if submission:b['submission']=submission
        with opened(db) as c:
            v=preview(c,context(c,scope,users[role or ('acceptor' if submission else 'writer')]),b,submission is not None)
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
        denied(lambda:call('adopt',dict(b,token='changed'),'acceptor',key))
        denied(lambda:call('adopt',b,'alternate',key))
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
    from cecep_console.energy_trade_transfer import transfer
    from cecep_console.energy_trade_execution import component
    from cecep_console.energy_trade_dispatch import claim,finish
    green=verify('contract','green',resource='green',start=day+'T00:00:00Z',end='2026-01-01T00:00:00Z',cap_mwh='6')['pool']
    unit,other=ident('unit'),ident('scope')
    with opened(db,write=True) as c:
        ctx=context(c,scope,users['writer'])
        ev=event(c,'system:exercise','second_unit',other,{})
        c.execute('INSERT INTO energy_trade_unit VALUES(?,?,?)',(unit,ctx['book_id'],'second'))
        c.execute("INSERT INTO energy_trade_scope VALUES(?,?,'electricity','NP15',?)",(other,unit,day))
        c.execute("INSERT INTO energy_trade_scope_event VALUES(?,'active',?,?)",(other,ctx['clock_us'],ev))
        c.execute('INSERT INTO energy_trade_grant_event SELECT ?,principal,permission,allowed,? FROM energy_trade_grant_event WHERE scope_id=?',
                  (other,ev,scope))
    def shift(src,target,p,qty,**kw):
        b=dict(pool=p,to_scope=target,quantity_mwh=qty,reason='隔离验证权益调拨',**kw)
        with opened(db) as c:
            v=transfer(c,context(c,src,users['writer'],'transfer'),users['writer'],b)
        return perform(db,src,users['writer'],ident('shift'),'transfer',dict(**b,token=v['token'],confirmed=True))
    moved=shift(scope,other,green,'4')
    denied(lambda:shift(scope,other,green,'4'))
    back=shift(other,scope,moved['to_pool'],'4',reversal_of=moved['transfer'])
    assert (back['from_available_wh'],back['to_available_wh'])==(0,6000000)
    denied(lambda:shift(other,scope,moved['to_pool'],'4',reversal_of=moved['transfer']))
    green_terms=dict(type='fixed',currency='USD',price='2.75',rounding='line_half_up')
    verify('contract','green',2,resource='green',start=day+'T00:00:00Z',end='2026-01-01T00:00:00Z',cap_mwh='6',
           **(dict(terms=green_terms) if follow else {}))
    with opened(db) as c:
        assert balance(c,other,moved['to_pool'])['rev']==balance(c,scope,green)['rev']==2
    opening=dict(pool=pool,line=voucher('delivery','opening-12',12,quantity_mwh='12'))
    denied(lambda:call('opening',opening,'reader'))
    opening_id=call('opening',opening,'reviewer')['effect']
    denied(lambda:call('opening',opening,'reviewer'))
    # Exercise unmatched legacy drafts and a signed, single-hour original only inside a savepoint.
    from cecep_console.energy_trade_replay import inventory,carry,compare
    from cecep_console.energy_store import digest,action
    with opened(db,write=True) as c:
        c.execute('SAVEPOINT synthetic_history')
        try:
            ctx=context(c,scope,users['alternate'],'carry')
            check_before=compare(c,ctx['book_id'])
            template=dict(one(c,'SELECT * FROM energy_plan WHERE id=?',pid))
            for i in range(3):
                old=dict(template,id=ident('simulated_plan'),family_id=ident('simulated_family'),
                         points_json=json.dumps([dict(start=day+'T12:00:00Z',end=day+'T13:00:00Z')]),reason='synthetic')
                c.execute('INSERT INTO energy_plan VALUES('+','.join('?' for _ in old)+')',tuple(old.values()))
                if i:
                    action(c,'exercise:writer','plan_business_draft_v1',old['id'],{'source_mode':'synthetic'})
                else:
                    historical=dict(id=ident('exercise'),content_hash='synthetic',contract={'id':'prior'},
                        body=dict(object_name='隔离演练',rows=[dict(start=day+'T12:00:00Z',contract_quantity=12)]))
                    action(c,'exercise:reviewer','plan_business_archive_v1',old['id'],{'draft':historical})
                    sig=digest({k:json.loads(old[k+'_json']) for k in ('runs','points','analysis','evidence')})
                    c.execute('INSERT INTO energy_archive VALUES(?,?,?,?,?)',
                              (old['id'],old['created_at'],'exercise:reviewer','synthetic',sig))
            # An archive alone does not establish an adopted simulation hour.
            signed=next(x for x in inventory(c,ctx['book_id']) if x['snapshot_hash'])
            assert not signed['obligations']
            action(c,'exercise:reviewer','simulation_adoption_confirmed_v1',signed['id'],
                   dict(session_id=f['session'],plan_id=signed['id'],starts=[day+'T12:00:00Z'],source_mode='synthetic'))
            assert compare(c,ctx['book_id'])['unresolved']==3
            actor=users['alternate'].principal
            for x in inventory(c,ctx['book_id']):
                body=dict(expected=digest(x),plan_id=x['id'],reason='演练期初独立复核',confirmed=True)
                ev=event(c,actor,'carry',scope,body)
                if x['snapshot_hash']:
                    assert len(x['obligations'])==1 and x['obligations'][0]['quantity']==12
                    denied(lambda:carry(c,ctx,actor,ev,dict(body,links=[])))
                    body['links']=[dict(contract='prior',pool=pool,effect=opening_id)]
                    denied(lambda:carry(c,ctx,actor,ev,dict(body,links=body['links']*2)))
                    denied(lambda:carry(c,ctx,users['reviewer'].principal,ev,body))
                else:
                    body['decision']='exclude_unsigned'
                    denied(lambda:carry(c,ctx,actor,ev,dict(body,effect=opening_id)))
                assert carry(c,ctx,actor,ev,body)['mapped']
                assert not carry(c,ctx,actor,ev,body)['mapped']
            assert not compare(c,ctx['book_id'])['unresolved']
        finally:
            c.execute('ROLLBACK TO synthetic_history')
            c.execute('RELEASE synthetic_history')
        assert compare(c,ctx['book_id'])==check_before
    print('history replay and rollback checked',flush=True)
    denied(lambda:voucher('delivery','too-early',17,quantity_mwh='12'))
    denied(lambda:draft(0,[[(13,10)]]))
    from cecep_console.energy_trade_api import workspace,export
    initial=draft(0,[[(14,40),(15,20)],[(16,17)]])
    first_sid=submit(initial)
    original=draft(1,[[(14,40),(15,20)],[(16,18)]])
    retained,=set(initial['groups']) & set(original['groups'])
    changed,=set(original['groups'])-{retained}
    obsolete,=set(initial['groups'])-{retained}
    denied(lambda:confirmed(dict(initial,groups=[obsolete]),first_sid))
    denied(lambda:confirmed(dict(original,groups=[changed]),first_sid))
    submit(dict(original,groups=[changed]))
    for group in [retained,changed]:
        with opened(db) as c:
            candidate=next(x for x in workspace(c,pid,users['acceptor'])['groups'] if x['id']==group)
            assert candidate['ops']==['adopt']
            assert candidate['edition']==(initial if group==retained else original)['edition']
        payload=confirmed(dict(edition=candidate['edition'],groups=[group]),candidate['submission'])
        assert candidate['token']==payload['token']
        denied(lambda:call('adopt',payload,'alternate'))
        batch=adopt(dict(edition=candidate['edition'],groups=[group]),candidate['submission'])['adoption']
    with opened(db) as c:
        document=export(c,scope,batch,users['reader'])
        assert len(document.decode('utf-8-sig').splitlines()) in (2,3)
    check('opening',[12,78,0,10])
    from cecep_console.energy_trade_ledger import ledger
    def sheet(name):
        with opened(db) as c:
            data=ledger(c,pid,users['writer'])
            (db.parent/name).write_text(json.dumps(data,ensure_ascii=False))
    sheet('editor.json')
    from cecep_console.energy_trade_optimizer import optimize
    query=dict(plan_id=pid,objective='worst_then_mean',rows=[
        dict(slot=slot(14),pool=pool,levels=['30','50','60'],cap_mwh='45'),
        dict(slot=slot(15),pool=pool,levels=['15','38'],cap_mwh='40')])
    with opened(db) as c:
        result=optimize(c,scope,users['writer'],query)
        assert result['count']==12 and result['rejected']['hour'] and result['rejected']['balance']
        denied(lambda:optimize(c,scope,users['reader'],query))
        denied(lambda:optimize(c,scope,users['writer'],dict(query,objective='automatic')))
        print('joint optimization',result,flush=True)
    # Keep the comparison branch independent from the later manual two-order case.
    from cecep_console.energy_trade_decisions import COMMANDS,current
    from decimal import Decimal
    import sqlite3
    with opened(db,write=True) as c:
        c.execute('SAVEPOINT optimized')
        try:
            def step(op,role,b):
                who=users[role].principal
                here=context(c,scope,users[role],op)
                ev=event(c,who,op,scope,dict(source_mode='synthetic'))
                return COMMANDS[op](c,here,who,ev,dict(b,reason='隔离试算分支'))
            proposed=result['proposal']['amounts_wh']
            entries=[dict(slot=x['slot'],pool=x['pool'],quantity_mwh=format(Decimal(q).scaleb(-6),'f'))
                     for x,q in zip(query['rows'],proposed,strict=True)]
            body=dict(plan_id=pid,expected_revision=2,groups=[entries],optimization=query,
                      fingerprint=result['fingerprint'],preserve_open=True)
            denied(lambda:step('draft','writer',dict(body,fingerprint='expired')))
            chosen=step('draft','writer',body)
            selection=dict(edition=chosen['edition'],groups=chosen['groups'],confirmed=True)
            token=preview(c,context(c,scope,users['writer']),selection)['token']
            submission=step('submit','writer',dict(selection,token=token))
            step('review','reviewer',dict(submitted=next(iter(submission['submitted'].values())),
                                         expected_revision=1,decision='approved'))
            selection['submission']=submission['submission']
            token=preview(c,context(c,scope,users['acceptor']),selection,True)['token']
            step('adopt','acceptor',dict(selection,token=token))
            assert [current(c,pool,x['slot'])['quantity_wh'] for x in entries]==proposed
            assert balance(c,scope,pool)['committed']==63000000
            foreign,_=create_exercise(c,plan['bundle_id'],'other-book',{users['writer'].principal:['read','draft']})
            denied(lambda:balance(c,foreign,pool))
            denied(lambda:preview(c,context(c,foreign,users['writer']),selection,True))
            try:
                c.execute("""INSERT INTO energy_trade_book SELECT 'unavailable',source_id,'enterprise',
                        'forbidden',entity_key,market,event_id FROM energy_trade_book WHERE id=?""",(ctx['book_id'],))
            except sqlite3.IntegrityError as exc:assert 'CHECK' in str(exc)
            else:raise AssertionError('enterprise promotion allowed')
        finally:
            c.execute('ROLLBACK TO optimized')
            c.execute('RELEASE optimized')
    check('independent optimizer branch rolled back',[12,78,0,10])
    print('reviewed optimizer branch and book isolation checked',flush=True)
    # Independent decreases cannot finance another open group.
    trials=draft(2,[[(14,30)],[(15,28)],[(16,24)]])
    with opened(db) as c:
        by_hour={x['rows'][0]['start'][-5:]:dict(trials,groups=[x['id']])
                 for x in workspace(c,pid,users['writer'])['groups']}
    denied(lambda:confirmed(trials))
    reduction=by_hour['14:00']
    other_submit=call('submit',confirmed(reduction,role='alternate'),'alternate')
    only=next(iter(other_submit['submitted'].values()))
    denied(lambda:call('review',dict(submitted=only,expected_revision=1,decision='approved')))
    call('withdraw',dict(submitted=only,expected_revision=1),'alternate')
    competing=[(name,confirmed(reduction,role=name)) for name in ('writer','alternate')]
    def send(pair):
        name,request=pair
        try:return name,call('submit',request,name)
        except ValueError as exc:assert '已经送审' in str(exc)
    with ThreadPoolExecutor(2) as executor:
        (sender,lock),=[x for x in executor.map(send,competing) if x]
    sub=next(iter(lock['submitted'].values()))
    check('locked without hold',[12,78,0,10])
    denied(lambda:call('draft',dict(plan_id=pid,expected_revision=3,preserve_open=True,
        groups=[[dict(pool=pool,slot=slot(15),quantity_mwh='11')]])))
    denied(lambda:perform(db,scope,users['writer'],ident('test'),'draft',dict(plan_id=pid,expected_revision=3,
        groups=[[dict(pool=pool,slot=slot(15),quantity_mwh='11')]],reason='  ')))
    stale=confirmed(by_hour['16:00'])
    first=call('submit',confirmed(by_hour['15:00']))
    check('independent holds',[12,78,8,2])
    denied(lambda:call('submit',stale))
    denied(lambda:confirmed(by_hour['16:00']))
    call('withdraw',dict(submitted=sub,expected_revision=1),sender)
    call('withdraw',dict(submitted=next(iter(first['submitted'].values())),expected_revision=1))
    check('withdrawn',[12,78,0,10])
    excessive=draft(3,[[(15,38)]])
    try:confirmed(excessive)
    except ValueError as exc:assert '余额不足' in str(exc)
    else:raise AssertionError('over limit')
    d=draft(4,[[(14,30),(15,38)]])
    check('draft',[12,78,0,10])
    from cecep_console.energy_trade_assessment import saved,evaluate
    from cecep_console.energy_trade_decisions import lines
    from cecep_console.energy_workflow import plan_detail
    with opened(db) as c:
        evaluation=saved(c,d['groups'][0])
        assert evaluation['comparison']['allocation_fees_minor']==700
        assert evaluation['comparison']['worst_minor']==min(evaluation['comparison']['scenario_minor'])
        assert saved(c,excessive['groups'][0])['risk']['shortages_wh']==[8000000]
        assert all(x['generation']['energy_mwh'] is None for x in evaluation['schedule'])
        from unittest.mock import patch
        from cecep_console import energy_trade_assessment as assessment
        read=assessment.one
        def without_fee(c,sql,*args):
            record=read(c,sql,*args)
            if 'original_json' in record:
                raw=json.loads(record['original_json'])
                raw['terms'].pop('allocation_fee_per_mwh')
                record['original_json']=json.dumps(raw)
            return record
        detail=plan_detail(c,pid)
        with patch.object(assessment,'one',without_fee):
            missing=evaluate(c,ctx,detail,lines(c,d['groups'][0]),users['writer'].principal)
        from cecep_console import energy_trade_optimizer as optimizer
        with patch.object(optimizer,'one',without_fee):
            absent=optimize(c,scope,users['writer'],query)
            assert absent['proposal'] is None and absent['missing_fee_example']
        assert missing['comparison']['scenario_minor'] is None
        assert missing['comparison']['gross_minor']==evaluation['comparison']['gross_minor']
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
    denied(lambda:call('review',decision,'reviewer'))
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
    import sqlite3
    for table in ('energy_trade_adopt_group','energy_trade_dispatch','energy_request'):
        with opened(db,write=True) as c:
            before=[c.execute('SELECT count(*) FROM '+t).fetchone()[0] for t in
                    ('energy_trade_adoption','energy_trade_dispatch','energy_trade_effect','energy_trade_movement')]
            c.execute(f"""CREATE TRIGGER rollback_probe BEFORE INSERT ON {table}
                         BEGIN SELECT RAISE(ABORT,'exercise interrupted'); END""")
        try:call('adopt',confirmed(d,s),'acceptor')
        except sqlite3.IntegrityError as exc:assert 'exercise interrupted' in str(exc)
        else:raise AssertionError('failed transaction committed')
        finally:
            with opened(db,write=True) as c:
                c.execute('DROP TRIGGER rollback_probe')
                assert before==[c.execute('SELECT count(*) FROM '+t).fetchone()[0] for t in
                    ('energy_trade_adoption','energy_trade_dispatch','energy_trade_effect','energy_trade_movement')]
    a=adopt(d,s)
    check('adopted',[12,86,0,2])
    denied(lambda:draft(5,[[(15,38)]]))
    delivery=38
    if follow:
        sheet('before-optimization.json')
        with opened(db) as src,closing(connect(db.parent/'before.sqlite3')) as dst:
            src.backup(dst)
        with opened(db) as c:
            picked=optimize(c,scope,users['writer'],query)
            auto=dict(query,rows=[dict(line,levels='auto') for line in query['rows']])
            auto_result=optimize(c,scope,users['writer'],auto)
            assert auto_result['viable'] and len(auto_result['alternatives'])==3
            assert optimize(c,scope,users['writer'],dict(auto,objective='mean_then_worst'))['viable']==auto_result['viable']
        (db.parent/'trial.json').write_text(json.dumps(picked,ensure_ascii=False))
        proposed=picked['proposal']['amounts_wh']
        entries=[dict(slot=x['slot'],pool=x['pool'],quantity_mwh=format(Decimal(q).scaleb(-6),'f'))
                 for x,q in zip(query['rows'],proposed,strict=True)]
        strategy=dict(plan_id=pid,expected_revision=5,groups=[entries],optimization=query,
                      fingerprint=picked['fingerprint'],preserve_open=True)
        denied(lambda:call('draft',dict(strategy,fingerprint='expired')))
        d=call('draft',strategy)
        with opened(db) as c:
            assert saved(c,d['groups'][0])['optimization']['proposal']==picked['proposal']
        a=adopt(d,submit(d))
        assert proposed==[30000000,15000000]
        delivery=proposed[1]//1000000
        check('optimized',[12,63,0,25])
    financial=verify('contract','difference',resource='financial',start=day+'T00:00:00Z',
        end='2026-01-01T00:00:00Z',cap_mwh='20',terms=dict(type='difference',price='37',currency='USD',rounding='line_half_up'))['pool']
    joint=call('draft',dict(plan_id=pid,expected_revision=5+int(follow),groups=[[
        dict(slot=slot(15),pool=green,quantity_mwh='4'),
        dict(slot=slot(15),pool=financial,quantity_mwh='12')]]))
    rights=adopt(joint,submit(joint))
    with opened(db) as c:
        effects=dict(c.execute('SELECT pool_id,id FROM energy_trade_effect WHERE adoption_id=?',(rights['adoption'],)))
        assert balance(c,scope,green)['available_wh']==2000000
    check('rights separate',[12,48+delivery,0,40-delivery])
    with opened(db) as c:
        eff=one(c,'SELECT id FROM energy_trade_effect WHERE adoption_id=? AND slot_id=?',a['adoption'],slot(15))['id']
    spot=verify('contract','split',resource='physical',start=day+'T00:00:00Z',
        end='2026-01-01T00:00:00Z',cap_mwh='5',terms=dict(type='fixed',currency='USD',rounding='line_half_up',
        periods=[dict(start=day+'T00:00:00Z',end=day+'T15:00:00Z',price='-1'),
                 dict(start=day+'T15:00:00Z',end='2026-01-01T00:00:00Z',price='0')]))['pool']
    extra=call('draft',dict(plan_id=pid,expected_revision=6+int(follow),groups=[[
        dict(slot=slot(15),pool=spot,quantity_mwh='0',offer=dict(currency='USD',quantity_mwh='2',
             bands=[dict(quantity_mwh='2',price='39')]))]]))
    extra_effect=adopt(extra,submit(extra))['effects'][0]
    def match(kind,line,q,**kw):
        return call('allocate',dict(kind=kind,line=line,effect=eff,quantity_mwh=str(q),**kw))
    def order(kind,q,parent=None,price=None):
        line=voucher(kind,kind,15,quantity_mwh=str(q),parent=parent,
                     **(dict(price=str(price),currency='USD') if price is not None else {}))
        match(kind,line,q)
        return line
    def split(kind,parent,price=None):
        line=voucher(kind,'split-'+kind,15,quantity_mwh='6',parent=parent,
                     **(dict(price=str(price),currency='USD') if price is not None else {}))
        match(kind,line,4)
        allocation=dict(kind=kind,line=line,effect=extra_effect,quantity_mwh='2')
        call('allocate',allocation)
        denied(lambda:call('allocate',allocation))
        return line
    bid1=split('submission',None,39)
    accepted1=split('accepted',bid1)
    trade1=split('trade',accepted1,41)
    bid=order('submission',4,price=39)
    accepted=order('accepted','3.5',bid)
    order('rejected','0.5',bid)
    deal=order('trade',3,accepted,38)
    denied(lambda:call('withdraw',dict(submitted=decision['submitted'],expected_revision=3)))
    check('executed cannot withdraw',[12,48+delivery,0,40-delivery])
    cancel=voucher('cancel','cancel',15,parent=accepted,quantity_mwh='1')
    denied(lambda:match('cancel',cancel,1))
    cancelled=match('cancel',cancel,'0.5')
    denied(lambda:match('cancel',cancel,1,reversal_of=cancelled['allocation']))
    with opened(db,write=True) as c:
        advance_exercise(c,scope,users['acceptor'],day+'T16:00:00Z')
    deliver(a,15,delivery)
    check('delivered',[12+delivery,48,0,40-delivery])
    with opened(db) as c:
        assert component(c,context(c,scope,users['writer']),eff)['amount_minor']==3425*delivery
    denied(lambda:deliver(a,15,delivery))
    check('duplicate blocked',[12+delivery,48,0,40-delivery])
    print(log,flush=True)
    meter=order('meter',23 if follow else 46,price=35)
    certificate=voucher('green','rights-15',15,quantity_mwh='4')
    assign=dict(kind='green',line=certificate,effect=effects[green],quantity_mwh='4')
    call('allocate',assign)
    denied(lambda:call('allocate',assign))
    with opened(db) as c:
        assert balance(c,scope,green)['fulfilled']==4000000
        assert component(c,context(c,scope,users['writer']),effects[financial],meter)['amount_minor']==2400
        from cecep_console.energy_trade_pricing import statement
        priced=statement(c,context(c,scope,users['writer']),financial,day[:7],{effects[financial]:meter})
        assert priced['amount_minor']==2400 and priced['formal_net'] is None
    base=dict(submission=[bid1,bid],trade=[deal,trade1],meter=meter,
              basis='spot_separate_usd_half_up',meter_includes_contract=True)
    bill=voucher('bill','invoice',15,amount='327',currency='USD')
    denied(lambda:call('reconcile',dict(base,bill=bill,trade=deal)))
    denied(lambda:call('reconcile',dict(base,bill=bill,trade=[trade1,trade1])))
    denied(lambda:voucher('bill','mismatch',15,amount='325',currency='CNY'))
    old=call('reconcile',dict(**base,bill=bill))
    assert len(old['orders'])==2 and old['unfilled_wh']==1000000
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
    from datetime import datetime,timezone,timedelta
    from unittest.mock import patch
    from cecep_console import energy_trade_dispatch as dispatch
    import subprocess,sys
    child="""import json,sys
from cecep_console.energy_runtime import task_access
from cecep_console.energy_trade_dispatch import claim
from pathlib import Path
print(json.dumps(claim(Path(sys.argv[1]),sys.argv[2],task_access('exercise:writer',role='reader'))))
"""
    abandoned=json.loads(subprocess.check_output([sys.executable,'-c',child,str(db),scope],text=True))
    denied(lambda:dispatch.cancel(db,abandoned,users['alternate'],'无权取消'))
    dispatch.cancel(db,abandoned,users['writer'],'中止当前尝试后交还')
    denied(lambda:finish(db,abandoned,users['writer']))
    stale_ticket=claim(db,scope,users['writer'])
    assert stale_ticket['event']==abandoned['event'] and stale_ticket['attempt']==2
    assert claim(db,scope,users['alternate']) is None
    class Later(datetime):
        @classmethod
        def now(cls,tz=None):
            return datetime.now(tz)+timedelta(minutes=3)
    with patch.object(dispatch,'datetime',Later):
        denied(lambda:finish(db,stale_ticket,users['writer']))
        replacement=claim(db,scope,users['alternate'])
    assert replacement['event']==stale_ticket['event'] and replacement['attempt']==3
    denied(lambda:finish(db,stale_ticket,users['writer']))
    receipt=finish(db,replacement,users['alternate'])
    assert finish(db,replacement,users['alternate'])==receipt
    count=1
    amended=dict(resource='physical',start=day+'T00:00:00Z',end='2026-01-01T00:00:00Z',cap_mwh='100',
        terms=dict(currency='USD',type='fixed',rounding='month_half_up',periods=[
            dict(start=day+'T00:00:00Z',end=day+'T16:00:00Z',price='34.25'),
            dict(start=day+'T16:00:00Z',end='2026-01-01T00:00:00Z',price='51.5')]))
    assert verify('contract','demo',2,**amended)['pool']==pool
    with opened(db) as c:
        original_part=component(c,context(c,scope,users['writer']),eff)
        assert original_part['revision']==1 and original_part['amount_minor']==3425*delivery
    for sid in (scope,other):
        while ticket:=claim(db,sid,users['writer']):
            receipt=finish(db,ticket,users['writer'])
            assert finish(db,ticket,users['writer'])==receipt
            count+=1
    with opened(db) as c:
        assert count==c.execute('SELECT count(*) FROM energy_trade_dispatch').fetchone()[0]
        assert document==export(c,scope,batch,users['reader'])
    print('replayed receipts',count,flush=True)
    from cecep_console.energy_trade_replay import legacy_inventory,barrier,compare
    with opened(db) as c:
        legacy=legacy_inventory(c,f['source'])
        checkbook=compare(c,ctx['book_id'])
        assert checkbook['balanced'] and legacy==legacy_inventory(c,f['source'])
    def stage(op,expected=checkbook['signature']):
        return barrier(db,scope,users['reviewer'],op,expected)
    assert stage('freeze')['units']==2
    denied(lambda:call('payment',settle))
    assert stage('activate')['state']=='active'
    assert stage('inspect','mismatch')['state']=='restricted'
    denied(lambda:call('payment',settle))
    assert stage('freeze')['state']=='freezing'
    assert stage('activate')['state']=='active'
    print('book replay',checkbook['pools'],legacy['plans'],flush=True)
    sheet('closed.json')
    archived_sheet=json.loads((db.parent/'closed.json').read_text())
    assert any(m.get('amount')==2400 for p in archived_sheet['pools'] for m in p['statements'])
    assert archived_sheet['payments'][0]['remaining']==0
    assert archived_sheet['calculations'][0]['unpaid']==32500
    assert archived_sheet['calculations'][1]['unpaid'] is None
    assert len(archived_sheet['schedule'])==3
    assert next(x for x in archived_sheet['schedule'] if x['start'].endswith('15:00'))['physical']==str(delivery)
    if follow:
        with opened(db,write=True) as c:
            advance_exercise(c,scope,users['acceptor'],day+'T17:00:00Z')
            remaining=one(c,"""SELECT e.adoption_id FROM energy_trade_effect e WHERE e.pool_id=? AND e.slot_id=?
                AND NOT EXISTS (SELECT 1 FROM energy_trade_effect n WHERE n.prev_id=e.id)""",pool,slot(16))
        deliver(a,14,30)
        deliver(dict(adoption=remaining['adoption_id']),16,18)
        check('all_delivered',[75,0,0,25])
        # One receipt reused only after the prior application was fully reversed.
        assert call('payment',settle)['unpaid_minor']==2500
        more=voucher('payment','final-receipt',15,amount='25',currency='USD')
        assert call('payment',dict(payment=more,bill=bill,amount='25'))['unpaid_minor']==0
        denied(lambda:call('payment',dict(payment=more,bill=bill,amount='0.01')))
        sheet('paid.json')
        with opened(db) as c:
            period=statement(c,context(c,scope,users['writer']),pool,day[:7])
            assert len(period['rows'])==3 and period['amount_minor']==215775
            assert statement(c,context(c,scope,users['writer']),green,day[:7])['amount_minor']==1100
    review=cycle(db,f,scope,pid,users,delivery)
    with opened(db) as c:
        assert legacy==legacy_inventory(c,f['source'])
    return dict(scope=scope,plan=pid,source_mode='synthetic',review=review,balances=log,amount_minor=old['amount_minor'],
                open_after_reversal_minor=32500,final_unpaid_minor=0 if follow else 32500,legacy=legacy,comparison=checkbook,receipts=count,
                difference_minor=[old['difference_minor'],new['difference_minor']],unpaid_minor=payment['unpaid_minor'])


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('forecast',type=Path)
    parser.add_argument('output',type=Path)
    parser.add_argument('--follow',action='store_true')
    args=parser.parse_args()
    if not __debug__:raise ValueError('请启用断言')
    args.output.mkdir(mode=0o700,exist_ok=False)
    db=args.output/'ledger.sqlite3'
    with opened(args.forecast/'isolated.sqlite3') as src,closing(connect(db)) as dst:
        src.backup(dst)
    initialize(db)
    reports.initialize(db)
    result=exercise(db,json.loads((args.forecast/'forecast.json').read_text(encoding='utf-8')),args.follow)
    with opened(db) as c:
        assert not c.execute('PRAGMA foreign_key_check').fetchone()
    (args.output/'ledger.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(result)
