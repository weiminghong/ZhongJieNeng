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
        c.executescript('CREATE TABLE source_version(source_version_id TEXT PRIMARY KEY); CREATE TABLE simulation_site(site_id TEXT PRIMARY KEY,source_version_id TEXT);CREATE TABLE raw_interval(interval_id INTEGER PRIMARY KEY,source_line_no INTEGER,source_version_id TEXT DEFAULT \'source\',UNIQUE(interval_id,source_version_id));')
        c.executescript(e.schema());c.executescript((e.BASE/'002_layer_guards.sql').read_text(encoding='utf-8'))
        for n,text in [(1,e.schema()),(2,(e.BASE/'002_layer_guards.sql').read_text(encoding='utf-8'))]:c.execute('INSERT INTO foundation_migration VALUES(?,?,?)',(n,hashlib.sha256(text.encode()).hexdigest(),e.now()))
        c.execute("INSERT INTO source_version VALUES('source')");c.execute("INSERT INTO simulation_site VALUES('public-data-plant','source')")
        c.execute('INSERT INTO processing_batch VALUES(?,?,?,?,?)',('batch','source','native21_v1','{}',e.now()))
        for i,day in enumerate(['2025-11-29','2025-11-30']):
            c.execute('INSERT INTO raw_interval(interval_id) VALUES(?)',(i,));c.execute('INSERT INTO standard_interval VALUES(?,?,?,?,?,?,?,?,?)',(str(i),'batch',i,day,48,day+'T12:00:00+08:00',day+'T12:15:00+08:00',0,1))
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
        frozen=self.client.get('/api/v1/simulation/plans/'+r['version_id']).json()['reviews'][0]['points']
        self.assertEqual(len(frozen),1)
        self.assertEqual((frozen[0]['prediction'],frozen[0]['reference_value'],frozen[0]['actual']),(9,10,10))
        self.assertEqual((frozen[0]['model_error'],frozen[0]['reference_error']),(-1,0))
        with closing(sqlite3.connect(self.db)) as c:
            c.execute("UPDATE plant_market SET pv_actual=99 WHERE interval_id='0'");c.commit()
        self.assertEqual(self.client.get('/api/v1/simulation/plans/'+r['version_id']).json()['reviews'][0]['points'],frozen)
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

    def test_calendar_and_curve_share_pairing_and_do_not_create_observations(self):
        path='/api/v1/simulation/calendar?day=2025-11-29&month=2025-11&task_id=pv_day_ahead_reference'
        initial=self.client.get(path+'&view_mode=historical').json()
        saved=next(d for d in initial['days'] if d['day']=='2025-11-29')
        self.assertEqual((saved['state'],saved['mae']),('paired',1))
        with closing(sqlite3.connect(self.db)) as c:self.assertEqual(c.execute('select count(*) from observation_batch').fetchone()[0],0)
        plan=self.command('plan').json()
        archive=self.command('archive',version_id=plan['version_id'],candidate_id=plan['candidate_id']).json()
        self.command('review',archive_id=archive['archive_id'])
        before=self.client.get(path).json();after=self.client.get(path+'&view_mode=historical').json()
        self.assertIsNone(next(d for d in before['days'] if d['day']=='2025-11-29')['mae'])
        point=next(d for d in after['days'] if d['day']=='2025-11-29')
        self.assertEqual((point['mae'],point['paired'],point['predicted']),(1,1,1))
        self.assertEqual(after['unit'],'MW');self.assertEqual(after['scale_max'],1)
        current=self.client.get('/api/v1/simulation/context?day=2025-11-29&view_mode=historical').json()
        self.assertEqual(current['tasks'][0]['mae'],point['mae'])

    def test_hourly_prices_and_spreads_use_complete_hour_and_visibility(self):
        from datetime import datetime,timedelta
        with closing(sqlite3.connect(self.db)) as c:
            for slot in (49,50,51):
                start=datetime.fromisoformat('2025-11-29T12:00:00+08:00')+timedelta(minutes=(slot-48)*15)
                c.execute('INSERT INTO raw_interval(interval_id) VALUES(?)',(slot,))
                c.execute('INSERT INTO standard_interval VALUES(?,?,?,?,?,?,?,?,?)',(str(slot),'batch',slot,'2025-11-29',slot,start.isoformat(),(start+timedelta(minutes=15)).isoformat(),0,1))
                c.execute('INSERT INTO plant_market VALUES(?,?,?,?,?,?)',(str(slot),'public-data-plant',9,10,200,220));c.execute('INSERT INTO supply_standard VALUES('+','.join('?' for _ in range(14))+')',(str(slot),*[1]*13))
            c.execute('INSERT INTO hourly_market VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',('hour','batch','2025-11-29',12,'0','51',200,220,20,4,4,'four_quarters'))
            for task,target in [('da_price_reference','da_price'),('prebid_spread_reference','spread'),('intraday_spread_reference','spread')]:
                c.execute('INSERT INTO forecast_task VALUES(?,?,?,?,?,?,?)',(task,task,'CNY/MWh',target,1,int(task.startswith('intraday')),24))
                mid=task+'model';rid=task+'run';c.execute('INSERT INTO forecast_model VALUES(?,?,?,?,?,?,?,?,?)',(mid,task,'legacy','价格测试模型','fixture','test','{}','test',e.now()))
                c.execute('INSERT INTO forecast_run VALUES(?,?,?,?,?,?,?,?,?,?)',(rid,'batch','public-data-plant',task,mid,'2025-11-29','hash','{}','fixture',e.now()))
                c.execute('INSERT INTO run_event VALUES(?,?,?,?,?)',(uuid4().hex,rid,'running','',e.now()))
                c.execute('INSERT INTO forecast_point VALUES(?,?,?,?,?,?,?,?)',(rid+':51',rid,51,'2025-11-29T12:00:00+08:00','2025-11-29T13:00:00+08:00','2025-11-29T12:00:00+08:00',21,21))
                c.execute('INSERT INTO run_event VALUES(?,?,?,?,?)',(uuid4().hex,rid,'succeeded','',e.now()))
            c.commit()
        def query(until,view='as_of'):
            response=self.client.get('/api/v1/simulation/context',params=dict(day='2025-11-29',until=until,view_mode=view));self.assertEqual(response.status_code,200,response.text);return {t['id']:t for t in response.json()['tasks']}
        early=query('13:30');self.assertIsNone(early['da_price_reference']['points'][0]['actual'])
        ready=query('14:00');self.assertEqual(ready['da_price_reference']['points'][0]['actual'],200)
        for task in ('prebid_spread_reference','intraday_spread_reference'):
            self.assertEqual(ready[task]['points'][0]['actual'],20)
        post=query('12:00','historical');self.assertEqual(post['da_price_reference']['points'][0]['actual'],200)
        with closing(sqlite3.connect(self.db)) as c:
            for interval,value in [('0',10),('49',20),('50',30),('51',40)]:c.execute('UPDATE supply_standard SET load_actual=? WHERE interval_id=?',(value,interval))
            c.commit()
        for task in ('da_price_reference','prebid_spread_reference','intraday_spread_reference'):
            detail=self.client.get('/api/v1/simulation/point',params=dict(day='2025-11-29',task_id=task,slot=51,until='14:00')).json()
            load=next(f for f in detail['background'] if f['name']=='直调负荷')
            self.assertEqual((load['actual'],load['observed_quarters'],load['expected_quarters']),(25,4,4))
            early=self.client.get('/api/v1/simulation/point',params=dict(day='2025-11-29',task_id=task,slot=51,until='13:30')).json()
            self.assertIsNone(next(f for f in early['background'] if f['name']=='直调负荷')['actual'])

    def test_point_background_never_reveals_future_values(self):
        args=dict(day='2025-11-29',until='12:00',task_id='pv_day_ahead_reference',slot=48)
        r=self.client.get('/api/v1/simulation/point',params=args);self.assertEqual(r.status_code,200,r.text)
        self.assertTrue(all(v['actual'] is None and v['source_reference'] is None for v in r.json()['fields']))
        post=self.client.get('/api/v1/simulation/point',params=dict(args,view_mode='historical')).json()
        self.assertEqual(post['point']['actual'],10)
        self.assertTrue(any(v['actual'] is not None for v in post['fields']))
        invalid=self.client.get('/api/v1/simulation/point',params=dict(args,slot=100));self.assertEqual(invalid.status_code,400)

    def test_plan_cutoff_mismatch_is_blocked_and_versions_are_browsable(self):
        p=self.command('plan').json()
        r=self.command('revise',until='13:00',version_id=p['version_id'],changes=[dict(point_id='run2025-11-29:48',reference_value=10,reason='修改')])
        self.assertEqual(r.status_code,400)
        detail=self.client.get('/api/v1/simulation/plans/'+p['version_id']).json()
        self.assertEqual(detail['versions'][0]['id'],p['version_id'])
        self.assertEqual(detail['candidates'][0]['advice'][0]['task_id'],'pv_day_ahead_reference')

    def test_latest_run_does_not_mix_multiple_model_outputs(self):
        with closing(sqlite3.connect(self.db)) as c:
            c.execute('INSERT INTO forecast_run VALUES(?,?,?,?,?,?,?,?,?,?)',('new','batch','public-data-plant','pv_day_ahead_reference','model','2025-11-29','newhash','{}','fixture',e.now()))
            c.execute('INSERT INTO run_event VALUES(?,?,?,?,?)',(uuid4().hex,'new','running','',e.now()))
            c.execute('INSERT INTO forecast_point VALUES(?,?,?,?,?,?,?,?)',('newpoint','new',48,'2025-11-29T12:00:00+08:00','2025-11-29T12:15:00+08:00','2025-11-29T09:00:00+08:00',111,111))
            c.execute('INSERT INTO run_event VALUES(?,?,?,?,?)',(uuid4().hex,'new','succeeded','',e.now()));c.commit()
        r=self.client.get('/api/v1/simulation/context?day=2025-11-29&until=12:00').json()
        self.assertEqual(len(r['tasks'][0]['points']),1)
        self.assertEqual(r['tasks'][0]['points'][0]['prediction'],111)

    def test_source_page_preserves_original_strings_and_shared_cutoff(self):
        with closing(sqlite3.connect(self.db)) as c:
            for field in ('source_date','source_time','holiday_flag','weekend_rest_flag'):
                c.execute('ALTER TABLE raw_interval ADD COLUMN '+field+' TEXT')
            c.execute("UPDATE raw_interval SET source_date='2025-11-29',source_time='12:15',holiday_flag='0',weekend_rest_flag='1',source_line_no=99 WHERE interval_id=0")
            c.execute('CREATE TABLE plant_output(interval_id INTEGER,pv_source_forecast TEXT,pv_actual TEXT,site_id TEXT,source_version_id TEXT)')
            c.execute('CREATE TABLE market_price(interval_id INTEGER,da_price TEXT,rt_price TEXT)')
            c.execute('CREATE TABLE market_supply_background(interval_id INTEGER,'+','.join(f+' TEXT' for f in e.SUPPLY)+')')
            c.execute("INSERT INTO plant_output VALUES(0,'9.000','10.000','public-data-plant','source')");c.execute("INSERT INTO market_price VALUES(0,'','220.00')")
            c.execute('INSERT INTO market_supply_background VALUES('+','.join('?' for _ in range(14))+')',(0,*['7']*13));c.commit()
        r=self.client.get('/api/v1/simulation/source?day=2025-11-29&until=12:00').json()
        self.assertEqual(r['column_count'],21);self.assertEqual(sum(len(g['fields']) for g in r['groups'])+2,21)
        self.assertTrue(all(value is None for value in r['rows'][0]['values'].values()))
        r=self.client.get('/api/v1/simulation/source?day=2025-11-29&until=14:00').json()
        self.assertEqual(r['rows'][0]['values']['pv_actual'],'10.000')
        self.assertEqual(r['rows'][0]['values']['da_price'],'')
        self.assertEqual(r['rows'][0]['source_line'],99)

    def test_point_exposes_saved_input_values_with_business_labels(self):
        with closing(sqlite3.connect(self.db)) as c:
            snapshot=dict(features=['target_lag_2d','slot_sin'],slots=[48],x=[[15,.5]])
            c.execute('UPDATE forecast_run SET input_json=? WHERE id=?',(json.dumps(snapshot),'run2025-11-29'));c.commit()
        r=self.client.get('/api/v1/simulation/point',params=dict(day='2025-11-29',until='12:00',task_id='pv_day_ahead_reference',slot=48))
        self.assertEqual(r.status_code,200,r.text)
        features=r.json()['inputs']['features']
        self.assertEqual([f['value'] for f in features],[15,.5])
        self.assertEqual(features[0]['name'],'两日前同期目标值')

    def test_saved_plan_chart_and_point_never_use_a_newer_run(self):
        plan=self.command('plan').json()
        with closing(sqlite3.connect(self.db)) as c:
            c.execute('INSERT INTO forecast_run VALUES(?,?,?,?,?,?,?,?,?,?)',('later','batch','public-data-plant','pv_day_ahead_reference','model','2025-11-29','laterhash','{}','fixture',e.now()))
            c.execute('INSERT INTO run_event VALUES(?,?,?,?,?)',(uuid4().hex,'later','running','',e.now()))
            c.execute('INSERT INTO forecast_point VALUES(?,?,?,?,?,?,?,?)',('laterpoint','later',48,'2025-11-29T12:00:00+08:00','2025-11-29T12:15:00+08:00','2025-11-29T09:00:00+08:00',222,222))
            c.execute('INSERT INTO run_event VALUES(?,?,?,?,?)',(uuid4().hex,'later','succeeded','',e.now()));c.commit()
        current=self.client.get('/api/v1/simulation/context?day=2025-11-29&until=12:00').json()
        self.assertEqual(current['tasks'][0]['points'][0]['prediction'],222)
        args=dict(day='2025-11-29',until='12:00',plan_version_id=plan['version_id'],candidate_id=plan['candidate_id'])
        saved=self.client.get('/api/v1/simulation/context',params=args);self.assertEqual(saved.status_code,200,saved.text)
        self.assertEqual(saved.json()['tasks'][0]['points'][0]['prediction'],9)
        point=self.client.get('/api/v1/simulation/point',params=dict(day='2025-11-29',until='12:00',task_id='pv_day_ahead_reference',slot=48,run_id='run2025-11-29')).json()
        self.assertEqual(point['point']['prediction'],9)
        foreign=self.client.get('/api/v1/simulation/context',params=dict(args,day='2025-11-30'));self.assertEqual(foreign.status_code,400)



    def test_old_string_availability_remains_readable_without_fabricated_window(self):
        from contextlib import closing
        with closing(sqlite3.connect(self.db)) as c:
            c.execute('INSERT INTO forecast_run VALUES(?,?,?,?,?,?,?,?,?,?)',('old-string-input','batch','public-data-plant','pv_day_ahead_reference','model','2025-11-29','old-shape',json.dumps(dict(availability='historical_assumed')), 'legacy',e.now()))
            c.execute('INSERT INTO run_event VALUES(?,?,?,?,?)',(uuid4().hex,'old-string-input','running','',e.now()))
            c.execute('INSERT INTO forecast_point VALUES(?,?,?,?,?,?,?,?)',('old-string-point','old-string-input',48,'2025-11-29T12:00:00+08:00','2025-11-29T12:15:00+08:00','2025-11-29T09:00:00+08:00',9,9))
            c.execute('INSERT INTO run_event VALUES(?,?,?,?,?)',(uuid4().hex,'old-string-input','succeeded','',e.now()));c.commit()
        response=self.client.get('/api/v1/simulation/context?day=2025-11-29&until=12:00')
        self.assertEqual(response.status_code,200,response.text)
        task=response.json()['tasks'][0]
        self.assertEqual(task['points'][0]['prediction'],9)
        self.assertIsNone(task['execution']['input_start']);self.assertIsNone(task['execution']['observed_until'])

if __name__=='__main__':unittest.main()
