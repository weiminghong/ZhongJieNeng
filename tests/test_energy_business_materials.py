"""The removed development documents cannot re-enter any business path."""
import json,os,unittest
from unittest.mock import patch
from tests import test_energy_workflow as fixtures
from cecep_console.energy_store import opened,encoded,ident,now
from cecep_console.energy_business_materials import business_result
from cecep_console.energy_workflow import plan_detail,mutate,create_plan
from cecep_console.energy_knowledge import retrieve,withdraw_requirement_materials
from cecep_console.knowledge_core import Access,upload,publish,version_state
from cecep_console.storage import Store
from cecep_console import energy_agent,energy_rules,energy_strategies


class BusinessMaterialTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.EnergyFlow();self.f.setUp();self.actor=self.f.actor;self.access=Access(principal=self.actor)
        self.kdb=self.f.root/'knowledge.sqlite3'
        self.env=patch.dict(os.environ,{'CECEP_ENERGY_KNOWLEDGE_DB_PATH':str(self.kdb),'CECEP_KNOWLEDGE_ROOT':str(self.f.root/'originals'),'CECEP_KNOWLEDGE_EMBED_BACKEND':'','CECEP_KNOWLEDGE_EMBED_MODEL':''});self.env.start()
    def tearDown(self):self.env.stop();self.f.tearDown()

    def document(self,project=True):
        with Store(self.kdb) as s:
            s.initialize();meta={'title':'显式开发需求夹具' if project else '显式业务规则夹具','issuer':'software fixture','document_number':'','source_url':'','published_at':None,'effective_from':'2024-01-01','effective_to':None,'region':'NP15','market':'CAISO','scope':'energy_project','authority':'unverified' if project else 'official','environment':'research','visibility':'internal'}
            r=upload(s,meta,'fixture.txt','显式软件测试：功率电价来源核对。'.encode(),self.actor,'仅软件测试资料',ident('upload'),self.access);vid=r['version']['id']
            for cmd in ('submit','approve','publish'):publish(s,vid,cmd,self.actor,'显式软件资料流程',ident('publication'),self.access,confirmed=True)
        did=ident('document')
        with opened(self.f.db,write=True) as c:
            if project:c.execute('INSERT INTO energy_project_document VALUES(?,?,?,?,?)',(did,self.f.sid,vid,meta['title'],encoded({'role':'project_requirement'})))
            else:c.execute('INSERT INTO energy_document VALUES(?,?,?,?,?,?,?)',(did,self.f.sid,vid,'official_rule','CAISO',None,'{}'))
        return did,vid

    def test_requirement_rag_empty_and_business_original_still_retrievable(self):
        did,vid=self.document()
        for mode in ('strict','reconstruction'):
            r=retrieve(self.f.db,self.f.sid,'功率 电价',mode=mode,cutoff=self.f.body['cutoff']);self.assertEqual(r['facts'],[]);self.assertEqual(r['documents'],[])
        with opened(self.f.db,write=True) as c:
            c.execute('INSERT INTO energy_document VALUES(?,?,?,?,?,?,?)',(ident('copied_binding'),self.f.sid,vid,'official_rule','CAISO',None,'{}'))
        self.assertEqual(retrieve(self.f.db,self.f.sid,'功率',mode='reconstruction',cutoff=self.f.body['cutoff'])['facts'],[])
        self.document(project=False)
        r=retrieve(self.f.db,self.f.sid,'功率 电价',mode='reconstruction',cutoff=self.f.body['cutoff'])
        self.assertTrue(r['facts']);self.assertTrue(all(f['kind']=='policy_reference' for f in r['facts']))

    def test_withdraw_all_requirement_versions_is_idempotent(self):
        _,vid=self.document();first=withdraw_requirement_materials(self.f.db,self.kdb);again=withdraw_requirement_materials(self.f.db,self.kdb)
        self.assertEqual(first,again);self.assertFalse(first['business_use_allowed'])
        with Store(self.kdb,readonly=True) as s:self.assertEqual(version_state(s,vid),'withdrawn')
        with opened(self.f.db) as c:self.assertEqual(c.execute("SELECT count(*) FROM energy_action WHERE kind='development_materials_excluded'").fetchone()[0],1)

    def test_old_plan_text_is_inactive_and_cannot_be_archived(self):
        first=self.f.plan()
        with opened(self.f.db,write=True) as c:
            row=dict(c.execute('SELECT * FROM energy_plan WHERE id=?',(first,)).fetchone());old=json.loads(row['evidence_json']);old.append({'id':'old-requirement','kind':'project_document','name':'科技创新项目申请书','text':'不应参与业务的材料','start':None,'value':None,'unit':''});row.update(id=ident('plan'),family_id=ident('family'),evidence_json=encoded(old));c.execute('INSERT INTO energy_plan VALUES('+','.join('?' for _ in row)+')',list(row.values()));pid=row['id']
        with opened(self.f.db) as c:p=plan_detail(c,pid)
        self.assertTrue(p['analysis']['material_excluded']);self.assertFalse(any(f['kind']=='project_document' for f in p['evidence']));self.assertEqual(p['points'],self.f.details(first)['points'])
        with self.assertRaisesRegex(ValueError,'开发资料'):mutate(self.f.db,'archive',pid,{**self.f.body,'reason':'不能继续确认旧材料','confirmed':True},self.actor,'forbidden-archive')

    def test_cached_agent_outcome_cannot_be_used_for_new_plan(self):
        body={k:self.f.body[k] for k in ('source_id','day','cutoff','mode','context_key','purpose')};body.update(skill='plan_research',question='核对现有量价数据')
        rid=energy_agent.start(self.f.db,body,self.actor,'old-contaminated-run',self.access)
        raw={'status':'succeeded','analysis':{'mode':'llm_assisted','status':'succeeded','summary':'旧开发材料文字','recommendations':[],'risks':[],'counterview':[]},'evidence':[{'id':'old-doc','kind':'project_document','name':'开发材料','text':'不应参与','value':None,'unit':'','start':None}],'agent':{}}
        with opened(self.f.db,write=True) as c:c.execute('INSERT INTO energy_agent_outcome VALUES(?,?,?,?)',(rid,now(),'succeeded',encoded(raw)))
        r=energy_agent.execute(self.f.db,rid,self.access);self.assertEqual(r['status'],'failed');self.assertEqual(r['evidence'],[])
        view=energy_agent.get_result(self.f.db,rid,self.actor,self.access);self.assertEqual(view['status'],'failed');self.assertFalse(view['can_save_draft'])
        with self.assertRaises(ValueError):create_plan(self.f.db,{**self.f.body,'agent_run_id':rid},self.actor,'no-legacy-result',access=self.access)

    def test_requirement_cannot_be_relabelled_or_used_as_strategy(self):
        did,_=self.document()
        self.assertEqual(energy_rules.catalog(self.f.db,self.f.sid,access=self.access)['documents'],[])
        with self.assertRaises(ValueError):energy_rules.classify_knowledge(self.f.db,{'source_id':self.f.sid,'project_document_id':did,'role':'official_market_rule','reason':'禁止开发资料改名'},self.actor,'relabel-project',self.access)
        self.assertEqual(business_result({'status':'succeeded','analysis':{},'evidence':[{'kind':'policy_reference','name':'科技创新项目申请书-交易智能体.docx'}]})['status'],'failed')


if __name__=='__main__':unittest.main()
