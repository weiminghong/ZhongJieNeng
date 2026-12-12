"""Matched research diagnostics. No change to model state, prediction or decision."""
from copy import deepcopy
from math import ceil, isfinite
from statistics import median, fmean
from .energy_store import digest


def joint_padding(history, *, cutoff, target, minimum):
    """Paired, past-only empirical correction. No exchangeability guarantee.

    Use fixed per-target units normalized by each interval's own positive width.
    A zero-width band cannot be calibrated by rescaling. Preserve it as missing.
    """
    if not 0 < target < 1 or type(minimum) is not int or minimum < 1:
        raise ValueError('请明确联合覆盖目标和历史样本下限')
    seen=set()
    scores=[]
    for r in history:
        if r['end']>cutoff:
            continue
        if r['start'] in seen or not r['origin']<=r['start']<r['end']:
            raise ValueError('校准样本重复或起报越界')
        seen.add(r['start'])
        pair=[]
        for k in ('power','price'):
            lo,hi=r[k]
            x=r[k+'_actual']
            if not all(type(v) in (int,float) and isfinite(v) for v in (x,lo,hi)) or hi<=lo or (k=='power' and x<0):
                break
            pair.append(max(0,lo-x,x-hi)/(hi-lo))
        if len(pair)==2:
            scores.append(max(pair))
    order=ceil((len(scores)+1)*target)
    factor=sorted(scores)[order-1] if len(scores)>=max(minimum,order) else None
    return dict(count=len(scores), excluded=len(seen)-len(scores), factor=factor, target=target,
                cutoff=cutoff, minimum=minimum, protocol='paired_width_expansion_v1', formal_acceptance=False)


def expand(point,padding):
    if padding['cutoff']!=point['origin'] or point['origin']>point['start']:
        raise ValueError('经验区间须与本次起报严格对应')
    if padding['factor'] is None:
        return None
    out={}
    for key in ('power','price'):
        lo,hi=point[key]
        if not all(type(x) in (int,float) and isfinite(x) for x in (lo,hi)) or hi<=lo:
            return None
        extra=padding['factor']*(hi-lo)
        out[key]=[max(0.,lo-extra) if key=='power' else lo-extra,hi+extra]
    return out


def sensitivity(model, root, native, original):
    """Replay the fixed call and replace one input channel with its past median.

    All other inputs and their upstream outputs stay fixed. This is an input
    sensitivity probe, not an additive decomposition or evidence of causality.
    """
    from .energy_joint_native import predict_batch
    from .energy_joint_contract import PROTOCOL, FEATURES
    role=native['role']
    if (native['protocol']!=PROTOCOL or role!=model['manifest']['joint_role'] or
            sorted(native['past_names']+native['future_names'])!=sorted(FEATURES[role])):
        raise ValueError('原始特征、模型或输入协议不匹配')
    inputs={'native_input':native,
            'baseline_values':{r['start']:r['baseline'] for r in original if r.get('baseline') is not None}}
    variants=[inputs]
    names=[]
    for field,labels in [('past_only','past_names'),('past_future','future_names')]:
        if len(native[field])!=len(native[labels]):
            raise ValueError('原始特征列数不匹配')
        for i,feature in enumerate(native[labels]):
            altered=deepcopy(inputs)
            row=altered['native_input'][field][i]
            n=len(native['target_context'])
            if len(row)!=n+(native['horizon'] if field=='past_future' else 0):
                raise ValueError('原始特征时间范围不匹配')
            row[:]=[median(row[:n])]*len(row)
            variants.append(altered)
            names.append(feature)
    results=predict_batch([model]*len(variants),root,variants)
    baseline=results[0]
    if any(r['training_called'] for r in results) or not native['indices']:
        raise ValueError('不得使用训练或空结果进行敏感性评价')
    if len(original)!=len(baseline['future_points']) or any(
            x['start']!=y['start'] or abs(x[k]-y[k])>1e-6
            for x,y in zip(original,baseline['future_points']) for k in ('raw','value','lower','upper')):
        raise ValueError('原始调用未能复现，不能解释本次运行')
    def target(row):
        return row['raw'] if role in ('price_update','price_predeclaration') else row['value']
    shifts=[]
    for name,test in zip(names,results[1:]):
        delta=[{'start':original[i]['start'],'change':target(test['future_points'][i])-target(original[i])} for i in native['indices']]
        shifts.append({'feature':name,'points':delta,'mean_abs_change':fmean(abs(x['change']) for x in delta)})
    return dict(protocol='one_channel_past_median_v1',role=role,model_id=model['id'],input_hash=digest(native),
                training=False,causal_claim=False,original_reproduced=True,
                features=sorted(shifts,key=lambda r:-r['mean_abs_change']))
