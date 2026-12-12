"""Compare immutable price anchors with selected cleared positions."""
import math

def issues(p,draft,starts=None):
    if p['purpose']!='intraday' or not draft:return []
    from .energy_business_terms import position
    from .energy_business_evidence import points
    mapping=draft['body'].get('object_mapping',{}).get('values',{})
    result=[]
    for point in p['points']:
        if starts is not None and point['start'] not in starts:continue
        fixed=position(draft,point);anchor=point.get('price_anchor') or {}
        for entry in draft['body'].get('commitments',[]):
            record=entry['record']
            if not any(r['start']==point['start'] and r['end']==point['end'] for r in points(record)):continue
            declared=record.get('market_scope',{})
            if mapping and declared and any(declared[k]!=mapping[v] for k,v in [('market','market'),('trading_unit','trading_unit'),('node','market_node')]):
                result.append({'start':point['start'],'name':'日前持仓的市场或节点与方案映射不一致','reason':'请重新选择同交易单元和节点的原件','record_ids':[record['id']]})
            if p.get('mode')=='strict' and not declared:result.append({'start':point['start'],'name':'日前原件缺市场产品范围','reason':'严格业务须补齐市场、单元、节点和产品','record_ids':[record['id']]})
            if declared and declared['product']!='day_ahead':result.append({'start':point['start'],'name':'持仓原件不属于日前产品','reason':'请选择对应日前出清产品','record_ids':[record['id']]})
        if fixed['day_price'] is None:continue
        if anchor.get('kind')=='cleared_day_ahead':
            price=anchor.get('value')
            if type(price) not in (int,float) or not math.isclose(price,fixed['day_price'],rel_tol=0,abs_tol=1e-8):
                result.append({'start':point['start'],'name':'日前持仓与实时参考的价格基准不一致','reason':'请核对对应节点、产品、出清版本和币种后重新绑定，当前预估未合并','anchor':price,'position_price':fixed['day_price'],'record_ids':fixed['record_ids']})
    return result

def require(p,draft,starts=None):
    found=issues(p,draft,starts)
    if found:raise ValueError(found[0]['start'][11:16]+' UTC：'+found[0]['name']+'。'+found[0]['reason'])

