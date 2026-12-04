"""Explicit synthetic protocol fixtures; no weather forecast or field achievement.

These tests exercise exact-sample evaluation, permissions, immutable receipts,
and the absence of fallback inference. They never train/download real assets.
"""
from dataclasses import replace
from datetime import datetime,timedelta,timezone
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from cecep_console import energy_weather_services as w
from cecep_console.energy_weather_services_api import attach
from cecep_console.energy_store import initialize,opened,encoded,digest,ident,now
from cecep_console.knowledge_core import Access


class WeatherServices(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.db=Path(self.temp.name)/'energy.sqlite3';initialize(self.db)
        self.actor='test:weather';self.access=Access(principal=self.actor)
        self.issue=datetime(2025,1,1,tzinfo=timezone.utc);self.start=self.t(60);self.end=self.t(180)
        self.registry=patch.dict(w._ADAPTERS,{},clear=True);self.registry.start()
        self.refs={}
        for kind,values in [('nwp_background',[110,220]),('corrected_forecast',[105,210]),('station_observation',[100,200])]:
            self.refs[kind]=self.product(kind,values)

    def tearDown(self):self.registry.stop();self.temp.cleanup()
    def t(self,minutes):return (self.issue+timedelta(minutes=minutes)).isoformat()

    def product(self,kind,values=None,metadata=None,field=None,cell=None,step=60,row_timing=True):
        sid=ident('synthetic_source');pid=ident('synthetic_product');key='synthetic_irradiance'
        p={'id':pid,'kind':kind,'field_key':key,'object_id':'explicit_software_station','spatial_key':'explicit_software_grid',
           'unit':'W/m²','quantity':'global_horizontal_irradiance','provenance':'显式软件夹具，非现场资料',
           'quality_basis':'软件质量规则测试','quality_state':'verified','interval_minutes':step,
           'issued_at':self.t(0),'available_at':self.t(0) if kind!='station_observation' else self.t(240),
           'valid_start':self.start,'valid_end':self.end,'observation_class':'A','calibration_basis':'软件校准字段测试',
           'issue_basis':'显式软件起报记录','arrival_basis':'显式软件到达记录',
           'background_reference':self.refs.get('nwp_background')}
        p.update(metadata or {})
        f={'key':key,'name':'显式测试辐照度','unit':'W/m²','role':'actual' if kind=='station_observation' else 'external_forecast','spatial_scope':'explicit_software_grid'}
        f.update(field or {})
        meta={'source_mode':'synthetic','fields':[f],'weather_products':[p]}
        with opened(self.db,True) as c:
            c.execute('INSERT INTO energy_source VALUES(?,?,?,?,?)',(sid,now(),digest({'fixture':sid}),digest(meta),encoded(meta)))
            for i,v in enumerate(values if values is not None else [110,220]):
                start=self.issue+timedelta(minutes=60+i*step);end=start+timedelta(minutes=step)
                a={key:{**({'available_at':p['available_at'],'issued_at':p['issued_at']} if row_timing else {}),**(cell or {})}}
                c.execute('INSERT INTO energy_interval VALUES(?,?,?,?,?,?,?,?,?,?)',(ident('i'),sid,start.isoformat(),end.isoformat(),p['available_at'] if row_timing else None,p['issued_at'] if row_timing else None,i+1,encoded({key:v}),encoded({key:v}),encoded(a)))
        return {'source_id':sid,'product_id':pid}

    def body(self,**overrides):
        return {'task':'short_term','background':self.refs['nwp_background'],'corrected':self.refs['corrected_forecast'],
                'observation':self.refs['station_observation'],'start':self.start,'end':self.end,'observed_until':self.t(300),**overrides}
    def evaluate(self,**overrides):return w.evaluate(self.db,self.body(**overrides),self.actor,ident('eval'),self.access)
    def adapter(self,**kwargs):
        a=w.FrozenAdapter('synthetic-correction','software-v1','a'*64,'short_term','corrected_forecast',60,0,4320,'W/m²',('nwp_background',),lambda:True,
                          lambda p:[{'start':r['start'],'end':r['end'],'value':r['value']-10} for r in p['series'][0]['rows']],source_mode='synthetic')
        a=replace(a,**kwargs);w.register_adapter(a);return a
    def preparation(self,**overrides):
        body={'task':'short_term','adapter_key':'synthetic-correction','products':[self.refs['nwp_background']],
              'cutoff':self.t(0),'start':self.start,'end':self.end,**overrides}
        return w.prepare(self.db,body,self.actor,ident('prepare'),self.access)

    def test_exact_same_samples_metrics_and_persistent_receipt(self):
        r=self.evaluate();self.assertEqual(r['state'],'succeeded')
        self.assertEqual(r['source_mode'],'synthetic');self.assertEqual(r['phase'],'task_evaluation')
        self.assertAlmostEqual(r['metrics']['background_rmse'],(250)**.5)
        self.assertAlmostEqual(r['metrics']['relative_reduction'],.5)
        self.assertEqual(r['metrics']['count'],2);self.assertFalse(r['project_acceptance_established'])
        self.assertEqual(w.get_receipt(self.db,r['receipt_id'],self.access),r)
        with opened(self.db,True) as c:
            with self.assertRaises(Exception):c.execute("UPDATE energy_action SET detail='{}' WHERE object_id=?",(r['receipt_id'],))

    def test_missing_sample_is_retained_and_not_dropped(self):
        r=self.evaluate(corrected=self.product('corrected_forecast',[105,None]))
        self.assertEqual(r['state'],'blocked');self.assertIsNone(r['metrics']);self.assertEqual(len(r['samples']),2)
        self.assertEqual(r['samples'][1]['states'][1],'missing')

    def test_late_observation_is_not_a_zero(self):
        r=self.evaluate(observed_until=self.t(180));self.assertEqual(r['state'],'blocked')
        self.assertIsNone(r['metrics']);self.assertEqual(r['samples'][0]['states'][2],'not_available')

    def test_late_forecast_and_row_issue_are_blocked(self):
        r=self.evaluate(corrected=self.product('corrected_forecast',metadata={'available_at':self.t(120)}))
        self.assertIn('预报在目标开始后才到达，不能作为事前效果样本',r['blockers'])
        self.refs['nwp_background']=self.product('nwp_background',cell={'issued_at':self.t(15)});self.refs['corrected_forecast']=self.product('corrected_forecast')
        r=self.evaluate()
        self.assertIsNone(r['metrics']);self.assertEqual(r['samples'][0]['states'][0],'issue_mismatch')

    def test_reanalysis_and_manual_correction_never_become_truth(self):
        r=self.evaluate(observation=self.product('reanalysis',field={'role':'reanalysis'}))
        self.assertEqual(r['state'],'blocked')
        r=self.evaluate(observation=self.product('station_observation',field={'role':'research_correction'}))
        self.assertEqual(r['state'],'blocked')

    def test_station_grid_unit_quantity_and_native_interval_mismatch(self):
        for patch_meta in ({'object_id':'different'},{'spatial_key':'different'},{'quantity':'different'}, {'unit':'MW'},{'interval_minutes':15}):
            with self.subTest(patch_meta=patch_meta):
                r=self.evaluate(corrected=self.product('corrected_forecast',metadata=patch_meta));self.assertEqual(r['state'],'blocked')

    def test_zero_background_error_has_undefined_relative_improvement(self):
        self.refs['nwp_background']=self.product('nwp_background',[100,200]);self.refs['corrected_forecast']=self.product('corrected_forecast')
        r=self.evaluate()
        self.assertEqual(r['state'],'succeeded');self.assertEqual(r['metrics']['background_rmse'],0)
        self.assertIsNone(r['metrics']['relative_reduction']);self.assertIsNotNone(r['metrics']['relative_reduction_reason'])

    def test_degradation_is_not_clipped_to_improvement(self):
        r=self.evaluate(corrected=self.product('corrected_forecast',[120,240]))
        self.assertAlmostEqual(r['metrics']['relative_reduction'],-1)

    def test_idempotence_actor_and_changed_payload(self):
        body=self.body();a=w.evaluate(self.db,body,self.actor,'weather-fixed-key',self.access)
        b=w.evaluate(self.db,body,self.actor,'weather-fixed-key',self.access);self.assertEqual(a,b)
        with self.assertRaises(ValueError):w.evaluate(self.db,{**body,'observed_until':self.t(301)},self.actor,'weather-fixed-key',self.access)
        with self.assertRaises(PermissionError):w.evaluate(self.db,body,'someone-else','another-key',self.access)
        with self.assertRaises(PermissionError):w.catalog(self.db,self.refs['nwp_background']['source_id'],None)

    def test_no_adapter_no_fake_prediction(self):
        p=self.preparation();self.assertEqual(p['state'],'blocked')
        r=w.execute(self.db,{'preparation_id':p['receipt_id']},self.actor,'weather-no-adapter',self.access)
        self.assertEqual(r['state'],'blocked');self.assertEqual(r['rows'],[])

    def test_frozen_adapter_fixed_input_output_and_actual_production_clock(self):
        called=[]
        def predict(p):
            called.append(p['adapter']['version'])
            return [{'start':r['start'],'end':r['end'],'value':r['value']-10} for r in p['series'][0]['rows']]
        self.adapter(predict=predict);p=self.preparation();self.assertEqual(p['state'],'ready')
        r=w.execute(self.db,{'preparation_id':p['receipt_id']},self.actor,'weather-execute-once',self.access)
        self.assertEqual(r['state'],'succeeded');self.assertEqual([x['value'] for x in r['rows']],[100,210])
        self.assertEqual(r['source_mode'],'synthetic');self.assertTrue(r['product']['historical_reconstruction'])
        self.assertNotEqual(r['product']['available_at'],self.t(0))
        again=w.execute(self.db,{'preparation_id':p['receipt_id']},self.actor,'weather-execute-once',self.access)
        self.assertEqual(r,again);self.assertEqual(called,['software-v1'])
        e=self.evaluate(corrected={'receipt_id':r['receipt_id']});self.assertEqual(e['state'],'blocked')

    def test_asset_failure_and_bad_output_are_persisted_without_exception_details(self):
        for name,change in [('asset',{'verify':lambda:False}),('duplicate',{'predict':lambda p:[{'start':self.start,'end':self.t(120),'value':1}]*2}),('nan',{'predict':lambda p:[{'start':self.start,'end':self.t(120),'value':float('nan')}]*2})]:
            with self.subTest(name=name):
                w._ADAPTERS.clear();self.adapter(**change);p=self.preparation()
                r=w.execute(self.db,{'preparation_id':p['receipt_id']},self.actor,ident('exec'),self.access)
                self.assertEqual(r['state'],'failed');self.assertEqual(r['rows'],[])

    def test_native_hourly_not_claimed_as_quarter_hour(self):
        self.adapter(task='nowcast',output_kind='nowcast',interval_minutes=15,min_lead_minutes=15,max_lead_minutes=240)
        p=self.preparation(task='nowcast');self.assertEqual(p['state'],'blocked')
        self.assertTrue(any('粒度' in x for x in p['blockers']))

    def test_time_window_and_qualified_observation(self):
        r=self.evaluate(observation=self.product('station_observation',metadata={'observation_class':'B'}))
        self.assertEqual(r['state'],'blocked')
        r=self.evaluate(corrected=self.product('corrected_forecast',metadata={'issued_at':self.t(-60)}))
        self.assertEqual(r['state'],'blocked')
        self.adapter();p=self.preparation(end=self.t(73*60));self.assertEqual(p['state'],'blocked')

    def test_cloud_metadata_alone_cannot_pass(self):
        self.adapter(required_kinds=('nwp_background','cloud_image'))
        cloud=self.product('cloud_image',field={'role':'cloud_image'})
        p=self.preparation(products=[self.refs['nwp_background'],cloud]);self.assertEqual(p['state'],'blocked')
        self.assertTrue(any('图像资产' in x for x in p['blockers']))

    def test_unknown_data_has_explicit_background_without_fake_products(self):
        ref=self.product('reanalysis',field={'role':'reanalysis'})
        r=w.catalog(self.db,ref['source_id'],self.access)
        self.assertEqual(r['historical_background'][0]['role'],'reanalysis');self.assertEqual(r['adapters'],[])

    def test_quality_and_cell_availability_preserved(self):
        self.refs['nwp_background']=self.product('nwp_background',cell={'quality':'bad'});self.refs['corrected_forecast']=self.product('corrected_forecast')
        r=self.evaluate()
        self.assertEqual(r['samples'][0]['states'][0],'quality_rejected');self.assertIsNone(r['metrics'])
        self.refs['nwp_background']=self.product('nwp_background',cell={'available_at':self.t(400)});self.refs['corrected_forecast']=self.product('corrected_forecast')
        r=self.evaluate()
        self.assertEqual(r['samples'][0]['states'][0],'not_available')

    def test_cell_late_forecast_is_rejected_even_after_observation_arrives(self):
        r=self.evaluate(corrected=self.product('corrected_forecast',cell={'available_at':self.t(90)}))
        self.assertEqual(r['state'],'blocked');self.assertIsNone(r['metrics'])
        self.assertEqual(r['samples'][0]['states'][1],'forecast_late')

    def test_background_binding_and_permission_changes_are_enforced_on_replay(self):
        r=self.evaluate(corrected=self.product('corrected_forecast',metadata={'background_reference':None}))
        self.assertEqual(r['state'],'blocked')
        body=self.body();w.evaluate(self.db,body,self.actor,'weather-access-replay',self.access)
        reduced=replace(self.access,environments=('research',))
        with self.assertRaises(PermissionError):w.evaluate(self.db,body,self.actor,'weather-access-replay',reduced)

    def test_missing_issue_and_arrival_proof_is_not_repaired(self):
        r=self.evaluate(corrected=self.product('corrected_forecast',metadata={'arrival_basis':None}))
        self.assertEqual(r['state'],'blocked');self.assertIsNone(r['metrics'])

    def test_product_declaration_does_not_replace_raw_arrival_records(self):
        r=self.evaluate(corrected=self.product('corrected_forecast',row_timing=False))
        self.assertEqual(r['state'],'blocked');self.assertIsNone(r['metrics'])
        self.assertEqual(r['samples'][0]['states'][1],'arrival_unproven')

    def test_true_native_quarter_hour_evaluation_is_not_hourly_duplication(self):
        refs={}
        for kind,values in [('nwp_background',[110,220,330,440]),('nowcast',[105,210,315,420]),('station_observation',[100,200,300,400])]:
            metadata={'valid_end':self.t(120)}
            if kind=='nowcast':metadata['background_reference']=refs['nwp_background']
            refs[kind]=self.product(kind,values,metadata=metadata,step=15)
        r=self.evaluate(task='nowcast',background=refs['nwp_background'],corrected=refs['nowcast'],observation=refs['station_observation'],end=self.t(120))
        self.assertEqual(r['state'],'succeeded');self.assertEqual(r['metrics']['count'],4)
        self.assertEqual(len({s['start'] for s in r['samples']}),4)

    def test_api_auth_roles_origin_and_errors(self):
        app=FastAPI();attach(app,self.db,lambda request:self.access,lambda request:self.actor)
        client=TestClient(app)
        r=client.post('/api/v1/energy/weather-services/evaluate',json={'key':'test-api-weather','payload':self.body()})
        self.assertEqual(r.status_code,200,r.text);self.assertEqual(r.json()['state'],'succeeded')
        r=client.post('/api/v1/energy/weather-services/execute',json={'key':'test-api-weather2','payload':{'path':'arbitrary'}})
        self.assertEqual(r.status_code,422)
        r=client.post('/api/v1/energy/weather-services/evaluate',json={'key':'test-api-weather3','payload':self.body()},headers={'origin':'https://untrusted.example'})
        self.assertEqual(r.status_code,403)
        self.access=replace(self.access,roles=('reader',))
        r=client.post('/api/v1/energy/weather-services/evaluate',json={'key':'test-api-weather4','payload':self.body()})
        self.assertEqual(r.status_code,403)


if __name__=='__main__':unittest.main()
