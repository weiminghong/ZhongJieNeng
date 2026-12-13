"""Named fee inputs and explicit allocation of fixed research charges."""
import math


def fees(body,currency):
    rows=body.get('fee_items')
    if rows is None:return None
    if body.get('fee_per_mwh') is not None or body.get('fixed_fee') is not None:raise ValueError('费用明细与汇总费用不能同时填写，以免重复扣费')
    if not isinstance(rows,list) or not rows or len(rows)>30:raise ValueError('请逐项填写费用；无费用时须有明确零值项目')
    clean=[]
    for r in rows:
        if not isinstance(r,dict) or not {'name','basis','rate','allocation','currency','evidence'}<=set(r) or set(r)-{'name','basis','rate','allocation','currency','evidence','inclusion','tax_mode','tax_rate'}:raise ValueError('费用项目字段不完整')
        if not isinstance(r['name'],str) or not 2<=len(r['name'].strip())<=80 or not isinstance(r['evidence'],str) or not 3<=len(r['evidence'].strip())<=1200:raise ValueError('每项费用须有名称和原件或研究假设依据')
        if r['currency']!=currency or r['basis'] not in ('per_mwh','fixed') or type(r['rate']) not in (int,float) or not math.isfinite(r['rate']) or r['rate']<0:raise ValueError('费用须为同币种明确非负数值')
        if r['allocation'] not in (('by_energy','equal_intervals') if r['basis']=='fixed' else ('by_energy',)):raise ValueError('请明确固定费用按电量或按所选区间分配')
        if r.get('inclusion','deduct') not in ('deduct','included','information'):raise ValueError('请选择费用另扣、已含或仅列示')
        if r.get('tax_mode') not in (None,'tax_included','tax_excluded','no_tax'):raise ValueError('请选择费用税额口径')
        if r.get('tax_mode') in ('tax_excluded','tax_included'):
            if type(r.get('tax_rate')) not in (int,float) or not math.isfinite(r['tax_rate']) or not 0<=r['tax_rate']<=1:raise ValueError('请明确有效税率')
        elif r.get('tax_rate') is not None:raise ValueError('填写税率须同时明确含税或未税')
        clean.append({**r,'name':r['name'].strip(),'evidence':r['evidence'].strip()})
    return clean


def allocate(items,quantities):
    if not items:return [None]*len(quantities)
    if any(q is None or q<0 for q in quantities):return [None]*len(quantities)
    total=math.fsum(quantities);result=[0.]*len(quantities)
    for original in items:
        from decimal import Decimal
        item=dict(original)
        rate=Decimal(str(item['rate']))
        if item.get('inclusion','deduct')!='deduct':rate=Decimal(0)
        elif item.get('tax_mode')=='tax_excluded':rate*=1+Decimal(str(item['tax_rate']))
        item['rate']=float(rate)
        if item['basis']=='per_mwh':values=[float(Decimal(str(q))*rate) for q in quantities]
        elif not quantities:return []
        elif item['allocation']=='by_energy' and total==0 and item['rate']!=0:return [None]*len(quantities)
        else:
            weights=[q/total if total else 0. for q in quantities] if item['allocation']=='by_energy' else [1/len(quantities)]*len(quantities)
            values=[item['rate']*w for w in weights]
            values[-1]+=item['rate']-math.fsum(values)
        result=[a+b for a,b in zip(result,values)]
    return result
