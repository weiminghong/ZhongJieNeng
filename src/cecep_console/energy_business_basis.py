"""Compare immutable price anchors with selected cleared positions."""
import math

def issues(p,draft,starts=None):
    if p['purpose']!='intraday' or not draft:return []
    from .energy_business_terms import position
    result=[]
    for point in p['points']:
        if starts is not None and point['start'] not in starts:continue
        fixed=position(draft,point);anchor=point.get('price_anchor') or {}
        if fixed['day_price'] is None:continue
        if anchor.get('kind')=='cleared_day_ahead':
            price=anchor.get('value')
            if type(price) not in (int,float) or not math.isclose(price,fixed['day_price'],rel_tol=0,abs_tol=1e-8):
                result.append({'start':point['start'],'name':'日前持仓与实时参考的价格基准不一致','reason':'请核对对应节点、产品、出清版本和币种后重新绑定，当前预估未合并','anchor':price,'position_price':fixed['day_price'],'record_ids':fixed['record_ids']})
    return result

def require(p,draft,starts=None):
    found=issues(p,draft,starts)
    if found:raise ValueError(found[0]['start'][11:16]+' UTC：'+found[0]['name']+'。'+found[0]['reason'])

