"""Software-only instance review, immutable revisions and archive guards."""
import json,unittest
from tests import test_energy_period_report as fixtures
from tests.report_instance_helpers import approve_all
from cecep_console import energy_period_report as reports
from cecep_console import energy_report_instances as instances
from cecep_console.energy_store import opened,digest
from cecep_console.knowledge_core import Access

class InstanceTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.PeriodReportTests(methodName='runTest');self.f.setUp();self.p=self.f.generate();self.path=self.f.f.db;self.actor=self.f.f.actor;self.access=self.f.access
    def tearDown(self):self.f.tearDown()
    def state(self):
        with opened(self.path) as c:return instances.workspace(c,reports.detail(c,self.p['id']))
    def command(self,item,operation,key,**extra):
        return instances.mutate(self.path,self.p['id'],{'item_id':item['id'],'expected_token':item['token'],'operation':operation,'reason':'',**extra},self.actor,key,self.access,operator_name='隔离测试审核人')
    def test_revision_keeps_originals_and_only_invalidates_changed_item(self):
        original=digest(self.p['body']);items=self.state()['items'];self.command(items[0],'approve','first-approval');self.command(items[1],'approve','second-approval')
        before=self.state();item=before['items'][0]
        fields={**item['fields'],'conclusion':'显式软件测试的人工修订结论','cause':'原始原因资料待核对','action':'继续核对同目标实绩'}
        self.command(item,'edit','human-revision',fields=fields,reason='补充人工核验意见')
        after=self.state();self.assertEqual(after['items'][0]['state'],'pending');self.assertEqual(after['items'][1]['state'],'approved')
        self.assertEqual(after['items'][0]['revision'],1);self.assertEqual(after['items'][0]['fields'],fields);self.assertEqual(after['items'][0]['original_fields'],items[0]['fields'])
        self.assertEqual(after['items'][0]['facts'],items[0]['facts']);self.assertEqual(len(after['items'][0]['history']),1)
        with opened(self.path) as c:self.assertEqual(digest(reports.detail(c,self.p['id'])['body']),original)
        with self.assertRaisesRegex(ValueError,'版本已变化'):self.command(item,'approve','late-old-approval')
    def test_no_diff_reason_fact_and_idempotency_guards(self):
        item=self.state()['items'][0]
        with self.assertRaisesRegex(ValueError,'没有修改'):self.command(item,'edit','empty-change',fields=item['fields'],reason='没有真正变化')
        with self.assertRaisesRegex(ValueError,'只能修订'):self.command(item,'edit','change-facts',fields={**item['fields'],'actual':0},reason='企图修改实际值')
        with self.assertRaisesRegex(ValueError,'补充要求'):self.command(item,'needs_info','no-reason')
        self.command(item,'needs_info','needs-info-record',reason='补齐对应输入依据');self.command(item,'needs_info','needs-info-record',reason='补齐对应输入依据')
        self.assertEqual(self.state()['items'][0]['state'],'needs_info')
        with self.assertRaisesRegex(ValueError,'标记已用于'):self.command(item,'approve','needs-info-record')
    def test_archive_cannot_bypass_reviews_and_freezes_exact_revision(self):
        body={'confirmed':True,'opinion':'显式软件测试整版归档','content_hash':self.p['content_hash']}
        with self.assertRaises(ValueError):reports.confirm(self.path,self.p['id'],body,self.actor,'legacy-bypass-archive',self.access)
        state=self.state();old_hash=state['hash'];self.command(state['items'][0],'approve','approved-old-hash')
        with self.assertRaisesRegex(ValueError,'版本已变化'):reports.confirm(self.path,self.p['id'],{**body,'workspace_hash':old_hash},self.actor,'stale-hash-archive',self.access)
        token=approve_all(self.path,self.p,self.actor,self.access)
        reports.confirm(self.path,self.p['id'],{**body,'workspace_hash':token},self.actor,'reviewed-full-archive',self.access)
        self.assertTrue(reports.confirm(self.path,self.p['id'],{**body,'workspace_hash':token},self.actor,'reviewed-full-archive',self.access)['archived'])
        with self.assertRaisesRegex(ValueError,'已归档'):self.command(self.state()['items'][0],'edit','edit-archived-record',fields={'conclusion':'试图改旧版','cause':'不允许','action':'不允许'},reason='不应修改已归档')
        next_report=self.f.generate('new-unreviewed-report')
        with opened(self.path) as c:self.assertTrue(all(x['state']=='pending' for x in instances.workspace(c,next_report)['items']))
    def test_reader_foreign_scope_and_actor_cannot_review(self):
        item=self.state()['items'][0];payload={'item_id':item['id'],'expected_token':item['token'],'operation':'approve','reason':''}
        for access in [Access(principal=self.actor,roles=('reader',)),Access(principal=self.actor,scopes=('other-source',)),Access(principal='other')]:
            with self.assertRaises(PermissionError):instances.mutate(self.path,self.p['id'],payload,self.actor,'forbidden-instance',access,operator_name='不能写入')
    def test_confirmed_experience_uses_approved_human_revision(self):
        item=next(x for x in self.state()['items'] if x['section']=='experience')
        self.command(item,'edit','experience-edit',fields={**item['fields'],'conclusion':'独立实例确认的人工经验文本','cause':'显式软件核验原因','action':'只在明确条件适用'},reason='补充本次确认条件')
        token=approve_all(self.path,self.p,self.actor,self.access)
        reports.confirm(self.path,self.p['id'],{'confirmed':True,'opinion':'核对全部实例版本','content_hash':self.p['content_hash'],'workspace_hash':token},self.actor,'experience-archive',self.access)
        reports.keep_lesson(self.path,self.p['id'],{'section_key':'experience','conclusion':'uncertain','conditions':'软件测试适用条件','reason':'人工确认观察范围','confirmed':True,'purpose':'intraday'},self.actor,'keep-edited-experience',self.access)
        with opened(self.path) as c:
            texts=[json.loads(r[0])['text'] for r in c.execute("SELECT detail FROM energy_action WHERE kind='report_experience_confirmed_v1'")]
        self.assertTrue(any('独立实例确认的人工经验文本' in t for t in texts))
    def test_each_approved_instance_can_be_confirmed_once_and_listed(self):
        from cecep_console.energy_report_experiences import listing
        items=[x for x in self.state()['items'] if x['section']=='prediction'][:2]
        self.assertEqual(len(items),2)
        for index,item in enumerate(items):
            self.command(item,'edit','specific-case-edit-'+str(index),fields={**item['fields'],'conclusion':'仅属于实例'+str(index)+'的人工结论','cause':'待核实原因','action':'核对原始资料'},reason='逐条核对后留存')
        token=approve_all(self.path,self.p,self.actor,self.access)
        reports.confirm(self.path,self.p['id'],{'confirmed':True,'opinion':'逐条复核后归档','content_hash':self.p['content_hash'],'workspace_hash':token},self.actor,'specific-cases-archive',self.access)
        body={'section_key':'prediction','instance_id':items[0]['id'],'conclusion':'uncertain','conditions':'只在本研究来源下核对','reason':'人工确认此条结论','confirmed':True,'purpose':'intraday'}
        first=reports.keep_lesson(self.path,self.p['id'],body,self.actor,'specific-case-first',self.access)
        self.assertEqual(first,reports.keep_lesson(self.path,self.p['id'],body,self.actor,'specific-case-first',self.access))
        with self.assertRaisesRegex(ValueError,'已确认经验'):reports.keep_lesson(self.path,self.p['id'],body,self.actor,'specific-case-duplicate',self.access)
        with self.assertRaisesRegex(ValueError,'其他实例'):reports.keep_lesson(self.path,self.p['id'],{**body,'instance_id':items[1]['id']},self.actor,'specific-case-first',self.access)
        reports.keep_lesson(self.path,self.p['id'],{**body,'instance_id':items[1]['id']},self.actor,'specific-case-second',self.access)
        cases=listing(self.path,self.p['source_id'])['items'];self.assertEqual(len(cases),2)
        for index in range(2):
            case=next(x for x in cases if '仅属于实例'+str(index) in x['text'])
            self.assertNotIn('仅属于实例'+str(1-index),case['text']);self.assertEqual(case['state'],'active')
    def test_authenticated_editor_revision_and_review_have_server_identity(self):
        import os
        from unittest.mock import patch
        from fastapi.testclient import TestClient
        from cecep_console.energy_api import create_app
        env={'CECEP_DB_PATH':str(self.f.f.root/'instance-auth.sqlite3'),'CECEP_AUTH_REQUIRED':'1','CECEP_KNOWLEDGE_ACCESS_JSON':''}
        route='/api/v1/energy/period-reports/'+self.p['id']
        with patch.dict(os.environ,env),TestClient(create_app(self.path,start_worker=False)) as client:
            self.assertEqual(client.get(route).status_code,401)
            self.assertEqual(client.post('/api/v1/auth/register',json={'username':'instance_editor','display_name':'实例核验人员','password':'isolated-instance-pass','confirm_password':'isolated-instance-pass'}).status_code,200)
            original=client.get(route).json();item=original['instance_review']['items'][0]
            payload={'item_id':item['id'],'expected_token':item['token'],'operation':'edit','fields':{**item['fields'],'conclusion':'显式隔离用户的修订正文','cause':'待核实的原因证据','action':'继续独立核对'},'reason':'补充本次人工判断'}
            for _ in range(2):
                response=client.post(route+'/instances',json={'key':'http-instance-revision','payload':payload});self.assertEqual(response.status_code,200,response.text)
            saved=client.get(route).json();current=saved['instance_review']['items'][0]
            self.assertEqual(current['revision'],1);self.assertEqual(current['history'][0]['operator_name'],'实例核验人员')
            self.assertEqual(saved['content_hash'],original['content_hash'])
            response=client.post(route+'/instances',json={'key':'http-instance-approve','payload':{'item_id':current['id'],'expected_token':current['token'],'operation':'approve','reason':''}})
            self.assertEqual(response.status_code,200,response.text)
            self.assertEqual(client.get(route).json()['instance_review']['items'][0]['review']['operator_name'],'实例核验人员')

if __name__=='__main__':unittest.main()
