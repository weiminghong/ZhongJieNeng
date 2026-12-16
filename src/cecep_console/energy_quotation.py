"""Piecewise bid curves are explicit decisions, separate from forecast prices."""
from .energy_store import opened,action,remember,command_result,ident,now
from .energy_contracts import finite,instant

def save(path,pid,body,actor,key):
    if set(body)-{'business_draft_id','curves','reason'} or not isinstance(body.get('reason'),str) or not 3<=len(body['reason'].strip())<=1200:raise ValueError('请填写分段报价的来源与保存理由')
    payload={'operation':'business_quote_curve_v1','plan_id':pid,'body':body}
    with opened(path,write=True) as c:
        prior=command_result(c,key,actor,payload)
        if prior:return prior
        from .energy_plan_business import current,_plan,_content,DRAFT
        p=_plan(c,pid);state=current(c,pid);d=state['draft']
        if not d or d['id']!=body.get('business_draft_id') or not state['editable']:raise ValueError('请选择当前未归档业务草案')
        curves=body.get('curves');rows={r['start']:r for r in d['body']['rows']};seen=set();clean=[]
        if not isinstance(curves,list) or not 1<=len(curves)<=len(rows):raise ValueError('请逐个选择本草案原生区间')
        old={r['start']:r for r in d['body'].get('quote_curves',[])}
        for curve in curves:
            if not isinstance(curve,dict) or set(curve)!={'start','segments'}:raise ValueError('报价曲线须包含时段和明确分段')
            start=instant(curve['start']);segments=curve['segments']
            if start not in rows or start in seen or not isinstance(segments,list) or not 1<=len(segments)<=10:raise ValueError('报价时段重复、超范围或分段数量无效')
            seen.add(start);parts=[]
            for segment in segments:
                if not isinstance(segment,dict) or set(segment)!={'quantity','price'}:raise ValueError('每段须明确电量和报价')
                q,price=finite(segment['quantity']),finite(segment['price'])
                if q<0:raise ValueError('分段电量不可为负数')
                parts.append({'quantity':q,'price':price})
            if any(b['price']<a['price'] for a,b in zip(parts,parts[1:])):raise ValueError('卖出研究报价各段价格须不下降')
            if rows[start].get('quantity') is None or abs(sum(r['quantity'] for r in parts)-rows[start]['quantity'])>1e-8:raise ValueError('分段电量合计必须等于本小时草案报量')
            from .energy_business_profiles import component
            profile=component(d['body'],'quotation').get('values',{})
            if any(profile.get('quote_floor',r['price'])>r['price'] or profile.get('quote_cap',r['price'])<r['price'] for r in parts):raise ValueError('分段报价超出当前任务明确的上下限')
            value={'start':start,'segments':parts}
            if p.get('simulation') and start<=p['simulation']['current_business_time'] and value!=old.get(start):raise ValueError('已开始时段的报价曲线不能修改')
            clean.append(value)
        if p.get('simulation') and any(s<=p['simulation']['current_business_time'] and s not in seen for s in old):raise ValueError('过去区间的报价曲线不能删除')
        clean.sort(key=lambda x:x['start'])
        if clean==d['body'].get('quote_curves'):raise ValueError('报价内容未变化')
        normalized={**d['body'],'quote_curves':clean,'quote_curve_stale':False};normalized.pop('optimization',None);new={k:v for k,v in d.items() if k not in ('at','event_id')}
        new.update(id=ident('business_draft'),revision=d['revision']+1,body=normalized,created_at=now(),reason=body['reason'].strip(),content_hash=_content(p,normalized,d['contract'],d.get('site_binding')))
        from .energy_contract_ledger import check,allocation_state
        check(c,p,new);action(c,actor,DRAFT,pid,new);allocation_state(c,p,new,'reserved',actor,body['reason'].strip())
        result={'business_draft_id':new['id'],'revision':new['revision'],'requires_reassessment':True,'market_submission_performed':False};remember(c,key,actor,payload,result);return result
