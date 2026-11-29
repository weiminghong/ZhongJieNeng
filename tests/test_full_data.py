"""Whole existing schema, native prices, visibility and frozen-input boundaries."""
import csv,io,json,copy,unittest
from unittest.mock import patch
from fastapi.testclient import TestClient
from cecep_console import public_data,public_columns as cols,full_data_api as api
from cecep_console.api import create_app
from tests import test_public_data as public_fixtures


class FullDataTests(unittest.TestCase):
    def setUp(self):
        self.f=public_fixtures.PublicDataTests();self.f.setUp();self.s=self.f.store
        for r in self.f.rows:
            for name,_ in cols.EXTRA_FIELDS.values():r[name]='17'
            r['是否周末休息日']='否';r['抽蓄(实际)']='-5'
            slot=(int(r['时刻'][:2])*60+int(r['时刻'][3:]))//15-1
            r['日前价格']='100' if slot%4==3 else ''
            r['实时价格']=str(10*(slot%4+1))
        self.f.rows[0]['非市场化核电总加(预测)']=''
        self.f.rows[1]['非市场化核电总加(实际)']='0'
        self.f.write_csv();public_data._load.cache_clear();self.meta,_,self.days=public_data.dataset()

    def tearDown(self):self.f.tearDown()

    def test_all_twenty_one_fields_typed_and_original_preserved(self):
        schema=cols.schema(self.meta);self.assertEqual(len(schema),21);self.assertTrue(all(f['present'] for f in schema))
        row=self.days['2024-01-01'][0];self.assertEqual(row['pump_actual'],-5);self.assertIs(row['holiday_flag'],True);self.assertIs(row['weekend_rest_flag'],False)
        self.assertEqual(row['source_values']['抽蓄(实际)'],'-5');self.assertIsNone(row['nuclear_forecast']);self.assertEqual(self.days['2024-01-01'][1]['nuclear_actual'],0)
        quality=cols.quality(self.meta,self.days);self.assertEqual(len(quality['fields']),21)
        nuclear=next(f for f in quality['fields'] if f['key']=='nuclear_forecast');self.assertEqual(nuclear['missing'],1)
        pump=next(f for f in quality['fields'] if f['key']=='pump_actual');self.assertEqual(pump['negative'],192)

    def test_native_hour_does_not_use_last_rt_quarter_or_inflate_counts(self):
        rows=self.days['2024-01-01'];hour=cols.hours(rows)[0]
        self.assertEqual(hour['da_price'],100);self.assertEqual(hour['rt_price'],25);self.assertEqual(hour['spread'],-75)
        self.assertIsNone(cols.hours(rows,3)[0]['spread'])
        result=public_data.scenario('2024-01-01',4,2,3);self.assertEqual(result['net_spread_yuan'],-156);self.assertEqual(result['paired_intervals'],1)
        rows[1]['rt_price']=None;self.assertIsNone(cols.hours(rows)[0]['spread'])
        self.assertIsNone(cols.hours(rows)[0]['rt_price'])

    def test_calendar_uses_source_flags_and_only_preceding_days(self):
        a=cols.analyze(self.meta,self.days,'2024-01-02',4,28)
        self.assertEqual(a['calendar_name'],'节假日且非周末休息');self.assertEqual(len(a['history']),1)
        self.assertTrue(all(h['date']<'2024-01-02' for h in a['history']))
        self.assertEqual(next(c['days'] for c in a['calendar'] if c['key']=='holiday_work'),1)
        self.assertFalse(a['physical_balance']['available'])

    def test_http_visibility_export_and_scope_are_consistent(self):
        with TestClient(create_app()) as client:
            query=dict(trading_date='2024-01-01',cursor=1,source_hash=self.meta['source_hash'])
            response=client.get('/api/v1/workspace/data21',params=query);self.assertEqual(response.status_code,200,response.text)
            v=response.json();self.assertEqual(len(v['schema']),21);self.assertIsNone(v['rows'][1]['values']['pump_actual']);self.assertEqual(v['rows'][1]['quality']['pump_actual'],'当前未揭示')
            exported=client.get('/api/v1/workspace/data21-export',params=query);parsed=list(csv.reader(io.StringIO(exported.content.decode('utf-8-sig'))));self.assertEqual(len(parsed),2);self.assertEqual(len(parsed[0]),21)
            self.assertEqual(client.get('/api/v1/workspace/data21',params=dict(query,cursor=97)).status_code,422)
            policy=json.dumps({'test':dict(principal='limited',roles=['reader'],scopes=['other'],visibilities=['public'],environments=['research'])})
            with patch.dict('os.environ',CECEP_KNOWLEDGE_ACCESS_JSON=policy):
                denied=client.get('/api/v1/workspace/data21',params=query,headers={'x-knowledge-token':'test'});self.assertEqual(denied.status_code,403)

    def test_assistant_persists_the_selected_group_window_and_calendar_scope(self):
        with TestClient(create_app()) as client:
            body=dict(action='analyze',source_key='market:shandong',date='2024-01-02',task_id='pv_day_ahead_reference',actor='测试人',reason='核对所选联络线及日历范围',analysis_scope=dict(group='import',lookback=90,calendar_filter='ordinary_work'))
            response=client.post('/api/v1/workspace/commands',json=body);self.assertEqual(response.status_code,200,response.text)
            tool=next(t for t in response.json()['tools'] if t['name']=='核对21列供需与日历证据')
            self.assertEqual(tool['output']['analysis_scope'],body['analysis_scope'])
            self.assertEqual([g['name'] for g in tool['output']['groups']],['联络线受电'])
            self.assertEqual([g['key'] for g in tool['output']['calendar']],['ordinary_work'])
            self.assertIn('90天',tool['summary'])
            self.assertEqual(client.post('/api/v1/workspace/commands',json=dict(body,analysis_scope=dict(group='other-private-value'))).status_code,422)

    def test_invalid_source_calendar_remains_unknown_instead_of_false(self):
        self.f.rows[0]['是否节假日']='无法辨认';self.f.write_csv();public_data._load.cache_clear()
        meta,_,days=public_data.dataset();self.assertIsNone(days['2024-01-01'][0]['holiday_flag'])
        result=api.data(self.s,'2024-01-01',None,1)
        self.assertEqual(result['rows'][0]['quality']['holiday_flag'],'源日历标记无法识别')
        self.assertEqual(next(f for f in cols.quality(meta,days)['fields'] if f['key']=='holiday_flag')['invalid'],1)

    def test_four_quarters_da_agrees_with_existing_task_protocol(self):
        rows=copy.deepcopy(self.days['2024-01-01'])
        for s in range(4):rows[s]['da_price']=-100
        self.assertEqual(cols.hours(rows)[0]['da_price'],-100)
        from cecep_console.task_catalog import target
        self.assertEqual(cols.hours(rows)[0]['spread'],target('prebid_spread_reference',rows,3))


class FrozenContractTests(unittest.TestCase):
    def test_input_inspection_never_executes_training_or_changes_prediction(self):
        from tests.test_learning import LearningTests
        from cecep_console import learning as ml
        f=LearningTests();f.setUp()
        try:
            _,ids=f.trained();model=ml.get_object(f.store,ids[0])
            before=[tuple(r) for r in f.store.db.execute('SELECT * FROM ml_job')]
            from types import SimpleNamespace
            r=api.model_contract(SimpleNamespace(headers={}),model['id'],__import__('datetime').date(2024,2,26),f.sha,0,f.store)
            self.assertEqual(r['feature_count'],13);self.assertEqual(r['point_count'],96);self.assertTrue(r['can_predict'])
            self.assertEqual(before,[tuple(r) for r in f.store.db.execute('SELECT * FROM ml_job')])
            self.assertEqual(model['payload']['weights'],ml.get_object(f.store,ids[0])['payload']['weights'])
            ds=ml.register_dataset(f.store,f.sha,'da_price_reference');job=ml.submit(f.store,ds['id'],1,'hour-contract-fixture');mids=ml.execute(f.store,job['id']);ml.event(f.store,job['id'],'succeeded',observed_exit_code=0);f.store.db.commit()
            hourly=api.model_contract(SimpleNamespace(headers={}),mids[0],__import__('datetime').date(2024,2,26),f.sha,4,f.store)
            self.assertEqual(hourly['preview_slot'],7)

        finally:f.tearDown()
