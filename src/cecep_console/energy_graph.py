"""Actual business and citation adjacency, not inferred policy/entity relations."""
import json
from .energy_workflow import plan_detail
from .energy_store import source


def adjacency(c,pid):
    p=plan_detail(c,pid);s=source(c,p['source_id']);nodes={};edges=[]
    def node(oid,kind,name,**facts):
        nodes[oid]={'id':oid,'kind':kind,'name':name,**facts}
    def edge(a,b,relation,**facts):
        edges.append({'source':a,'target':b,'relation':relation,**facts})
    node(s['id'],'source',s['metadata']['name'],day_basis='UTC')
    node(p['id'],'plan','量价研究方案 · 第'+str(p['version'])+'版',day=p['day'],mode=p['mode'])
    for module,rid in p['runs'].items():
        if not rid:continue
        r=c.execute('SELECT r.*,m.name FROM energy_run r JOIN energy_model m ON m.id=r.model_id WHERE r.id=?',(rid,)).fetchone()
        if not r:continue
        node(r['model_id'],'model',r['name']);node(rid,'prediction',r['name']+' · 保存输出',origin=r['origin'],cutoff_role='研究重建截止，非原发布时间' if r['origin']=='recorded' else '实际输入截止')
        edge(s['id'],rid,'资料版本');edge(r['model_id'],rid,'模型版本');edge(rid,pid,'方案固定引用')
        if r['origin']=='inference':
            for oid in json.loads(r['input_json']).get('snapshots',[]):
                snap=c.execute('SELECT start_at FROM energy_feature_snapshot WHERE id=?',(oid,)).fetchone()
                if snap:
                    node(oid,'execution_input',snap['start_at'][11:16]+' · 固定执行输入');edge(s['id'],oid,'输入来源版本');edge(oid,rid,'实际调用输入（研究）')
        if r['baseline_id']:
            edge(r['baseline_id'],rid,'原基线加回')
    if p['parent_id']:
        node(p['parent_id'],'plan','前一人工版本');edge(p['parent_id'],pid,'追加新版本')
    if p['archive']:
        aid='archive:'+pid;node(aid,'archive','固定归档',at=p['archive']['created_at']);edge(pid,aid,'确认归档')
        for review in p['reviews']:
            node(review['id'],'review','同点实绩复盘',counts={k:review['metrics'][k]['count'] for k in ('pv','price')},target_counts={k:v['count'] for k,v in review['metrics'].get('targets',{}).items()});edge(aid,review['id'],'固定共同区间')
            e=review['experience']
            if e:
                node(e['id'],'experience','已确认研究案例',conclusion=e['kind']);edge(review['id'],e['id'],'人工确认意见')
                for used in c.execute('SELECT * FROM energy_experience_use WHERE experience_id=?',(e['id'],)):
                    if used['plan_id'] not in nodes:node(used['plan_id'],'plan','后续研究方案')
                    edge(e['id'],used['plan_id'],'案例参考' if used['decision']=='used' else '排除案例',reason=used['reason'],automatic_adoption=False)
    for f in p['evidence']:
        if f.get('kind')!='project_document' or not f.get('document_id'):continue
        node(f['document_id'],'document',f['name'],role='项目要求，不是官方市场规则')
        node(f['clause_id'],'clause',f.get('source_location','原文摘录'));edge(f['document_id'],f['clause_id'],'原文所属');edge(f['clause_id'],pid,'研究依据引用')
    return {'nodes':list(nodes.values()),'edges':edges,'scope':'business_foreign_keys_and_grounded_citations','official_rule_execution':False,'inferred_document_relations':False}
