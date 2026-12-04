"""Software-fixture checks for authorized assets and append-only data events."""
import csv
from copy import deepcopy
import hashlib
import json
import os
import sqlite3
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from tests import test_energy_workflow as fixtures
from cecep_console import energy_ingest as ingest
from cecep_console.energy_api import create_app, actor, report_access
from cecep_console.energy_ingest_api import attach
from cecep_console.energy_store import digest, encoded, ident, now, opened
from cecep_console.energy_views import context
from cecep_console.energy_workflow import mutate


class IngestTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.EnergyFlow();self.f.setUp();self.actor='test:isolated-data-author';self.sid=self.f.sid
    def tearDown(self):self.f.tearDown()
    def counts(self):
        with opened(self.f.db) as c:return {t:c.execute('SELECT count(*) FROM '+t).fetchone()[0] for t in ('energy_source','energy_interval','energy_model','energy_run','energy_prediction','energy_feature_snapshot','energy_plan','energy_data_application','energy_data_impact','energy_data_task')}
    def original_asset(self):return ingest.assets(self.f.db,self.sid)['assets'][0]['id']
    def correction(self,sid=None,field='solar_actual_mw',value=31,start='2025-01-01T10:00:00Z',key='correction-preview',issue_id=None):
        change={'start':start,'field':field,'value':value,'reason':'显式软件研究修正，非新发布实测'}
        if issue_id:change['issue_id']=issue_id
        return ingest.preview_correction(self.f.db,{'source_id':sid or self.sid,'changes':[change],'reason':'软件验证原值与派生值分离'},self.actor,key)
    def apply(self,p,key='confirm-version',**changes):
        return ingest.confirm(self.f.db,p['preview_id'],{'confirmed':True,'preview_hash':p['preview_hash'],'base_source_id':p['base_source_id'],'reason':'显式确认软件资料版本，不是企业实绩确认',**changes},self.actor,key)
    def registered_revision(self,edit=None,headers=None):
        with (self.f.root/'source.csv').open(encoding='utf-8',newline='') as file:rows=list(csv.reader(file))
        if edit:edit(rows)
        self.f.write_csv('revision.csv',headers or rows[0],rows[1:]);h=deepcopy(self.f.handoff);h['datasets'][0].update(relative_path='revision.csv',sha256=self.f.sha('revision.csv'));self.f.hp.write_text(encoded(h),encoding='utf-8')
        self.assertFalse(ingest.assets(self.f.db,self.sid)['assets'])
        registered=ingest.register_manifest_assets(self.f.db,self.sid,self.actor,'register-revision',confirmed=True,reason='显式软件夹具的服务器原件登记')
        return registered['asset_ids'][0]

    def test_original_preflight_mapping_and_same_values_do_not_clone_source(self):
        before=self.counts();body={'source_id':self.sid,'asset_id':self.original_asset()}
        p=ingest.preview_asset(self.f.db,body,self.actor,'original-preview');self.assertEqual(p['status'],'unchanged');self.assertEqual(p['field_count'],7);self.assertEqual(p['row_count'],48);self.assertEqual(p['issues']['warnings'],1)
        self.assertEqual(ingest.preview_asset(self.f.db,body,self.actor,'original-preview')['preview_id'],p['preview_id'])
        r=self.apply(p);self.assertEqual(r['state'],'unchanged');self.assertIsNone(r['new_source_id']);self.assertEqual(self.apply(p),r)
        after=self.counts();self.assertEqual(after['energy_source'],before['energy_source']);self.assertEqual(after['energy_data_task'],0);self.assertEqual(after['energy_data_impact'],0)
        self.assertFalse(ingest.get_preview(self.f.db,p['preview_id'])['can_confirm'])

    def test_reopen_preview_restores_correction_and_actual_application(self):
        issue=ingest.record_issue(self.f.db,{'source_id':self.sid,'start':'2025-01-01T10:00:00Z','field':'solar_actual_mw','reason':'核对明确软件夹具原值'},self.actor,'restore-issue')['issue_id']
        preview=self.correction(value=555,issue_id=issue)
        pending=ingest.get_preview(self.f.db,preview['preview_id'])
        self.assertEqual(pending['kind'],'manual_correction');self.assertTrue(pending['can_confirm'])
        self.assertEqual(pending['corrections']['items'][0]['value'],555)
        self.assertEqual(pending['corrections']['items'][0]['issue_id'],issue)
        applied=self.apply(preview)
        restored=ingest.get_preview(self.f.db,preview['preview_id'])
        self.assertFalse(restored['can_confirm'])
        self.assertEqual(restored['application']['application_id'],applied['application_id'])
        self.assertEqual(restored['application']['new_source_id'],applied['new_source_id'])
        self.assertEqual(restored['application']['message'],applied['message'])
        self.assertNotIn('result_json',restored['application'])

    def test_asset_ids_deny_paths_urls_private_reads_and_unregistered_files(self):
        for asset in ('../../private.csv','file:///private.csv','https://example.invalid/data.csv','source.csv'):
            with self.assertRaises(ValueError):ingest.preview_asset(self.f.db,{'source_id':self.sid,'asset_id':asset},self.actor,'reject-asset')
        for bad in ({'path':'private.csv'},{'url':'https://example.invalid/'}):
            with self.assertRaises(ValueError):ingest.preview_asset(self.f.db,{'source_id':self.sid,'asset_id':self.original_asset(),**bad},self.actor,'reject-payload')
        h=deepcopy(self.f.handoff);h['datasets'][0]['relative_path']='../private.csv';self.f.hp.write_text(encoded(h),encoding='utf-8')
        with self.assertRaises(ValueError):ingest.register_manifest_assets(self.f.db,self.sid,self.actor,'deny-traversal',confirmed=True,reason='错误软件清单不能越界')
        self.assertEqual(self.counts()['energy_data_application'],0)

    def test_only_server_confirmed_manifest_can_register_a_new_asset(self):
        self.assertFalse(ingest.assets(self.f.db,self.sid)['upload']['available'])
        with self.assertRaises(ValueError):ingest.register_manifest_assets(self.f.db,self.sid,self.actor,'without-operator-confirm',reason='没有明确确认不可登记')
        aid=self.registered_revision(lambda rows:rows[11].__setitem__(1,'31'))
        p=ingest.preview_asset(self.f.db,{'source_id':self.sid,'asset_id':aid},self.actor,'revision-preview');self.assertEqual(p['changes']['count'],1)
        r=self.apply(p);self.assertEqual(r['state'],'imported');caps=ingest.capabilities(self.f.db,r['new_source_id']);self.assertFalse(caps['recorded_replay']['available']);self.assertEqual(caps['prepared_inputs']['count'],0)
        with opened(self.f.db) as c:
            new=json.loads(c.execute('SELECT meta FROM energy_source WHERE id=?',(r['new_source_id'],)).fetchone()[0]);self.assertEqual(new['source_mode'],'public_reference');self.assertFalse(new['feature_cache_reuse_allowed'])

    def test_row_errors_are_located_and_import_is_atomic(self):
        def change(rows):rows[3][1]='bad-number';rows[4][0]=rows[3][0]
        aid=self.registered_revision(change);before=self.counts();p=ingest.preview_asset(self.f.db,{'source_id':self.sid,'asset_id':aid},self.actor,'invalid-rows')
        self.assertEqual(p['status'],'blocked');self.assertGreaterEqual(p['issues']['blocking'],2);self.assertTrue(any(x['source_row']==4 for x in p['issues']['items']))
        with self.assertRaisesRegex(ValueError,'阻断错误'):self.apply(p)
        self.assertEqual(self.counts()['energy_source'],before['energy_source']);self.assertEqual(self.counts()['energy_interval'],before['energy_interval']);self.assertEqual(self.counts()['energy_data_application'],0)

    def test_unknown_mapping_time_and_nonfinite_values_cannot_be_silently_fixed(self):
        def change(rows):rows[4][0]='2025-01-01T03:15:00+00:00';rows[7][1]='Infinity'
        aid=self.registered_revision(change);p=ingest.preview_asset(self.f.db,{'source_id':self.sid,'asset_id':aid},self.actor,'bad-time-values');self.assertFalse(p['can_confirm'])
        details=ingest.list_issues(self.f.db,self.sid,preview_id=p['preview_id']);self.assertTrue(any(x['severity']=='error' for x in details['items']))
        with self.assertRaises(ValueError):ingest.preview_correction(self.f.db,{'source_id':self.sid,'changes':[{'start':'2025-01-01T00:00:00Z','field':'timestamp_utc','value':5,'reason':'禁止改时间来填造记录'}],'reason':'错误时间修改软件测试'},self.actor,'time-correction')

    def test_manual_derived_version_preserves_original_json_and_known_at(self):
        before=self.counts();p=self.correction();self.assertEqual(p['corrections']['items'][0]['old_value'],30);self.assertEqual(p['corrections']['items'][0]['value'],31);r=self.apply(p);sid=r['new_source_id']
        with opened(self.f.db) as c:
            old=c.execute('SELECT * FROM energy_interval WHERE source_id=? AND start_at=?',(self.sid,'2025-01-01T10:00:00+00:00')).fetchone();new=c.execute('SELECT * FROM energy_interval WHERE source_id=? AND start_at=?',(sid,old['start_at'])).fetchone();meta=json.loads(c.execute('SELECT meta FROM energy_source WHERE id=?',(sid,)).fetchone()[0])
            self.assertEqual(new['original_json'],old['original_json']);self.assertEqual(json.loads(old['values_json'])['solar_actual_mw'],30);self.assertEqual(json.loads(new['values_json'])['solar_actual_mw'],31)
            self.assertIsNone(new['available_at']);self.assertIsNone(new['issued_at']);self.assertEqual(json.loads(new['availability_json'])['solar_actual_mw']['research_known_at'],r['known_at'])
            self.assertEqual(meta['source_mode'],'research_derived');self.assertEqual(meta['parent_source_id'],self.sid);self.assertEqual(meta['known_at'],r['known_at']);self.assertFalse(meta['publication_verified'])
            self.assertFalse(context(c,sid,'2025-01-01','2026-12-05T00:00:00Z','strict')['points'][10]['actual_visible'])
        after=self.counts()
        for table in ('energy_model','energy_run','energy_prediction','energy_feature_snapshot'):self.assertEqual(before[table],after[table])
        self.assertEqual(ingest.capabilities(self.f.db,sid)['recorded_replay']['count'],0);self.assertTrue(ingest.tasks(self.f.db,sid)['items'])

    def test_failure_after_first_insert_rolls_back_the_entire_version(self):
        p=self.correction();before=self.counts();original=ingest._persist_intervals
        def fail(c,sid,rows):original(c,sid,rows[:1]);raise RuntimeError('explicit software transaction fault')
        with patch('cecep_console.energy_ingest._persist_intervals',side_effect=fail):
            with self.assertRaises(RuntimeError):self.apply(p)
        self.assertEqual(self.counts(),before);self.assertTrue(ingest.get_preview(self.f.db,p['preview_id'])['can_confirm'])

    def test_preview_hash_owner_file_change_and_stale_head_are_enforced(self):
        asset=self.original_asset();p=ingest.preview_asset(self.f.db,{'source_id':self.sid,'asset_id':asset},self.actor,'preflight-file')
        with self.assertRaises(ValueError):self.apply(p,preview_hash='wrong')
        with self.assertRaises(PermissionError):ingest.confirm(self.f.db,p['preview_id'],{'confirmed':True,'preview_hash':p['preview_hash'],'base_source_id':self.sid,'reason':'不属于该预检的身份'},'other:author','other-confirm')
        old=(self.f.root/'source.csv').read_bytes();(self.f.root/'source.csv').write_bytes(old+b'\n')
        with self.assertRaisesRegex(ValueError,'校验值'):self.apply(p)
        (self.f.root/'source.csv').write_bytes(old)
        first=self.correction(key='head-first');second=self.correction(field='temperature_2m',value=99,key='head-second');self.apply(first,key='apply-head-first')
        with self.assertRaisesRegex(ValueError,'更新版本'):self.apply(second,key='apply-stale-second')
        self.assertFalse(ingest.get_preview(self.f.db,second['preview_id'])['can_confirm'])

    def test_issue_opinion_zero_correction_and_review_are_separate(self):
        p=ingest.preview_asset(self.f.db,{'source_id':self.sid,'asset_id':self.original_asset()},self.actor,'issue-preflight');issue=p['issues']['items'][0]
        note=ingest.record_opinion(self.f.db,issue['id'],{'source_id':self.sid,'decision':'noted','reason':'先核对原件的空值，不自动补零'},self.actor,'opinion-not-correction');self.assertTrue(note['action_id'])
        with self.assertRaises(ValueError):ingest.record_opinion(self.f.db,issue['id'],{'source_id':self.sid,'decision':'reviewed','reason':'没有修正不能标作完成','confirmed':True},self.actor,'false-review')
        preview=self.correction(value=0,start=issue['start'],issue_id=issue['id']);applied=self.apply(preview)
        done={'source_id':self.sid,'decision':'reviewed','reason':'显式核对研究派生的零值与原件区分','application_id':applied['application_id'],'confirmed':True}
        result=ingest.record_opinion(self.f.db,issue['id'],done,self.actor,'review-correction');self.assertEqual(ingest.record_opinion(self.f.db,issue['id'],done,self.actor,'review-correction'),result)
        self.assertEqual(ingest.list_issues(self.f.db,self.sid,preview_id=p['preview_id'])['items'][0]['state'],'reviewed')
        with opened(self.f.db) as c:self.assertEqual(json.loads(c.execute('SELECT values_json FROM energy_interval WHERE source_id=? ORDER BY start_at LIMIT 1',(applied['new_source_id'],)).fetchone()[0])['solar_actual_mw'],0)

    def test_exact_dependency_windows_and_unaffected_dates_are_not_touched(self):
        pid=self.f.plan();other=self.f.plan(self.f.scope('2025-01-02'),key='other-day-plan');mutate(self.f.db,'archive',pid,{**self.f.body,'confirmed':True,'reason':'显式软件旧版本归档保留'},self.actor,'ingest-old-archive');mutate(self.f.db,'review',pid,{**self.f.body,'observed_until':'2025-01-02T00:00:00Z'},self.actor,'ingest-old-review');before=self.f.details(pid)
        with opened(self.f.db,write=True) as c:
            mid=c.execute("SELECT id FROM energy_model WHERE source_id=? AND module='pv_day'",(self.sid,)).fetchone()[0]
            snapshots=[]
            for hour in (12,13):
                oid=ident('snapshot');start='2025-01-01T'+str(hour)+':00:00+00:00';end='2025-01-01T'+str(hour+1)+':00:00+00:00';snapshots.append(oid)
                c.execute('INSERT INTO energy_feature_snapshot VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',(oid,now(),self.sid,'pv_day',start,end,self.f.body['cutoff'],'reconstruction',encoded(['solar_actual_mw_lag_2h','hour']),encoded([30,hour]),'{}',encoded({'model_id':mid,'software_fixture':True}),digest([oid,hour])))
        p=self.correction();self.assertEqual(p['impact_summary']['inputs'],1);self.assertEqual(p['impact_summary']['runs'],4);r=self.apply(p)
        with opened(self.f.db) as c:
            impacts=[dict(x) for x in c.execute('SELECT * FROM energy_data_impact WHERE application_id=?',(r['application_id'],))]
            self.assertEqual({x['snapshot_id'] for x in impacts if x['snapshot_id']},{snapshots[0]});self.assertNotIn(other,{x['plan_id'] for x in impacts});self.assertIn(pid,{x['plan_id'] for x in impacts});self.assertTrue(any(x['review_id'] for x in impacts))
            self.assertTrue(all(x['scope_json'].find('2025-01-02')<0 for x in impacts if x['kind']=='run'));self.assertFalse(c.execute('PRAGMA foreign_key_check').fetchall())
        self.assertEqual(self.f.details(pid),before);self.assertEqual(ingest.tasks(self.f.db,r['new_source_id'])['actual_capabilities']['prepared_inputs']['count'],0)

    def test_unused_model_field_does_not_create_run_or_input_tasks(self):
        p=self.correction(field='temperature_2m',value=99);self.assertEqual(p['impact_summary']['runs'],0);self.assertEqual(p['impact_summary']['inputs'],0);r=self.apply(p)
        with opened(self.f.db) as c:self.assertEqual(c.execute("SELECT count(*) FROM energy_data_impact WHERE application_id=? AND kind IN ('run','input')",(r['application_id'],)).fetchone()[0],0)

    def test_successive_derivations_preserve_earlier_research_roles(self):
        first=self.apply(self.correction());second=self.correction(sid=first['new_source_id'],field='temperature_2m',value=77,key='second-derived-preview');later=self.apply(second,key='second-derived-confirm')
        with opened(self.f.db) as c:
            meta=json.loads(c.execute('SELECT meta FROM energy_source WHERE id=?',(later['new_source_id'],)).fetchone()[0]);roles={f['key']:f['role'] for f in meta['fields']}
            self.assertEqual(roles['solar_actual_mw'],'research_correction');self.assertEqual(roles['temperature_2m'],'research_correction');self.assertEqual(meta['parent_source_id'],first['new_source_id']);self.assertEqual(meta['root_source_id'],self.sid)
            old=c.execute('SELECT original_json FROM energy_interval WHERE source_id=? ORDER BY start_at',(self.sid,)).fetchall();new=c.execute('SELECT original_json FROM energy_interval WHERE source_id=? ORDER BY start_at',(later['new_source_id'],)).fetchall();self.assertEqual([r[0] for r in old],[r[0] for r in new])
        self.assertEqual(ingest.versions(self.f.db,later['new_source_id'])['total'],3)

    def test_numeric_validation_duplicate_noop_and_unknown_fields_are_rejected(self):
        for value in (float('nan'),float('inf'),True):
            with self.assertRaises(ValueError):self.correction(value=value,key='bad-value')
        with self.assertRaisesRegex(ValueError,'实际数值变化'):self.correction(value=30)
        with self.assertRaises(ValueError):self.correction(field='unknown_column')
        with self.assertRaises(ValueError):ingest.preview_correction(self.f.db,{'source_id':self.sid,'changes':[],'reason':'不能以空白创建新版本'},self.actor,'empty-change')

    def test_correction_and_issue_pages_are_independent(self):
        changes=[{'start':'2025-01-01T'+str(h).zfill(2)+':00:00Z','field':'solar_actual_mw','value':100+h,'reason':'显式多点研究变更逐项核对'} for h in range(7)]
        p=ingest.preview_correction(self.f.db,{'source_id':self.sid,'changes':changes,'reason':'多点修改必须显示具体前后值'},self.actor,'many-changes')
        self.assertEqual(len(p['corrections']['items']),5);other=ingest.get_preview(self.f.db,p['preview_id'],page=99,change_page=99);self.assertEqual(other['issues']['page'],0);self.assertEqual(other['corrections']['page'],1);self.assertEqual(len(other['corrections']['items']),2)

    def test_append_only_and_independent_pagination(self):
        for i in range(7):ingest.record_issue(self.f.db,{'source_id':self.sid,'start':'2025-01-01T01:00:00Z','field':'solar_actual_mw','reason':'显式软件问题记录'+str(i)},self.actor,'issue-'+str(i))
        first=ingest.list_issues(self.f.db,self.sid);last=ingest.list_issues(self.f.db,self.sid,page=99);self.assertEqual(len(first['items']),5);self.assertEqual(last['page'],1);self.assertEqual(len(last['items']),2)
        p=self.correction();r=self.apply(p)
        with opened(self.f.db,write=True) as c:
            for table in ('energy_data_preview','energy_data_application','energy_data_lineage','energy_data_impact','energy_data_task'):
                with self.assertRaises(sqlite3.IntegrityError):c.execute('DELETE FROM '+table)
        self.assertEqual(ingest.versions(self.f.db,r['new_source_id'])['total'],2)


class IngestAPITests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.EnergyFlow();self.f.setUp();root=self.f.root
        self.env=patch.dict(os.environ,{'CECEP_DB_PATH':str(root/'auth.sqlite3'),'CECEP_AUTH_REQUIRED':'1','CECEP_ENERGY_DB_PATH':str(self.f.db),'CECEP_ENERGY_KNOWLEDGE_DB_PATH':str(root/'knowledge.sqlite3'),'CECEP_KNOWLEDGE_ACCESS_JSON':''});self.env.start()
        app=create_app(self.f.db,start_worker=False);attach(app,self.f.db,report_access,actor);self.client=TestClient(app);self.client.__enter__()
    def tearDown(self):self.client.__exit__(None,None,None);self.env.stop();self.f.tearDown()
    def login(self,name='data_author'):
        r=self.client.post('/api/v1/auth/register',json={'username':name,'display_name':'显式软件验收','password':'test-only-data-author-password','confirm_password':'test-only-data-author-password'});self.assertEqual(r.status_code,200)
    def test_auth_real_actor_fixed_asset_and_late_route_mount(self):
        url='/api/v1/energy/data/assets';self.assertEqual(self.client.get(url,params={'source_id':self.f.sid}).status_code,401);self.login();asset=self.client.get(url,params={'source_id':self.f.sid});self.assertEqual(asset.status_code,200);aid=asset.json()['assets'][0]['id']
        response=self.client.post('/api/v1/energy/data/previews',json={'key':'api-data-preview','payload':{'source_id':self.f.sid,'asset_id':aid}});self.assertEqual(response.status_code,200);preview=response.json()
        with opened(self.f.db) as c:self.assertTrue(c.execute('SELECT actor FROM energy_data_preview WHERE id=?',(preview['preview_id'],)).fetchone()[0].startswith('local:'))
        wrong=self.client.post('/api/v1/energy/data/previews',json={'key':'api-forged-path','payload':{'source_id':self.f.sid,'asset_id':aid,'path':'private.json'}});self.assertEqual(wrong.status_code,422)
        self.client.post('/api/v1/auth/logout',json={});self.login('other_data_author')
        other=self.client.post('/api/v1/energy/data/previews/'+preview['preview_id']+'/confirm',json={'key':'other-data-confirm','payload':{'confirmed':True,'base_source_id':self.f.sid,'preview_hash':preview['preview_hash'],'reason':'另一身份不能替预检人确认'}});self.assertEqual(other.status_code,403)


if __name__=='__main__':unittest.main()
