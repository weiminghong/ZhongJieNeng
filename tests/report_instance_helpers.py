"""Explicit human-review actions for isolated software fixtures only."""
from cecep_console import energy_report_instances as instances
from cecep_console.energy_store import opened

def approve_all(path,report,actor,access):
    with opened(path) as c:state=instances.workspace(c,report)
    for item in state['items']:
        if item['state']=='approved':continue
        instances.mutate(path,report['id'],{'item_id':item['id'],'expected_token':item['token'],'operation':'approve','reason':''},actor,'approve-'+report['id']+item['id'],access,operator_name='隔离软件核验人员')
    with opened(path) as c:return instances.workspace(c,report)['hash']
