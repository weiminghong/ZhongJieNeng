from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4
from fastapi.testclient import TestClient
from cecep_console import foundation_engine as e
from cecep_console.storage import Store
from cecep_console.api import create_app


class FoundationProductTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();root=Path(self.tmp.name)
        self.db=root/'foundation.sqlite3';self.main=root/'main.sqlite3'
        self.env=patch.dict(os.environ,CECEP_DB_PATH=str(self.main),CECEP_AUTH_REQUIRED='1',CECEP_ML_WORKER='0',CECEP_PREDICTION_WORKER='0',CECEP_AGENT_WORKER='0',CECEP_LLM_SETTINGS_PATH=str(root/'no-settings.json'),CECEP_KNOWLEDGE_EMBED_BACKEND='',CECEP_KNOWLEDGE_EMBED_MODEL='');self.env.start()
        self.path=patch.object(e,'DB',self.db);self.path.start()
        with Store(self.main) as s:s.initialize()
        c=sqlite3.connect(self.db)
        c.executescript('CREATE TABLE source_version(source_version_id TEXT PRIMARY KEY); CREATE TABLE simulation_site(site_id TEXT PRIMARY KEY,source_version_id TEXT);CREATE TABLE raw_interval(interval_id INTEGER PRIMARY KEY);')
        c.executescript(e.schema());c.executescript((e.BASE/'002_layer_guards.sql').read_text(encoding='utf-8'))
        for n,text in [(1,e.schema()),(2,(e.BASE/'002_layer_guards.sql').read_text(encoding='utf-8'))]:c.execute('INSERT INTO foundation_migration VALUES(?,?,?)',(n,hashlib.sha256(text.encode()).hexdigest(),e.now()))
        c.execute("INSERT INTO source_version VALUES('source')");c.execute("INSERT INTO simulation_site VALUES('public-data-plant','source')")
        c.execute('INSERT INTO processing_batch VALUES(?,?,?,?,?)',('batch','source','native21_v1','{}',e.now()))
        for i,day in enumerate(['2025-11-29','2025-11-30']):
            c.execute('INSERT INTO raw_interval VALUES(?)',(i,));c.execute('INSERT INTO standard_interval VALUES(?,?,?,?,?,?,?,?,?)',(str(i),'batch',i,day,48,day+'T12:00:00+08:00',day+'T12:15:00+08:00',0,1))
            c.execute('INSERT INTO plant_market VALUES(?,?,?,?,?,?)',(str(i),'public-data-plant',9,10,200,220));c.execute('INSERT INTO supply_standard VALUES('+','.join('?' for _ in range(14))+')',(str(i),*[1]*13))
        c.execute('INSERT INTO forecast_task VALUES(?,?,?,?,?,?,?)',('pv_day_ahead_reference','光伏日前预测','MW','pv_actual_mw',0,0,96))
        c.execute('INSERT INTO forecast_model VALUES(?,?,?,?,?,?,?,?,?)',('model','pv_day_ahead_reference','legacy','测试参考模型','fixture','test','{}','test',e.now()))
        for day in ['2025-11-29','2025-11-30']:
            rid='run'+day;c.execute('INSERT INTO forecast_run VALUES(?,?,?,?,?,?,?,?,?,?)',(rid,'batch','public-data-plant','pv_day_ahead_reference','model',day,'hash','{}','fixture',e.now()))
            c.execute('INSERT INTO run_event VALUES(?,?,?,?,?)',(uuid4().hex,rid,'running','',e.now()));
            c.execute('INSERT INTO forecast_point VALUES(?,?,?,?,?,?,?,?)',(rid+':48',rid,48,day+'T12:00:00+08:00',day+'T12:15:00+08:00',day+'T09:00:00+08:00',9,9))
            c.execute('INSERT INTO run_event VALUES(?,?,?,?,?)',(uuid4().hex,rid,'succeeded','',e.now()))
        c.commit();c.close()
        self.client=TestClient(create_app());self.client.__enter__()
        self.client.post('/api/v1/auth/register',json=dict(username='test_product',display_name='技术验收',password='Test!Password12345',confirm_password='Test!Password12345'))

    def tearDown(self):
        self.client.__exit__(None,None,None);self.path.stop();self.env.stop();self.tmp.cleanup()

    def command(self,action,**extra):
        body=dict(action=action,day='2025-11-29',reason='技术测试明确操作依据',key=uuid4().hex);body.update(extra)
        return self.client.post('/api/v1/simulation/commands',json=body)

    def test_identity_is_injected_and_cannot_be_spoofed(self):
        self.assertEqual(self.command('plan',actor='伪造用户').status_code,422)
        result=self.command('plan');self.assertEqual(result.status_code,200,result.text)
        with closing(sqlite3.connect(self.db)) as c:self.assertTrue(c.execute('select principal from product_command').fetchone()[0].startswith('local:'))
        self.client.cookies.clear()
        self.assertEqual(self.client.get('/api/v1/simulation/context?day=2025-11-29').status_code,401)

    def test_same_request_replay_is_stable_and_conflict_is_rejected(self):
        key=uuid4().hex;a=self.command('plan',key=key);b=self.command('plan',key=key)
        self.assertEqual(a.status_code,200,a.text);self.assertEqual(a.json(),b.json())
        self.assertEqual(self.command('plan',key=key,until='13:00').status_code,400)

    def test_full_revision_archive_review_and_next_day_experience(self):
        p=self.command('plan').json();version=p['version_id'];candidate=p['candidate_id']
        revised=self.command('revise',version_id=version,changes=[dict(point_id='run2025-11-29:48',reference_value=10,reason='明确参考调整')]);self.assertEqual(revised.status_code,200,revised.text)
        r=revised.json();detail=self.client.get('/api/v1/simulation/plans/'+r['version_id']).json()
        advice=detail['candidates'][0]['advice'][0];self.assertEqual(advice['prediction'],9);self.assertEqual(advice['delta'],1)
        stale=self.command('archive',version_id=version,candidate_id=candidate);self.assertEqual(stale.status_code,400)
        a=self.command('archive',version_id=r['version_id'],candidate_id=r['candidate_id']).json()
        review=self.command('review',archive_id=a['archive_id']).json()
        case=self.command('confirm_review',review_id=review['review_id'],text='本例人工参考误差较低，因果尚待核验',case_kind='uncertain');self.assertEqual(case.status_code,200,case.text)
        later=self.command('plan',day='2025-11-30').json();d=self.client.get('/api/v1/simulation/plans/'+later['version_id']).json()
        self.assertTrue(any(x['experience_id']==case.json()['case_id'] for x in d['evidence']))
        with closing(sqlite3.connect(self.db)) as c:
            self.assertFalse(c.execute('pragma foreign_key_check').fetchall())
            request=json.loads(c.execute('SELECT request_json FROM agent_execution ORDER BY rowid DESC LIMIT 1').fetchone()[0])
            self.assertTrue(request['background_facts']['historical_experiences'])

    def test_failed_change_rolls_back_and_cross_date_is_rejected(self):
        p=self.command('plan').json()
        with closing(sqlite3.connect(self.db)) as c:before=c.execute('select count(*) from plan_version').fetchone()[0]
        bad=self.command('revise',version_id=p['version_id'],changes=[dict(point_id='foreign',reference_value=1,reason='invalid')]);self.assertEqual(bad.status_code,400)
        cross=self.command('archive',day='2025-11-30',version_id=p['version_id'],candidate_id=p['candidate_id']);self.assertEqual(cross.status_code,400)
        with closing(sqlite3.connect(self.db)) as c:self.assertEqual(c.execute('select count(*) from plan_version').fetchone()[0],before)


if __name__=='__main__':unittest.main()
