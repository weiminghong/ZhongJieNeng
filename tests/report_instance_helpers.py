"""Explicit human-review actions for isolated software fixtures only."""
from cecep_console import energy_report_instances as instances
from cecep_console.energy_store import opened

def approve_all(path,report,actor,access):
    with opened(path) as c:state=instances.workspace(c,report)
    for item in state['items']:
        if item['state']=='approved':continue
        if item.get('judgement',{}).get('kind')=='zero_error' and not item['fields']['conclusion']:
            fields={**item['fields'],'conclusion':'隔离软件样本误差均为零，没有进一步改善空间'}
            result=instances.mutate(path,report['id'],{'item_id':item['id'],'expected_token':item['token'],'operation':'edit','fields':fields,'reason':'显式隔离人工核对零误差样本'},actor,'zero-review-'+report['id']+item['id'],access,operator_name='隔离软件核验人员')
            item=next(x for x in result['instance_review']['items'] if x['id']==item['id'])
        instances.mutate(path,report['id'],{'item_id':item['id'],'expected_token':item['token'],'operation':'approve','reason':''},actor,'approve-'+report['id']+item['id'],access,operator_name='隔离软件核验人员')
    with opened(path) as c:return instances.workspace(c,report)['hash']
