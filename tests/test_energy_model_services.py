"""Model service contracts use small declared fixtures and a mocked native caller.

No fixture weight is a functioning trained model. Tests establish software
binding, permission and persistence, not new CAISO inference or model accuracy.
"""
from datetime import datetime,timedelta,timezone
import hashlib
import csv
import json
import os
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from tests import test_energy_snapshots as fixtures
from cecep_console import energy_model_services as service,energy_api,energy_runtime
from cecep_console.energy_model_services_api import attach
from cecep_console.energy_context import freeze,bundle_context
from cecep_console.energy_views import context
from cecep_console.energy_store import opened,encoded,ident,now,action
from cecep_console.energy_snapshots import prepare_inputs
from cecep_console.knowledge_core import Access


class ModelServiceTests(unittest.TestCase):
    def test_source_permission_applies_to_read_prepare_and_saved_receipt(self):
        body=self.frozen();restricted=Access(principal=self.actor,scopes=('another-source',))
        for operation in (service.inspect,service.read_results,service.read_inputs,service.compare):
            with self.subTest(operation=operation.__name__),self.assertRaises(PermissionError):operation(self.f.db,body,restricted)
        with self.assertRaises(PermissionError):service.catalog(self.f.db,self.f.sid,access=restricted)
        saved=service.request_execution(self.f.db,body,self.actor,'scope-blocked-fixture',self.access)
        with self.assertRaises(PermissionError):service.get_receipt(self.f.db,saved['receipt_id'],self.actor,restricted)
    def setUp(self):
        self.f=fixtures.EnergySnapshots();self.f.setUp();self.actor='test:model-service';self.access=Access(principal=self.actor)
        self.env=patch.dict(os.environ,{'CECEP_KNOWLEDGE_ACCESS_JSON':json.dumps({'software-test-policy':{'principal':self.actor,'roles':['reader','editor'],'visibilities':['internal'],'environments':['research'],'scopes':['energy_project']}})});self.env.start()
    def tearDown(self):self.env.stop();self.f.tearDown()
    def scope(self,module='price_day'):
        with opened(self.f.db) as c:ctx=context(c,self.f.sid,self.f.day,self.f.cutoff,'reconstruction')
        return {**{k:ctx[k] for k in ('source_id','day','cutoff','mode','context_key')},'module':module}
    def frozen(self,module='price_day'):
        body=self.scope(module);r=freeze(self.f.db,{k:v for k,v in {**body,'purpose':'intraday','reason':'明确的软件固定版本验核'}.items() if k!='module'},self.actor,ident('freeze'))
        return {**body,'bundle_id':r['bundle_id']}
    def admitted_fixture(self,module='price_day'):
        with opened(self.f.db) as c:
            original=dict(c.execute('SELECT * FROM energy_model WHERE source_id=? AND module=? ORDER BY rowid LIMIT 1',(self.f.sid,module)).fetchone());manifest=json.loads(original['manifest'])
            dependency=manifest.get('output',{}).get('addback_baseline');baseline=c.execute('SELECT id FROM energy_run WHERE source_id=? AND module=? ORDER BY rowid LIMIT 1',(self.f.sid,dependency)).fetchone()[0] if dependency else None
        validation=prepare_inputs(self.f.db,self.f.sid,module,self.f.day,self.f.cutoff,self.actor,model_id=original['id'],baseline_id=baseline)
        # This is a protocol fixture only. The real native caller would reject
        # this non-model file; actual-call tests replace that caller explicitly.
        file=self.f.root/(ident('mock-weight')+'.json');file.write_text('{}',encoding='utf-8');weight_hash=hashlib.sha256(file.read_bytes()).hexdigest()
        manifest={**manifest,'native_artifact':{'path':file.name,'sha256':weight_hash,'framework':'xgboost'},'reference_model_id':original['id'],'native_admission_protocol':{'rows':3,'absolute_tolerance':.0001,'relative_tolerance':.00001},'strict_pit_supported':False}
        mid=ident('test_callable')
        with opened(self.f.db,write=True) as c:
            c.execute('INSERT INTO energy_model VALUES(?,?,?,?,?,?,?)',(mid,now(),module,self.f.sid,'显式软件调用夹具 · '+mid,'callable_verified',encoded(manifest)))
            action(c,self.actor,'frozen_model_verified',mid,{'artifact_hash':weight_hash,'rows':3,'snapshots':validation['snapshot_ids'],'software_fixture_only':True})
        return mid,file
    def prepare(self,body,key=None):return service.prepare(self.f.db,body,self.actor,key or ident('prepare'),self.access)
    def claim(self,jid):
        lease=(datetime.now(timezone.utc)+timedelta(minutes=5)).isoformat()
        with opened(self.f.db,write=True) as c:
            c.execute("UPDATE energy_job SET state='running',lease_until=?,attempt=attempt+1 WHERE id=?",(lease,jid));job=dict(c.execute('SELECT * FROM energy_job WHERE id=?',(jid,)).fetchone())
        return job,lease

    def test_saved_results_remain_available_without_weights(self):
        body=self.scope();r=service.inspect(self.f.db,body,self.access)
        self.assertTrue(r['historical']['available']);self.assertFalse(r['artifact']['ready']);self.assertFalse(r['inference']['can_execute'])
        saved=service.read_results(self.f.db,body,self.access);self.assertEqual(len(saved['points']),3);self.assertEqual(saved['origin'],'recorded');self.assertFalse(saved['new_inference'])
        with self.assertRaises(ValueError):service.read_results(self.f.db,{**body,'path':'/private/file'},self.access)

    def test_prepare_is_fixed_idempotent_and_not_an_original_snapshot(self):
        body=self.scope();a=self.prepare(body,'fixed-preparation');b=self.prepare(body,'fixed-preparation')
        self.assertEqual(a['receipt_id'],b['receipt_id']);self.assertEqual(a['result']['count'],3)
        inputs=service.read_inputs(self.f.db,{**body,'selected_start':self.f.times[1]},self.access)
        self.assertEqual(inputs['kind'],'reconstructed_inputs');self.assertFalse(inputs['original_frozen_snapshot']);self.assertIsNone(inputs['snapshots'][0]['items'][0]['value'])
        with self.assertRaises(ValueError):service.request_execution(self.f.db,body,self.actor,'fixed-preparation',self.access)

    def test_model_version_not_latest_and_baseline_is_retained(self):
        body=self.frozen('price_update');mid,_=self.admitted_fixture('price_update');body['model_id']=mid
        a=self.prepare(body)
        with opened(self.f.db) as c:old_baseline=bundle_context(c,body['bundle_id'])['coverage'][1]['run_id']
        with patch.object(service,'_environment',return_value=True),patch.object(energy_runtime,'BOUND_MODEL_SERVICE_PROTOCOL',service.PROTOCOL,create=True):
            queued=service.request_execution(self.f.db,body,self.actor,'bound-update-job',self.access)
            self.assertEqual(queued['state'],'pending')
            self.admitted_fixture('price_update')
            with opened(self.f.db,write=True) as c:
                old=dict(c.execute('SELECT * FROM energy_run WHERE id=?',(old_baseline,)).fetchone());new=ident('new_baseline');old.update(id=new,origin='inference',request_key=new)
                c.execute('INSERT INTO energy_run VALUES('+','.join('?' for _ in old)+')',list(old.values()))
                for i,t in enumerate(self.f.times):c.execute('INSERT INTO energy_prediction VALUES(?,?,?,?,?,?,?,?,?)',(new,t,(datetime.fromisoformat(t)+timedelta(hours=1)).isoformat(),200+i,None,None,200+i,None,None))
            job,lease=self.claim(queued['job_id']);called=[]
            def native(model,root,matrix):called.append(model['id']);return [1.0]*len(matrix)
            with patch.object(energy_runtime,'native_predict',side_effect=native):service.run_bound_job(self.f.db,job,lease)
        final=service.get_receipt(self.f.db,queued['receipt_id'],self.actor,self.access)
        self.assertEqual(final['state'],'succeeded');self.assertEqual(called,[mid]);self.assertEqual(final['result']['baseline_id'],old_baseline)
        with opened(self.f.db) as c:
            values=[r[0] for r in c.execute('SELECT predicted FROM energy_prediction WHERE run_id=? ORDER BY start_at',(final['result']['run_id'],))]
            self.assertEqual(values,[10,11,12]);self.assertEqual(c.execute('SELECT count(*) FROM energy_prediction WHERE run_id=?',(old_baseline,)).fetchone()[0],3)
        reread=service.execution_results(self.f.db,queued['receipt_id'],self.actor,access=self.access)
        self.assertEqual([p['value'] for p in reread['points']],[10,11,12]);self.assertEqual(reread['run_id'],final['result']['run_id'])

    def test_old_executor_is_not_given_unbound_pending_job(self):
        body=self.scope();mid,_=self.admitted_fixture();body['model_id']=mid;self.prepare(body)
        with patch.object(service,'_environment',return_value=True),patch.object(energy_runtime,'BOUND_MODEL_SERVICE_PROTOCOL',None,create=True):
            r=service.request_execution(self.f.db,body,self.actor,'no-fixed-adapter',self.access)
        self.assertEqual(r['state'],'blocked');self.assertIsNone(r['job_id']);self.assertEqual(r['delegation']['selection']['model_id'],mid)
        with opened(self.f.db) as c:self.assertEqual(c.execute('SELECT count(*) FROM energy_job').fetchone()[0],0)

    def test_execute_requires_fixed_bundle_but_read_and_prepare_do_not(self):
        body=self.scope();mid,_=self.admitted_fixture();body['model_id']=mid
        self.prepare(body)
        with patch.object(service,'_environment',return_value=True),patch.object(energy_runtime,'BOUND_MODEL_SERVICE_PROTOCOL',service.PROTOCOL,create=True):
            r=service.request_execution(self.f.db,body,self.actor,'require-frozen-bundle',self.access)
        self.assertEqual(r['state'],'blocked');self.assertTrue(any('固定结果范围' in x for x in r['checks']['reasons']))
        self.assertFalse(r['executed']);self.assertIsNone(r['job_id'])

    def test_unverified_future_observation_inputs_are_not_revealed(self):
        with opened(self.f.db) as c:ctx=context(c,self.f.sid,self.f.day,'2025-01-01T01:00:00Z','reconstruction')
        body={**{k:ctx[k] for k in ('source_id','day','cutoff','mode','context_key')},'module':'price_day'}
        self.prepare(body)
        future=service.read_inputs(self.f.db,{**body,'selected_start':self.f.times[2]},self.access)
        self.assertEqual(future['state'],'blocked');self.assertEqual(future['snapshots'],[])
        self.assertEqual(service.read_inputs(self.f.db,{**body,'selected_start':self.f.times[0]},self.access)['state'],'available')

    def test_claimed_callable_without_full_evidence_and_changed_file_are_blocked(self):
        mid,file=self.admitted_fixture();body={**self.scope(),'model_id':mid};self.prepare(body)
        with patch.object(service,'_environment',return_value=True):self.assertTrue(service.inspect(self.f.db,body,self.access)['artifact']['ready'])
        file.write_text('{"changed":true}',encoding='utf-8')
        with patch.object(service,'_environment',return_value=True):self.assertFalse(service.inspect(self.f.db,body,self.access)['artifact']['ready'])
        with opened(self.f.db,write=True) as c:
            row=dict(c.execute('SELECT * FROM energy_model WHERE id=?',(mid,)).fetchone());row.update(id=ident('no_evidence'),name='缺完整验证回执');c.execute('INSERT INTO energy_model VALUES(?,?,?,?,?,?,?)',list(row.values()))
        with patch.object(service,'_environment',return_value=True):self.assertFalse(service.inspect(self.f.db,{**body,'model_id':row['id']},self.access)['artifact']['ready'])

    def test_failure_and_retry_keep_the_original_fixed_contract(self):
        body=self.frozen();mid,_=self.admitted_fixture();body['model_id']=mid;self.prepare(body)
        with patch.object(service,'_environment',return_value=True),patch.object(energy_runtime,'BOUND_MODEL_SERVICE_PROTOCOL',service.PROTOCOL,create=True):
            r=service.request_execution(self.f.db,body,self.actor,'native-failure',self.access);job,lease=self.claim(r['job_id'])
            with patch.object(energy_runtime,'native_predict',side_effect=ValueError('显式软件夹具的原生调用失败')):service.run_bound_job(self.f.db,job,lease)
            f=service.get_receipt(self.f.db,r['receipt_id'],self.actor,self.access);self.assertEqual(f['state'],'failed');self.assertFalse(f['executed'])
            again=service.retry(self.f.db,r['receipt_id'],self.actor,'native-retry',self.access)
            self.assertEqual(again['delegation'],r['delegation'])
        with opened(self.f.db) as c:self.assertEqual(c.execute("SELECT count(*) FROM energy_run WHERE origin='inference'").fetchone()[0],0)

    def test_main_worker_dispatches_the_bound_job_with_mocked_native_caller(self):
        body=self.frozen();mid,_=self.admitted_fixture();body['model_id']=mid;self.prepare(body)
        self.assertEqual(energy_runtime.BOUND_MODEL_SERVICE_PROTOCOL,service.PROTOCOL)
        with patch.object(service,'_environment',return_value=True):
            request=service.request_execution(self.f.db,body,self.actor,'main-worker-fixed-job',self.access)
            self.assertEqual(request['state'],'pending')
            with patch.object(energy_runtime,'native_predict',return_value=[1,2,3]) as native:
                self.assertTrue(energy_runtime.run_one(self.f.db));native.assert_called_once()
        receipt=service.get_receipt(self.f.db,request['receipt_id'],self.actor,self.access)
        self.assertEqual(receipt['state'],'succeeded');self.assertTrue(receipt['executed'])
        self.assertEqual(receipt['result']['model_id'],mid)
        self.assertEqual(service.execution_results(self.f.db,request['receipt_id'],self.actor,access=self.access)['model_id'],mid)

    def test_forecast_window_does_not_relabel_update_or_historical_points(self):
        b=self.scope('price_update')
        for operation in ('day_ahead_forecast','rolling_revision'):
            report=service.inspect(self.f.db,{**b,'operation':operation},self.access)
            self.assertFalse(report['inference']['can_execute']);self.assertTrue(report['window']['problems'])
        update=service.inspect(self.f.db,{**b,'operation':'day_ahead_forecast'},self.access)
        self.assertTrue(any('不能改称' in x for x in update['window']['problems']))
        with self.assertRaises(ValueError):service.inspect(self.f.db,{**b,'window_start':'2024-12-31T23:00:00Z'},self.access)

    def test_correction_measure_and_common_target_comparison(self):
        body={**self.scope('price_update'),'measure':'correction'}
        result=service.read_results(self.f.db,body,self.access)
        self.assertEqual([p['value'] for p in result['points']],[2,2,2]);self.assertEqual([p['actual'] for p in result['points']],[None,None,None])
        # A missing original observation is not filled by another derivation.
        # Adopted-price comparison still uses its independently qualified RT.
        comp=service.compare(self.f.db,self.scope('price_update'),self.access)
        self.assertEqual(comp['count'],3);self.assertEqual(comp['baseline_mae'],3);self.assertEqual(comp['model_mae'],1)
        with self.assertRaises(ValueError):service.compare(self.f.db,{**self.scope(),'measure':'correction'},self.access)

    def test_registered_actual_spread_can_pair_without_using_adopted_price(self):
        from cecep_console.energy_imports import import_original
        with (self.f.root/'source.csv').open(encoding='utf-8',newline='') as file:rows=list(csv.reader(file))
        with (self.f.root/'with-spread.csv').open('w',encoding='utf-8',newline='') as file:
            writer=csv.writer(file);writer.writerow(rows[0]+['node','rt_minus_da_lmp'])
            for row in rows[1:]:writer.writerow(row+['SOFTWARE-TEST-NODE',str(float(row[3])-float(row[2]))])
        contract=json.loads(json.dumps(self.f.handoff));dataset=contract['datasets'][0]
        dataset.update(relative_path='with-spread.csv',sha256=self.f.sha('with-spread.csv'))
        for field in dataset['fields']:
            if field['key'] in ('dam_lmp','rt_lmp'):
                field.update(provider='CAISO',product='PRC_LMP_DAM' if field['key']=='dam_lmp' else 'PRC_INTVL_LMP_RTM',aggregation='value' if field['key']=='dam_lmp' else 'mean',spatial_scope='SOFTWARE-TEST-NODE',native_time_semantics='hour_start_utc')
        dataset['fields'] += [{'key':'node','name':'显式软件节点','unit':'标识','role':'identity','group':'price'},
            {'key':'rt_minus_da_lmp','name':'明确软件价差实绩','unit':'USD/MWh','role':'derived_actual','group':'price','provider':'CAISO','product':'original_rt_minus_da','transform':'rt_lmp - dam_lmp','spatial_scope':'SOFTWARE-TEST-NODE','native_time_semantics':'hour_start_utc'}]
        path=self.f.root/'with-spread-handoff.json';path.write_text(encoded(contract),encoding='utf-8')
        self.f.sid=import_original(path,self.f.db)['source_id']
        body={**self.scope('price_update'),'measure':'correction'}
        result=service.read_results(self.f.db,body,self.access)
        self.assertEqual([p['actual'] for p in result['points']],[2,2,2])
        self.assertEqual([p['adopted_value'] for p in result['points']],[11,12,13])
        comparison=service.compare(self.f.db,body,self.access)
        self.assertEqual(comparison['model_mae'],0);self.assertEqual(comparison['baseline_mae'],2)

    def test_research_price_is_not_a_model_error_target_or_derived_spread(self):
        point={'actual_visible':True,'values':{'rt_lmp':999,'dam_lmp':10,'rt_minus_da_lmp':989}}
        metadata={'fields':[{'key':'rt_lmp','role':'research_correction','unit':'USD/MWh'},{'key':'dam_lmp','role':'actual','unit':'USD/MWh'},{'key':'rt_minus_da_lmp','role':'research_correction','unit':'USD/MWh'}]}
        self.assertIsNone(service._actual(point,'price_update','adopted',9,metadata))
        self.assertIsNone(service._actual(point,'price_update','correction',9,metadata))
        self.assertEqual(service._actual(point,'price_day','adopted',None,metadata),10)

    def test_derived_source_does_not_reuse_parent_assets(self):
        with opened(self.f.db,write=True) as c:
            old=dict(c.execute('SELECT * FROM energy_source WHERE id=?',(self.f.sid,)).fetchone());meta=json.loads(old['meta']);meta.update(source_mode='research_derived',parent_source_id=self.f.sid,input_rebuild_required=True,feature_cache_reuse_allowed=False)
            old.update(id=ident('derived'),meta=encoded(meta),meta_hash=ident('metadata'))
            c.execute('INSERT INTO energy_source VALUES(?,?,?,?,?)',list(old.values()))
            for r in c.execute('SELECT * FROM energy_interval WHERE source_id=?',(self.f.sid,)).fetchall():
                row=dict(r);row.update(id=ident('derived_interval'),source_id=old['id']);c.execute('INSERT INTO energy_interval VALUES('+','.join('?' for _ in row)+')',list(row.values()))
            from cecep_console.energy_store import source
            state,_=service._source_assets(source(c,old['id']))
        self.assertFalse(state['ready']);self.assertIn('派生',state['reason'])
        self.assertEqual(service.catalog(self.f.db,old['id'],access=self.access)['models'],[])
        with opened(self.f.db) as c:ctx=context(c,old['id'],self.f.day,self.f.cutoff,'reconstruction')
        body={**{k:ctx[k] for k in ('source_id','day','cutoff','mode','context_key')},'module':'price_day'}
        report=service.inspect(self.f.db,body,self.access);self.assertEqual(report['raw_data']['state'],'available');self.assertIsNone(report['model']);self.assertFalse(report['historical']['available'])
        self.assertEqual(service.read_results(self.f.db,body,self.access)['points'],[]);self.assertEqual(service.read_inputs(self.f.db,body,self.access)['state'],'missing')
        self.assertEqual(service.compare(self.f.db,body,self.access)['count'],0)
        self.assertFalse(service.inspect(self.f.db,{**body,'family':'original_timesfm3'},self.access)['historical']['available'])

    def test_scope_actor_and_snapshot_hash_are_enforced(self):
        body=self.scope();self.prepare(body)
        with self.assertRaises(ValueError):service.inspect(self.f.db,{**body,'context_key':'old'},self.access)
        with self.assertRaises(ValueError):service.prepare(self.f.db,{**body,'model_id':'absent'},self.actor,'unknown-model',self.access)
        with self.assertRaises(PermissionError):service.prepare(self.f.db,body,'other-user','bad-actor',self.access)
        with self.assertRaises(PermissionError):service.inspect(self.f.db,body,Access(principal='public',visibilities=('public',),roles=('reader',)))
        with opened(self.f.db) as c:rows=[dict(r) for r in c.execute('SELECT * FROM energy_feature_snapshot')];m=dict(c.execute('SELECT * FROM energy_model WHERE module=?',('price_day',)).fetchone());m['manifest']=json.loads(m['manifest'])
        rows[0]['values_json']='[999,0]'
        with self.assertRaisesRegex(ValueError,'内容校验'):service._validate_snapshots(m,rows,self.f.cutoff,'reconstruction')

    def test_nested_ids_and_enum_types_are_rejected_before_sql(self):
        body=self.scope()
        for name in ('model_id','run_id','baseline_id','bundle_id','plan_id','measure','operation','selected_start','window_start','window_end','family'):
            for value in ([],{},True):
                with self.assertRaises(ValueError,msg=name):service.inspect(self.f.db,{**body,name:value},self.access)

    def test_shared_model_has_one_body_and_four_native_windows(self):
        root=self.f.root;folder=root/'unified_model_recovery';folder.mkdir()
        file=root/'shared-recorded.csv';columns=['timestamp_utc','module','prediction','raw_target_prediction','correction_baseline','q10_raw','q50_raw','q90_raw']
        with file.open('w',encoding='utf-8',newline='') as f:
            writer=csv.DictWriter(f,fieldnames=columns);writer.writeheader()
            for t in self.f.times:writer.writerow({'timestamp_utc':t,'module':'spread_task','prediction':2,'raw_target_prediction':2,'correction_baseline':'','q10_raw':1,'q50_raw':2,'q90_raw':3})
        tasks=[{'module_id':module,'label':'显式软件共享任务夹具','original_module':'spread_task' if module=='price_update' else module,'feature_names':['fixture'],'native_horizon_hours':1 if module.endswith('update') else 24,'recorded_coverage':{'rows':3 if module=='price_update' else 0},'strict_pit_verified':False} for module in ('pv_day','pv_update','price_day','price_update')]
        reg={'source_sha256':self.f.sha('source.csv'),'model_family':'original_timesfm3','checkpoint_reference':'google/timesfm-3.0-pytorch','shared_model_instances':1,'tasks':tasks,'recorded_predictions':{'path':str(file),'sha256':self.f.sha(file.name),'rows':3},'local_checkpoint_verified':False}
        (folder/'unified_task_registry.json').write_text(encoded(reg),encoding='utf-8')
        catalog=service.catalog(self.f.db,self.f.sid,access=self.access);shared=catalog['shared_family'];self.assertEqual(shared['model_instances'],1);self.assertFalse(shared['new_inference_ready'])
        body={**self.scope('price_update'),'family':'original_timesfm3','asset_version':shared['asset_version']}
        raw=service.read_results(self.f.db,body,self.access);self.assertEqual(raw['measure'],'correction');self.assertEqual(raw['origin'],'recorded_asset');self.assertEqual([p['value'] for p in raw['points']],[2,2,2]);self.assertTrue(all(p['adopted_value'] is None for p in raw['points']))
        with opened(self.f.db) as c:base=c.execute("SELECT id FROM energy_run WHERE module='price_day'").fetchone()[0]
        combined=service.read_results(self.f.db,{**body,'baseline_id':base,'measure':'adopted'},self.access)
        self.assertEqual(combined['origin'],'derived_reference');self.assertEqual(combined['raw_origin'],'recorded_asset');self.assertEqual([p['value'] for p in combined['points']],[11,12,13])
        self.assertEqual(combined['points'][0]['raw_quantiles']['q50'],2);self.assertEqual(combined['points'][0]['adopted_quantiles']['q50'],11)
        self.assertEqual(raw['points'][0]['display_interval']['target'],'实时减日前价差')
        self.assertEqual(combined['points'][0]['display_interval']['q50'],11)
        self.assertFalse(combined['points'][0]['display_interval']['baseline_uncertainty_included'])
        self.assertFalse(combined['interval_metrics']['coverage_guaranteed'])
        inspected=service.inspect(self.f.db,body,self.access);self.assertTrue(inspected['license_guard_preserved']);self.assertEqual(inspected['historical']['points'],3)
        blocked=service.request_execution(self.f.db,body,self.actor,'shared-model-blocked',self.access);self.assertEqual(blocked['state'],'blocked');self.assertIsNone(blocked['delegation']['selection']['model_id'])
        reg['tasks'][0]['label']='软件登记发生新版本';(folder/'unified_task_registry.json').write_text(encoded(reg),encoding='utf-8')
        with self.assertRaises(ValueError):service.read_results(self.f.db,body,self.access)


class ModelServiceAPITests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.EnergySnapshots();self.f.setUp();self.env=patch.dict(os.environ,{'CECEP_DB_PATH':str(self.f.root/'auth.sqlite3'),'CECEP_AUTH_REQUIRED':'1','CECEP_ENERGY_DB_PATH':str(self.f.db),'CECEP_KNOWLEDGE_ACCESS_JSON':''});self.env.start()
        app=energy_api.create_app(self.f.db,start_worker=False);attach(app,self.f.db,lambda r:energy_api.report_access(r),lambda r:energy_api.actor(r));self.client=TestClient(app);self.client.__enter__()
        with opened(self.f.db) as c:ctx=context(c,self.f.sid,self.f.day,self.f.cutoff,'reconstruction')
        self.body={**{k:ctx[k] for k in ('source_id','day','cutoff','mode','context_key')},'module':'price_day'}
    def tearDown(self):self.client.__exit__(None,None,None);self.env.stop();self.f.tearDown()
    def login(self,name='model_qa'):
        r=self.client.post('/api/v1/auth/register',json={'username':name,'display_name':'模型服务隔离验核','password':'test-only-model-service-pass','confirm_password':'test-only-model-service-pass'});self.assertEqual(r.status_code,200)
    def test_authenticated_routes_and_blocked_receipt_are_real(self):
        base='/api/v1/energy/model-services'
        self.assertEqual(self.client.get(base,params={'source_id':self.f.sid}).status_code,401);self.login()
        r=self.client.post(base+'/execute',json={'key':'api-model-blocked','payload':self.body});self.assertEqual(r.status_code,200);self.assertEqual(r.json()['state'],'blocked');rid=r.json()['receipt_id']
        receipt=self.client.get(base+'/receipts/'+rid);self.assertEqual(receipt.status_code,200);self.assertFalse(receipt.json()['executed'])
        self.client.post('/api/v1/auth/logout',json={});self.login('other_model_qa');self.assertEqual(self.client.get(base+'/receipts/'+rid).status_code,403)
    def test_unsafe_paths_unknown_fields_and_bad_scope_return_chinese_errors(self):
        self.login();base='/api/v1/energy/model-services'
        for b in ({'module':'price_day'},{**self.body,'path':'/private/model.pkl'},{**self.body,'window_end':'not-time'},{**self.body,'actor':'forged'}):
            r=self.client.post(base+'/inspect',json={'key':'api-invalid-input','payload':b});self.assertEqual(r.status_code,422);self.assertNotIn('KeyError',r.text);self.assertNotIn('isoformat',r.text)
        bad=self.client.post(base+'/execute',json={'key':'evil-origin-model','payload':self.body},headers={'Origin':'https://evil.example'});self.assertEqual(bad.status_code,403)

    def test_read_receipt_does_not_call_write_identity_when_editor_added(self):
        self.login();base='/api/v1/energy/model-services'
        r=self.client.post(base+'/execute',json={'key':'role-monotonic-receipt','payload':self.body});self.assertEqual(r.status_code,200)
        rid=r.json()['receipt_id']
        with patch.object(energy_api,'actor',side_effect=AssertionError('GET must not call write identity')):
            self.assertEqual(self.client.get(base+'/receipts/'+rid).status_code,200)

    def test_nested_types_return_422_instead_of_database_errors(self):
        self.login();url='/api/v1/energy/model-services/inspect'
        for k in ('model_id','run_id','baseline_id','bundle_id','plan_id','measure','operation','window_start'):
            r=self.client.post(url,json={'key':'nested-type-error','payload':{**self.body,k:[]}})
            self.assertEqual(r.status_code,422,k);self.assertNotIn('ProgrammingError',r.text);self.assertNotIn('TypeError',r.text)


if __name__=='__main__':unittest.main()
