"""Explicit in-memory software examples; no physical forecast accuracy claim."""
import json
import sqlite3
import unittest
import struct

from cecep_console.energy_feature_provenance import validate_values


class FeatureProvenanceTests(unittest.TestCase):
    def setUp(self):
        self.c=sqlite3.connect(':memory:');self.c.row_factory=sqlite3.Row
        self.c.executescript('CREATE TABLE energy_source(id TEXT,meta TEXT,content_hash TEXT);CREATE TABLE energy_interval(id TEXT,source_id TEXT,start_at TEXT,end_at TEXT,values_json TEXT,availability_json TEXT);')
        self.c.execute('INSERT INTO energy_source VALUES(?,?,?)',('source',json.dumps({'fields':[{'key':'power','role':'actual','unit':'MW'},{'key':'weather','role':'external_forecast','unit':'W/m²'}]}),'verified-software-original'))
        self.cutoff='2025-01-01T03:00:00Z'
        for i,value in enumerate((0,4)):
            self.c.execute('INSERT INTO energy_interval VALUES(?,?,?,?,?,?)',(str(i),'source',f'2025-01-01T0{i}:00:00+00:00',f'2025-01-01T0{i+1}:00:00+00:00',json.dumps({'power':value}),json.dumps({'power':{'issued_at':self.cutoff,'available_at':self.cutoff}})))
        self.model={'source_id':'source','manifest':{'feature_sources':{'mean_power':{'field':'power','operation':'rolling','hours':2,'stat':'mean','unit':'MW'}}}}
        self.proof={'feature':'mean_power','field':'power','interval_ids':['0','1'],'role':'aggregated_actual',
                    'target_start':'2025-01-01T00:00:00Z','target_end':'2025-01-01T02:00:00Z',
                    'published_at':self.cutoff,'arrived_at':self.cutoff}

    def tearDown(self):self.c.close()

    def snapshot(self,value=2,proof=None,name='mean_power'):
        return {'start_at':'2025-01-01T02:00:00Z','end_at':'2025-01-01T03:00:00Z',
            'cutoff_at':self.cutoff,
            'feature_names_json':json.dumps([name]),'values_json':json.dumps([value]),
            'provenance_json':json.dumps({'source_hash':'verified-software-original','time_evidence':[proof or self.proof]})}

    def validate(self,*args,**kwargs):
        return validate_values(self.c,self.model,[self.snapshot(*args,**kwargs)],self.cutoff)

    def test_actual_window_recomputes_zero_and_nonzero_without_filling(self):
        result=self.validate();self.assertEqual(result['matched_values'],1);self.assertEqual(result['source_intervals'],2)
        with self.assertRaisesRegex(ValueError,'数值'):self.validate(value=200)

    def test_early_claim_does_not_override_late_source_arrival(self):
        self.c.execute('UPDATE energy_interval SET availability_json=? WHERE id=?',(json.dumps({'power':{'issued_at':self.cutoff,'available_at':'2025-01-01T04:00:00Z'}}),'1'))
        with self.assertRaisesRegex(ValueError,'真实发布'):self.validate()

    def test_duplicate_foreign_and_incomplete_windows_are_not_substituted(self):
        for ids in (['0','0'],['foreign'],['0']):
            with self.subTest(ids=ids),self.assertRaises(ValueError):self.validate(proof={**self.proof,'interval_ids':ids})
        self.c.execute("UPDATE energy_interval SET source_id='other' WHERE id='1'")
        with self.assertRaisesRegex(ValueError,'其他来源'):self.validate()

    def test_preprocessing_and_units_cannot_be_invented_from_feature_name(self):
        self.model['manifest']['feature_sources']={}
        with self.assertRaisesRegex(ValueError,'未登记'):self.validate()
        self.model['manifest']['feature_sources']={'mean_power':{'field':'power','operation':'rolling','hours':2,'stat':'mean','unit':'kW'}}
        with self.assertRaisesRegex(ValueError,'单位'):self.validate()

    def test_calendar_must_match_real_target_not_just_name_and_shape(self):
        p={'feature':'hour','role':'calendar','deterministic_calendar':True,'target_start':'2025-01-01T02:00:00Z','target_end':'2025-01-01T03:00:00Z'}
        self.assertEqual(self.validate(value=2,proof=p,name='hour')['matched_values'],1)
        with self.assertRaisesRegex(ValueError,'数值'):self.validate(value=0,proof=p,name='hour')

    def test_source_content_and_claimed_window_remain_bound(self):
        with self.assertRaisesRegex(ValueError,'所称窗口'):self.validate(proof={**self.proof,'target_end':'2025-01-01T01:00:00Z'})
        self.c.execute("UPDATE energy_source SET content_hash='other'")
        with self.assertRaisesRegex(ValueError,'原件内容'):self.validate()

    def test_legitimate_future_forecast_and_future_actual_are_distinct(self):
        start,end='2025-01-02T00:00:00Z','2025-01-02T01:00:00Z'
        self.c.execute('INSERT INTO energy_interval VALUES(?,?,?,?,?,?)',('future','source',start,end,
            json.dumps({'weather':0,'power':0}),json.dumps({k:{'issued_at':'2025-01-01T01:00:00Z','available_at':'2025-01-01T02:00:00Z'} for k in ('weather','power')})))
        for field,unit,allowed in [('weather','W/m²',True),('power','MW',False)]:
            self.model['manifest']['feature_sources']={'target':{'field':field,'unit':unit,'operation':'direct'}}
            proof={'feature':'target','field':field,'role':'external_forecast','interval_ids':['future'],'target_start':start,'target_end':end,'published_at':'2025-01-01T01:00:00Z','arrived_at':'2025-01-01T02:00:00Z'}
            snap=self.snapshot(0,proof,'target');snap.update(start_at=start,end_at=end)
            if allowed:self.assertEqual(validate_values(self.c,self.model,[snap],self.cutoff)['matched_values'],1)
            else:
                with self.assertRaisesRegex(ValueError,'真实发布'):validate_values(self.c,self.model,[snap],self.cutoff)

    def test_early_but_false_provenance_timestamp_is_not_accepted(self):
        with self.assertRaisesRegex(ValueError,'实际来源记录'):self.validate(proof={**self.proof,'arrived_at':'2025-01-01T02:00:00Z'})

    def test_native_float32_representation_requires_registered_contract(self):
        self.c.execute('UPDATE energy_interval SET values_json=? WHERE id=?',(json.dumps({'power':.1}),'1'))
        contract={'field':'power','operation':'lag','hours':1,'unit':'MW','dtype':'float32'}
        self.model['manifest']['feature_sources']={'mean_power':contract}
        proof={**self.proof,'interval_ids':['1'],'target_start':'2025-01-01T01:00:00Z'}
        value=struct.unpack('!f',struct.pack('!f',.1))[0]
        self.assertEqual(self.validate(value=value,proof=proof)['matched_values'],1)
        del contract['dtype']
        with self.assertRaisesRegex(ValueError,'数值'):self.validate(value=value,proof=proof)

    def test_source_cleaning_and_output_clipping_have_distinct_order(self):
        self.c.execute('UPDATE energy_interval SET values_json=? WHERE id=?',(json.dumps({'power':-4}),'0'))
        contract=self.model['manifest']['feature_sources']['mean_power'];contract['source_clip_min']=0
        self.assertEqual(self.validate(value=2)['matched_values'],1)
        del contract['source_clip_min'];contract['clip_min']=0
        self.assertEqual(self.validate(value=0)['matched_values'],1)
        with self.assertRaisesRegex(ValueError,'数值'):self.validate(value=2)
        self.assertEqual(json.loads(self.c.execute("SELECT values_json FROM energy_interval WHERE id='0'").fetchone()[0])['power'],-4)

    def test_extreme_source_arithmetic_fails_as_business_validation(self):
        self.c.execute('UPDATE energy_interval SET values_json=?',(json.dumps({'power':1e308}),))
        with self.assertRaisesRegex(ValueError,'有效数值范围'):self.validate(value=0)

    def test_later_run_cutoff_does_not_legalize_a_backdated_snapshot(self):
        snapshot=self.snapshot();snapshot['cutoff_at']='2025-01-01T02:00:00Z'
        with self.assertRaisesRegex(ValueError,'真实发布'):validate_values(self.c,self.model,[snapshot],self.cutoff)

    def test_registered_calendar_timezone_is_preserved(self):
        self.model['manifest']['feature_timezone']='Asia/Shanghai'
        start,end='2025-01-01T18:00:00Z','2025-01-01T19:00:00Z'
        proof={'feature':'hour','role':'calendar','deterministic_calendar':True,'target_start':start,'target_end':end}
        snap=self.snapshot(2,proof,'hour');snap.update(start_at=start,end_at=end)
        self.assertEqual(validate_values(self.c,self.model,[snap],self.cutoff)['matched_values'],1)
        snap['values_json']='[18]'
        with self.assertRaisesRegex(ValueError,'数值'):validate_values(self.c,self.model,[snap],self.cutoff)


if __name__=='__main__':unittest.main()
