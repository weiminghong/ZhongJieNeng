"""Group approval, net holds and atomic activation for isolated trading books."""
from collections import defaultdict
import json
from .energy_trade_orders import offer
from .energy_trade_assessment import assess,evaluate,saved
from .energy_trade_scope import event
from datetime import datetime,timezone,timedelta
from .energy_store import ident,digest,encoded
from .energy_trade_scope import one,reason,scaled,micros,balance,move
from .energy_trade_documents import register,verify
from .energy_workflow import plan_detail
from .energy_simulation_effects import adoption_window


def current(c,pool,slot):
    return c.execute('SELECT * FROM energy_trade_effect WHERE pool_id=? AND slot_id=? ORDER BY seq DESC LIMIT 1',
                     (pool,slot)).fetchone()


def eligible(c,ctx,pid):
    p=plan_detail(c,pid)
    es=one(c,'SELECT * FROM energy_trade_evidence_set WHERE scope_id=? AND bundle_id=?',ctx['id'],p['bundle_id'])
    if p['source_id']!=ctx['source_id'] or p['day']!=ctx['day'] or p['archive'] or p['analysis'].get('material_excluded'):
        raise ValueError('预测与当前办理范围不符')
    if (ctx['environment']!='synthetic' or p['analysis'].get('intent')!='retrospective'
            or not p['analysis'].get('decision_qualification',{}).get('complete_reference')):
        raise ValueError('隔离分组需要完整的重建量价依据')
    if p['analysis'].get('reference_digest')!=digest(p['points']):
        raise ValueError('本版量价已改变，请先重新研判')
    when=datetime(1970,1,1,tzinfo=timezone.utc)+timedelta(microseconds=ctx['clock_us'])
    window=adoption_window(p['points'],p['purpose'],when.isoformat())
    if not window['allowed']:
        raise ValueError(window['reason'])
    return p,es,{micros(x) for x in window['starts']}


def latest(c,pid):
    return c.execute('SELECT * FROM energy_trade_edition WHERE plan_id=? ORDER BY rev DESC LIMIT 1',(pid,)).fetchone()


def draft(c,ctx,actor,ev,b):
    p,es,allowed=eligible(c,ctx,b['plan_id'])
    old=latest(c,p['id'])
    if old and old['set_id']!=es['id']:
        raise ValueError('方案已在另一交易单元编制，请独立另存')
    from .energy_plan_business import _last,DRAFT
    if _last(c,DRAFT,p['id']):
        raise ValueError('原业务草案尚未迁入当前单元，请先核对原占用')
    rev=old['rev'] if old else 0
    if type(b.get('expected_revision'))!=int or b['expected_revision']!=rev:
        raise ValueError('草案已更新，请核对当前版本')
    if 'optimization' in b:
        from .energy_trade_optimizer import optimize
        from decimal import Decimal
        from .energy_runtime import task_access
        query=b['optimization']
        if query['plan_id']!=p['id']:raise ValueError('方案已变化，请重新试算')
        answer=optimize(c,ctx['id'],task_access(actor,role='reader'),query)
        if answer['fingerprint']!=b.get('fingerprint') or not answer['proposal']:
            raise ValueError('试算条件已变化，请重新试算')
        expected=[dict(slot=x['slot'],pool=x['pool'],quantity_mwh=format(Decimal(q).scaleb(-6),'f'))
                  for x,q in zip(query['rows'],answer['proposal']['amounts_wh'],strict=True)]
        if b.get('groups')!=[expected]:
            raise ValueError('试算结果已变动，请重新核对')
    groups=b.get('groups')
    if not isinstance(groups,list) or not groups:
        raise ValueError('请选择至少一组调整')
    seen=set()
    contents=[]
    for group in groups:
        if not isinstance(group,list) or not group:
            raise ValueError('调整组不能为空')
        rows=[]
        changed=False
        for entry in group:
            if not isinstance(entry,dict) or set(entry)-{'pool','slot','quantity_mwh','offer'}:
                raise ValueError('请核对分配行的字段')
            pool,slot=entry['pool'],entry['slot']
            if (pool,slot) in seen:
                raise ValueError('同一合同分配不能分属多个组')
            seen.add((pool,slot))
            t=one(c,'SELECT * FROM energy_trade_slot WHERE id=? AND scope_id=?',slot,ctx['id'])
            limit=balance(c,ctx['id'],pool)
            if t['start_us'] not in allowed or t['start_us']<limit['start_us'] or t['end_us']>limit['end_us']:
                raise ValueError('调整时段已锁定或不在合同有效期内')
            prev=current(c,pool,slot)
            qty=scaled(entry['quantity_mwh'])
            contract=json.loads(one(c,'SELECT original_json FROM energy_trade_doc_rev WHERE id=?',limit['doc_rev_id'])['original_json'])
            if contract.get('fixed_schedule') is True and qty!=(prev['quantity_wh'] if prev else 0):
                raise ValueError('合同分时安排已固定，不能重新分配')
            bid=offer(entry,limit)
            previous=None
            if prev:
                raw=c.execute('SELECT * FROM energy_trade_offer WHERE line_id=?',(prev['line_id'],)).fetchone()
                if raw:previous=dict(quantity_wh=raw['quantity_wh'],bands=json.loads(raw['bands_json']))
            if 'offer' not in entry:
                bid=previous
            changed |= qty!=(prev['quantity_wh'] if prev else 0) or bid!=previous
            rows.append((slot,pool,limit['id'],qty,prev['id'] if prev else None,prev['quantity_wh'] if prev else 0,bid))
        if not changed:
            raise ValueError('本组分配没有变化')
        contents.append(sorted(rows))
    contents.sort()
    h=digest([es['digest'],contents,b['fingerprint']] if 'optimization' in b else [es['digest'],contents])
    if old and old['content_hash']==h:
        raise ValueError('本版内容没有变化')
    edition=ident('edition')
    c.execute('INSERT INTO energy_trade_edition VALUES(?,?,?,?,?,?,?,?)',
              (edition,p['id'],es['id'],rev+1,h,actor,reason(b),ev))
    ids=[]
    for idx,rows in enumerate(contents):
        basis=digest([es['digest'],rows,b['fingerprint']] if 'optimization' in b else [es['digest'],rows])
        if old:
            prior=c.execute("""SELECT d.id FROM energy_trade_group_link l JOIN energy_trade_decision_group d
                ON d.id=l.group_id WHERE l.edition_id=? AND d.basis_hash=?""",(old['id'],basis)).fetchone()
            if prior:
                # Preserve an unchanged group while editing another open decision.
                ids.append(prior[0])
                c.execute('INSERT INTO energy_trade_group_link VALUES(?,?)',(edition,prior[0]))
                continue
        gid=ident('group')
        ids.append(gid)
        c.execute('INSERT INTO energy_trade_decision_group VALUES(?,?,?,?)',(gid,edition,str(idx),basis))
        c.execute('INSERT INTO energy_trade_group_link VALUES(?,?)',(edition,gid))
        for slot,pool,limit,qty,prev,_,bid in rows:
            lid=ident('line')
            c.execute('INSERT INTO energy_trade_item_line VALUES(?,?,?,?,?,?,?)',
                      (lid,gid,slot,pool,limit,qty,prev))
            if bid:
                c.execute('INSERT INTO energy_trade_offer VALUES(?,?,?)',(lid,bid['quantity_wh'],encoded(bid['bands'])))
        assessment=evaluate(c,ctx,p,lines(c,gid),actor)
        if 'optimization' in b:
            assessment['optimization']=dict(query=query,proposal=answer['proposal'],count=answer['count'],
                viable=answer['viable'],fingerprint=answer['fingerprint'])
        event(c,actor,'assessment',gid,assessment)
    if old:
        for r in list(c.execute('''SELECT o.* FROM energy_trade_open o JOIN energy_trade_group_link l
                ON l.group_id=o.group_id WHERE l.edition_id=?''',(old['id'],))):
            if r['group_id'] not in ids:
                if b.get('preserve_open'):
                    raise ValueError('本版仍有已送审的调整组，请先处理或撤回后再改量')
                finish(c,r,'expired','调整依据已更新',actor,ev)
    return dict(edition=edition,revision=rev,groups=ids)


def selected(b):
    ids=b.get('groups')
    if not isinstance(ids,list) or not ids or any(not isinstance(i,str) for i in ids) or len(set(ids))!=len(ids):
        raise ValueError('请明确选择不重复的调整组')
    return sorted(ids)


def lines(c,gid):
    return [dict(x) for x in c.execute('''SELECT l.*,t.start_us,t.end_us,o.quantity_wh AS offer_wh,o.bands_json FROM energy_trade_item_line l
        LEFT JOIN energy_trade_offer o ON o.line_id=l.id
        JOIN energy_trade_slot t ON t.id=l.slot_id WHERE group_id=? ORDER BY l.slot_id,l.pool_id''',(gid,))]


def preview(c,ctx,b,adopting=False):
    edition=one(c,'''SELECT d.* FROM energy_trade_edition d JOIN energy_trade_evidence_set e ON e.id=d.set_id
        WHERE d.id=? AND e.scope_id=?''',b['edition'],ctx['id'])
    p,es,allowed=eligible(c,ctx,edition['plan_id'])
    newest=latest(c,p['id'])
    if adopting:
        one(c,'SELECT id FROM energy_trade_submission WHERE id=? AND edition_id=?',b['submission'],edition['id'])
    elif edition['id']!=newest['id']:
        raise ValueError('分组版本已更新，请核对本次变动')
    selected_rows=[]
    needs=defaultdict(int)
    caps={}
    adjustments=defaultdict(int)
    for gid in selected(b):
        one(c,'SELECT * FROM energy_trade_group_link WHERE edition_id=? AND group_id=?',edition['id'],gid)
        one(c,'SELECT * FROM energy_trade_group_link WHERE edition_id=? AND group_id=?',newest['id'],gid)
        totals=defaultdict(lambda:[0,0])
        group=lines(c,gid)
        for x in group:
            slot,pool=x['slot_id'],x['pool_id']
            if x['start_us'] not in allowed:
                raise ValueError('所选组包含已锁定时段，请重新编制')
            old=current(c,pool,slot)
            if (old['id'] if old else None)!=x['prev_id']:
                raise ValueError('该时段生效安排已变化')
            if old and c.execute("""SELECT 1 FROM energy_trade_allocation WHERE effect_id=?
                    GROUP BY line_id HAVING sum(quantity_wh)>0""",(old['id'],)).fetchone():
                raise ValueError('已有执行记录，请先核对撤回或冲正凭证')
            lock=c.execute('''SELECT o.* FROM energy_trade_open o JOIN energy_trade_item_line l ON o.group_id=l.group_id
                WHERE l.slot_id=? AND l.pool_id=?''',(slot,pool)).fetchone()
            if adopting:
                if not lock or lock['group_id']!=gid or lock['state']!='approved' or lock['submission_id']!=b['submission']:
                    raise ValueError('请先完成本批次所选组的审核')
            elif lock:
                raise ValueError('该时段已经送审')
            x['old_wh']=old['quantity_wh'] if old else 0
            totals[pool][0]+=x['old_wh']
            totals[pool][1]+=x['quantity_wh']
        holds=[]
        for pool,(before,after) in sorted(totals.items()):
            limit=balance(c,ctx['id'],pool)
            if any(x['limit_rev_id']!=limit['id'] for x in group if x['pool_id']==pool):
                raise ValueError('合同已补正，请更新受影响分组')
            reserve=max(0,after-before)
            needs[pool]+=0 if adopting else reserve
            if needs[pool]>limit['available_wh'] and (needs[pool] or after>=before):
                raise ValueError('合同可用余额不足，请调整分配')
            holds.append(dict(pool=pool,limit=limit['id'],old=before,new=after,reserve=reserve,available=limit['available_wh']))
        facts=assess(c,p,group)
        assessment=saved(c,gid)
        trial=(assessment or {}).get('optimization')
        if trial:
            for line in trial['query']['rows']:
                slot=line['slot']
                cap=scaled(line['cap_mwh'])
                caps[slot]=min(caps.get(slot,cap),cap)
        for x in group:
            if balance(c,ctx['id'],x['pool_id'])['resource_kind']=='physical':
                adjustments[x['slot_id']]+=x['quantity_wh']-x['old_wh']
        selected_rows.append(dict(group=gid,lines=group,holds=holds,facts=facts,assessment=assessment))
    for slot,cap in caps.items():
        existing=one(c,"""SELECT coalesce(sum(e.quantity_wh),0) AS q FROM energy_trade_effect e
            JOIN energy_trade_pool p ON p.id=e.pool_id WHERE e.slot_id=? AND p.resource_kind='physical'
            AND NOT EXISTS(SELECT 1 FROM energy_trade_effect newer WHERE newer.prev_id=e.id)""",slot)['q']
        if existing+adjustments[slot]>cap:
            raise ValueError('现有分配已变化，超出试算上限，请重新比较')
    return dict(groups=selected_rows,token=digest([ctx['id'],ctx['principal'],ctx['clock_us'],edition['id'],b.get('submission'),adopting,selected_rows]))


def checked(c,ctx,b,adopting=False):
    result=preview(c,ctx,b,adopting)
    if b.get('confirmed') is not True or result['token']!=b.get('token'):
        raise ValueError('请核对本次变动和最新额度后明确确认')
    return result['groups']


def submit(c,ctx,actor,ev,b):
    groups=checked(c,ctx,b)
    sid=ident('submission')
    c.execute('INSERT INTO energy_trade_submission VALUES(?,?,?,?)',(sid,b['edition'],actor,ev))
    ids={}
    for g in groups:
        sub=ident('submitted')
        ids[g['group']]=sub
        c.execute('INSERT INTO energy_trade_sub_group VALUES(?,?,?)',(sub,sid,g['group']))
        c.execute("INSERT INTO energy_trade_review_event VALUES(?,1,'submitted',?,?,?)",(sub,reason(b),actor,ev))
        for h in g['holds']:
            hid=ident('hold')
            c.execute('INSERT INTO energy_trade_hold VALUES(?,?,?,?,?,?,?,?)',
                      (hid,sub,h['pool'],h['limit'],h['old'],h['new'],h['reserve'],min(x['start_us'] for x in g['lines'])))
            move(c,h['pool'],'reserved',h['reserve'],ev,hold=hid)
    return dict(submission=sid,submitted=ids)


def finish(c,s,state,why,actor,ev):
    c.execute('INSERT INTO energy_trade_review_event VALUES(?,?,?,?,?,?)',(s['id'],s['rev']+1,state,why,actor,ev))
    if state!='approved':
        for h in c.execute('SELECT * FROM energy_trade_hold WHERE sub_group_id=?',(s['id'],)):
            move(c,h['pool_id'],'reserved',-h['reserved_wh'],ev,hold=h['id'])


def expire(c,ctx,actor,ev,pool=None):
    for s in list(c.execute('''SELECT DISTINCT o.* FROM energy_trade_open o JOIN energy_trade_hold h ON h.sub_group_id=o.id
        JOIN energy_trade_pool p ON p.id=h.pool_id WHERE p.scope_id=? AND (h.expires_us<=? OR p.id=?)''',
        (ctx['id'],ctx['clock_us'],pool))):
        finish(c,s,'expired','合同版本变化或时段到期',actor,ev)


def participated(c,actor,gid):
    return c.execute('''SELECT 1 FROM energy_trade_edition d JOIN energy_trade_group_link l
        ON l.edition_id=d.id WHERE d.author=? AND l.group_id=?''',(actor,gid)).fetchone() is not None


def decide(c,ctx,actor,ev,b,withdraw=False):
    s=one(c,'''SELECT o.*,d.plan_id,t.submitted_by FROM energy_trade_open o JOIN energy_trade_submission t ON t.id=o.submission_id
        JOIN energy_trade_edition d ON d.id=t.edition_id JOIN energy_trade_evidence_set e ON e.id=d.set_id
        WHERE o.id=? AND e.scope_id=?''',b['submitted'],ctx['id'])
    if s['rev']!=b['expected_revision']:
        raise ValueError('审核状态已变化')
    if withdraw:
        if s['submitted_by']!=actor:
            raise PermissionError('仅送审人可撤回')
        state='withdrawn'
    else:
        if actor==s['submitted_by'] or participated(c,actor,s['group_id']):
            raise PermissionError('请由未参与该组编制的人员复核')
        state=b['decision']
        if s['state']!='submitted' or state not in ('approved','returned','rejected'):
            raise ValueError('当前状态不接受该审核结论')
    finish(c,s,state,reason(b),actor,ev)
    return dict(state=state)


def adopt(c,ctx,actor,ev,b):
    groups=checked(c,ctx,b,True)
    sid=b['submission']
    one(c,'SELECT id FROM energy_trade_submission WHERE id=? AND edition_id=?',sid,b['edition'])
    aid=ident('batch')
    reviews=[one(c,"""SELECT r.* FROM energy_trade_review_event r JOIN energy_trade_sub_group s
        ON s.id=r.sub_group_id WHERE s.submission_id=? AND s.group_id=? AND r.state='approved'""",
        sid,g['group']) for g in groups]
    for review in reviews:
        for grant in ('read','review'):
            permission=one(c,"""SELECT allowed,event_id FROM energy_trade_grant_event WHERE scope_id=? AND principal=?
                AND permission=? ORDER BY event_id DESC LIMIT 1""",ctx['id'],review['actor'],grant)
            if not permission['allowed'] or permission['event_id']>review['event_id']:
                raise PermissionError('审核人授权已变化，须重新送审')
    snapshot=dict(groups=groups,reason=reason(b),reviews=reviews,edition=b['edition'],source_mode=ctx['environment'])
    c.execute('INSERT INTO energy_trade_adoption VALUES(?,?,?,?,?,?)',(aid,sid,actor,digest(snapshot),encoded(snapshot),ev))
    effects=[]
    for g in groups:
        sub=one(c,'SELECT * FROM energy_trade_open WHERE submission_id=? AND group_id=?',sid,g['group'])
        c.execute('INSERT INTO energy_trade_adopt_group VALUES(?,?)',(sub['id'],aid))
        finish(c,sub,'adopted',reason(b),actor,ev)
        for line in g['lines']:
            slot,pool=line['slot_id'],line['pool_id']
            prev=current(c,pool,slot)
            eid=ident('effect')
            c.execute('INSERT INTO energy_trade_effect VALUES(?,?,?,?,?,?,?,?,?)',
                      (eid,slot,pool,prev['seq']+1 if prev else 1,line['prev_id'],line['quantity_wh'],line['id'],aid,ev))
            move(c,pool,'committed',line['quantity_wh']-line['old_wh'],ev,effect=eid)
            effects.append(eid)
    return dict(adoption=aid,effects=effects)


COMMANDS=dict(register=register,verify=verify,draft=draft,submit=submit,review=decide,
              withdraw=lambda *args:decide(*args,withdraw=True),adopt=adopt)
