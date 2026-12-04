"""Business RAG excludes development requirements and project applications."""
from __future__ import annotations
import json
import os
from .energy_store import opened,source,location,encoded
from .knowledge_core import Access,search
from .storage import Store


def knowledge_path():
    return os.environ.get('CECEP_ENERGY_KNOWLEDGE_DB_PATH',str(location().parent/'energy_knowledge.sqlite3'))


def import_project_documents(*args,**kwargs):
    raise ValueError('项目书、申报书和演示材料禁止导入业务知识库')


def reindex_project_documents(*args,**kwargs):
    raise ValueError('开发资料业务索引已取消，不允许重新接入')


def retrieve(path,sid,question,*,mode,cutoff,access=None,knowledge_db=None):
    from .energy_contracts import instant
    if mode not in ('strict','reconstruction'):raise ValueError('请选择历史研究或严格事前核验')
    if mode=='strict':cutoff=instant(cutoff)
    with opened(path) as c:
        source(c,sid)
        blocked={r[0] for r in c.execute('SELECT knowledge_version_id FROM energy_project_document')}
        official=[dict(r) for r in c.execute("SELECT * FROM energy_document WHERE source_id=? AND market='CAISO'",(sid,)) if r['knowledge_version_id'] not in blocked]
    access=access or Access(environments=('research',),scopes=('energy_project',))
    if not official:return {'facts':[],'documents':[],'channels':[],'gaps':['尚无绑定的业务规则资料；不影响已有量价分析'],'official_rules':0}
    bindings={r['knowledge_version_id'] for r in official}
    with Store(knowledge_db or knowledge_path(),readonly=True) as store:
        result=search(store,question,access,region='NP15',market='CAISO',environment='research',knowledge_at=cutoff if mode=='strict' else None,limit=8,version_ids=bindings)
        facts=[]
        for hit in result.get('hits',[]):
            if hit['version_id'] not in bindings:continue
            facts.append({'id':'document-'+hit['clause_id'],'kind':'policy_reference','name':hit['citation'].get('title',hit.get('heading','业务原文')),'text':hit['text'][:900],'value':None,'unit':'','start':None,'clause_id':hit['clause_id'],'anchor':hit.get('anchor'),'official_market_rule':True,'source_location':hit.get('heading','业务条款'),'use':'条款引用仍需独立核验适用性'})
    return {'facts':facts,'documents':[],'channels':result.get('retrieval_trace',{}).get('channels',[]),'gaps':result.get('retrieval_trace',{}).get('gaps',[]),'official_rules':len(official)}


def withdraw_requirement_materials(path=None,knowledge_db=None):
    """Remove all active publication eligibility for known requirement imports."""
    from .knowledge_core import publish,version_state
    from .energy_store import action,digest
    with opened(path) as c:versions=sorted({r[0] for r in c.execute('SELECT knowledge_version_id FROM energy_project_document')})
    access=Access(principal='system:business-material-exclusion',environments=('research',),scopes=('energy_project',))
    states=[]
    if versions:
        with Store(knowledge_db or knowledge_path()) as store:
            for vid in versions:
                state=version_state(store,vid)
                if state=='published':
                    publish(store,vid,'withdraw',access.principal,'按用户要求撤出开发需求材料的全部业务检索与引用资格','exclude-development-material:'+vid,access)
                    state='withdrawn'
                states.append({'version_id':vid,'state':state})
    with opened(path,write=True) as c:
        key='business-material-exclusion:'+digest(versions)
        if not c.execute('SELECT 1 FROM energy_action WHERE kind=? AND object_id=?',('development_materials_excluded',key)).fetchone():
            action(c,access.principal,'development_materials_excluded',key,{'version_count':len(versions),'policy':'business_materials_only_v1'})
    return {'excluded_versions':len(versions),'publication_states':states,'business_use_allowed':False}


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser();parser.add_argument('--exclude-development-materials',action='store_true',required=True);parser.add_argument('--db');parser.add_argument('--knowledge-db');args=parser.parse_args()
    print(encoded(withdraw_requirement_materials(args.db,args.knowledge_db)))
