from pathlib import Path
from datetime import datetime,timedelta
import csv,hashlib,json,os,tempfile,unittest
from unittest.mock import patch
import numpy as np
from cecep_console import foundation_engine as e,foundation_scope as scope,foundation_scheduler as scheduler,public_data,public_columns,task_catalog as tc
from cecep_console.foundation_inputs import SUPPLY_COLUMNS,ingest

L0='''
CREATE TABLE source_version(source_version_id TEXT PRIMARY KEY,content_sha256 TEXT NOT NULL,archive_path TEXT NOT NULL,byte_count INTEGER NOT NULL,row_count INTEGER NOT NULL,source_mode TEXT NOT NULL,raw_column_names_json TEXT NOT NULL,historical_available_at TEXT,original_published_at TEXT,ingested_at TEXT NOT NULL,built_at TEXT NOT NULL);
CREATE TABLE simulation_site(site_id TEXT PRIMARY KEY,source_version_id TEXT NOT NULL REFERENCES source_version,site_name TEXT,scenario_mode TEXT,output_mapping TEXT,source_scope TEXT,reference_real_plant TEXT,UNIQUE(site_id,source_version_id));
CREATE TABLE raw_interval(interval_id INTEGER PRIMARY KEY,source_version_id TEXT NOT NULL REFERENCES source_version,source_line_no INTEGER NOT NULL,source_date TEXT,source_time TEXT,holiday_flag TEXT,weekend_rest_flag TEXT,slot_number INTEGER,UNIQUE(interval_id,source_version_id));
CREATE TABLE plant_output(site_id TEXT,interval_id INTEGER,source_version_id TEXT,pv_source_forecast TEXT,pv_actual TEXT,PRIMARY KEY(site_id,interval_id),FOREIGN KEY(site_id,source_version_id) REFERENCES simulation_site(site_id,source_version_id),FOREIGN KEY(interval_id,source_version_id) REFERENCES raw_interval(interval_id,source_version_id));
CREATE TABLE market_price(interval_id INTEGER PRIMARY KEY,source_version_id TEXT,da_price TEXT,rt_price TEXT,FOREIGN KEY(interval_id,source_version_id) REFERENCES raw_interval(interval_id,source_version_id));
'''
class FoundationInputVersionsTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();root=Path(self.tmp.name);self.path=root/'existing.csv';self.db=root/'foundation.sqlite3'
  self.fields=[f['name'] for f in public_columns.schema({})];self.rows=[]
  for day in range(8):
   d=(datetime(2025,11,1)+timedelta(days=day)).date().isoformat()
   for slot in range(96):
    r={f:'1.000' for f in self.fields};r.update({'日期':d,'时刻':f'{(slot+1)//4:02d}:{(slot+1)%4*15:02d}','是否节假日':'0','是否周末休息日':'1','光伏总加(预测)':'-1.2300','光伏总加(实际)':str(day*100+slot),'日前价格':'200.00' if slot%4==3 else '','实时价格':'220.00','抽蓄(实际)':'-2.000'})
    self.rows.append(r)
  self.write();public_data._load.cache_clear();self.env=patch.dict(os.environ,CECEP_PUBLIC_MARKET_CSV=str(self.path));self.env.start();self.patch=patch.object(e,'DB',self.db);self.patch.start()
  self.c=e.connect(self.db);self.c.executescript(L0+'CREATE TABLE market_supply_background(interval_id INTEGER PRIMARY KEY,source_version_id TEXT,'+','.join(f+' TEXT' for f in e.SUPPLY)+',FOREIGN KEY(interval_id,source_version_id) REFERENCES raw_interval(interval_id,source_version_id));')
  self.c.executescript(e.schema());self.c.executescript((e.BASE/'002_layer_guards.sql').read_text())
  for version,source in [(1,e.schema()),(2,(e.BASE/'002_layer_guards.sql').read_text())]:self.c.execute('INSERT INTO foundation_migration VALUES(?,?,?)',(version,hashlib.sha256(source.encode()).hexdigest(),e.now()))
  sha=hashlib.sha256(self.path.read_bytes()).hexdigest();self.version='source_'+sha;archive=root/'initial.csv';archive.write_bytes(self.path.read_bytes())
  self.c.execute('INSERT INTO source_version VALUES(?,?,?,?,?,?,?,?,?,?,?)',(self.version,sha,str(archive),archive.stat().st_size,len(self.rows),'public_reference',json.dumps(self.fields,ensure_ascii=False),None,None,e.now(),e.now()))
  self.c.execute('INSERT INTO simulation_site VALUES(?,?,?,?,?,?,?)',('public-data-plant',self.version,'测试模拟对象','public_dataset_plant_simulation','source_only','fixture',None))
  for i,r in enumerate(self.rows,1):
   self.c.execute('INSERT INTO raw_interval VALUES(?,?,?,?,?,?,?,?)',(i,self.version,i+1,r['日期'],r['时刻'],r['是否节假日'],r['是否周末休息日'],(i-1)%96+1))
   self.c.execute('INSERT INTO plant_output VALUES(?,?,?,?,?)',('public-data-plant',i,self.version,r['光伏总加(预测)'],r['光伏总加(实际)']))
   self.c.execute('INSERT INTO market_supply_background VALUES('+','.join('?' for _ in range(15))+')',(i,self.version,*[r[k] for k in SUPPLY_COLUMNS]))
   self.c.execute('INSERT INTO market_price VALUES(?,?,?,?)',(i,self.version,r['日前价格'],r['实时价格']))
  self.c.commit();scope.migrate(self.c);self.batch,changed=ingest(self.c);self.assertFalse(changed)
  self.models={};self.calls=[]
  for task,spec in tc.TASKS.items():
   mid='fixture_'+task;payload=dict(task=task,algorithm='ridge',policy=dict(features=tc.BASE_FEATURES+(tc.INTRADAY_FEATURES if spec['intraday'] else [])),weights={});self.models[task]=dict(id=mid,payload=payload)
   self.c.execute('INSERT INTO forecast_task VALUES(?,?,?,?,?,?,?)',(task,spec['name'],spec['unit'],spec['target'],int(spec['hourly']),int(spec['intraday']),len(tc.slots(task))))
   self.c.execute('INSERT INTO forecast_model VALUES(?,?,?,?,?,?,?,?,?)',(mid,task,mid,'测试已有模型','ridge','fixture',e.enc(payload),'fixture',e.now()))
  self.c.commit()
 def tearDown(self):self.c.close();self.patch.stop();self.env.stop();public_data._load.cache_clear();self.tmp.cleanup()
 def write(self):
  with self.path.open('w',encoding='utf-8',newline='') as stream:
   writer=csv.DictWriter(stream,fieldnames=self.fields);writer.writeheader();writer.writerows(self.rows)
 def model(self,c,task,day,**kwargs):return self.models[task]
 def predict(self,payload,data):self.calls.append(payload['task']);return np.nan_to_num(data['x'][:,0],nan=0)+1
 def test_static_input_reuses_persistent_jobs_and_never_repeats_inference(self):
  scheduler.tick(self.model,self.predict);calls=list(self.calls);tasks=self.c.execute('SELECT count(*) FROM runtime_task').fetchone()[0]
  self.assertEqual(len(calls),6)
  scheduler.tick(self.model,self.predict);self.assertEqual(self.calls,calls);self.assertEqual(self.c.execute('SELECT count(*) FROM runtime_task').fetchone()[0],tasks)
 def test_unused_column_change_versions_all_raw_cells_but_reuses_numeric_outputs(self):
  scheduler.tick(self.model,self.predict);calls=list(self.calls);old=[tuple(r) for r in self.c.execute('SELECT * FROM raw_interval ORDER BY interval_id')]
  self.rows[-1]['抽蓄(实际)']='-99.9990';self.write();public_data._load.cache_clear();result=scheduler.tick(self.model,self.predict)
  self.assertTrue(result['source_changed']);self.assertEqual(self.calls,calls)
  self.assertEqual(self.c.execute('SELECT count(*) FROM source_version').fetchone()[0],2);self.assertEqual(self.c.execute('SELECT count(*) FROM simulation_site').fetchone()[0],1)
  self.assertEqual([tuple(r) for r in self.c.execute('SELECT * FROM raw_interval ORDER BY interval_id LIMIT ?',(len(old),))],old)
  row=self.c.execute('SELECT b.pump_actual FROM market_supply_background b JOIN raw_interval r ON r.interval_id=b.interval_id WHERE r.source_version_id<>? ORDER BY r.interval_id DESC LIMIT 1',(self.version,)).fetchone();self.assertEqual(row[0],'-99.9990')
  actual=[]
  for r in self.c.execute('SELECT t.*,p.pv_source_forecast,p.pv_actual,m.da_price,m.rt_price,b.* FROM raw_interval t JOIN source_plant_output p USING(interval_id,source_version_id) JOIN market_price m USING(interval_id,source_version_id) JOIN market_supply_background b USING(interval_id,source_version_id) WHERE t.source_version_id<>? ORDER BY t.source_line_no',(self.version,)):
   raw={'日期':r['source_date'],'时刻':r['source_time'],'是否节假日':r['holiday_flag'],'是否周末休息日':r['weekend_rest_flag'],'光伏总加(预测)':r['pv_source_forecast'],'光伏总加(实际)':r['pv_actual'],'日前价格':r['da_price'],'实时价格':r['rt_price']}
   raw.update({name:r[field] for name,field in zip(SUPPLY_COLUMNS,e.SUPPLY)});actual.append(raw)
  self.assertEqual(actual,self.rows,'21列原始单元格必须逐项保留，不用解析值覆盖原值')
  self.assertFalse(self.c.execute('pragma foreign_key_check').fetchall())
 def test_only_affected_model_inputs_are_recomputed(self):
  scheduler.tick(self.model,self.predict);self.calls.clear()
  self.rows[5*96]['光伏总加(实际)']='12345.000';self.write();public_data._load.cache_clear();scheduler.tick(self.model,self.predict)
  # The two PV models both consume D-2 daily statistics; price tasks do not.
  self.assertEqual(self.calls,['pv_day_ahead_reference','pv_intraday_reference'])
 def test_existing_path_cannot_silently_change(self):
  other=self.path.with_name('another.csv');other.write_bytes(self.path.read_bytes())
  with patch.dict(os.environ,CECEP_PUBLIC_MARKET_CSV=str(other)):
   with self.assertRaises(ValueError):ingest(self.c)
 def test_manual_jobs_run_when_automatic_target_is_disabled(self):
  with self.c:self.c.execute('INSERT INTO automation_scope VALUES(?,?,?,?,?,?,?)',('config','2025-11-08','2025-11-08T12:00:00+08:00',0,0,'fixture',e.now()))
  sid=scope.ensure(scope.BusinessScope('2025-11-08','2025-11-08T12:00+08:00'),self.c,self.batch)
  with self.c:scheduler.enqueue(self.c,sid,['pv_day_ahead_reference'],self.model)
  result=scheduler.tick(self.model,self.predict);self.assertFalse(result['enabled']);self.assertEqual(self.calls,['pv_day_ahead_reference'])
