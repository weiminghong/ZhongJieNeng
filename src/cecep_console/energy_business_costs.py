"""Named fee inputs and explicit allocation of fixed research charges."""
import math


def fees(body,currency):
    rows=body.get('fee_items')
    if rows is None:return None
    if body.get('fee_per_mwh') is not None or body.get('fixed_fee') is not None:raise ValueError('费用明细与汇总费用不能同时填写，以免重复扣费')
    if not isinstance(rows,list) or not rows or len(rows)>30:raise ValueError('请逐项填写费用；无费用时须有明确零值项目')
    clean=[]
    for r in rows:
        if not isinstance(r,dict) or set(r)!={'name','basis','rate','allocation','currency','evidence'}:raise ValueError('费用项目字段不完整')
        if not isinstance(r['name'],str) or not 2<=len(r['name'].strip())<=80 or not isinstance(r['evidence'],str) or not 3<=len(r['evidence'].strip())<=1200:raise ValueError('每项费用须有名称和原件或研究假设依据')
        if r['currency']!=currency or r['basis'] not in ('per_mwh','fixed') or type(r['rate']) not in (int,float) or not math.isfinite(r['rate']) or r['rate']<0:raise ValueError('费用须为同币种明确非负数值')
        if r['allocation'] not in (('by_energy','equal_intervals') if r['basis']=='fixed' else ('by_energy',)):raise ValueError('请明确固定费用按电量或按所选区间分配')
        clean.append({**r,'name':r['name'].strip(),'evidence':r['evidence'].strip()})
    return clean


def allocate(items,quantities):
    if not items:return [None]*len(quantities)
    if any(q is None or q<0 for q in quantities):return [None]*len(quantities)
    total=math.fsum(quantities);result=[0.]*len(quantities)
    for item in items:
        if item['basis']=='per_mwh':values=[q*item['rate'] for q in quantities]
        elif not quantities:return []
        elif item['allocation']=='by_energy' and total==0 and item['rate']!=0:return [None]*len(quantities)
        else:
            weights=[q/total if total else 0. for q in quantities] if item['allocation']=='by_energy' else [1/len(quantities)]*len(quantities)
            values=[item['rate']*w for w in weights]
            values[-1]+=item['rate']-math.fsum(values)
        result=[a+b for a,b in zip(result,values)]
    return result
