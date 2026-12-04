"""Original-provider input and output contracts; all native outputs are fixtures."""
from datetime import datetime,timedelta
import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from tests import test_energy_workflow as fixtures
from cecep_console import energy_original_forecaster as original
from cecep_console.energy_simulation_time import make_policy
from cecep_console.energy_store import opened,encoded,ident


class OriginalForecasterTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.EnergyFlow(methodName='runTest');self.f.setUp();self.policy=make_policy('2025-01-02')
        cutoff=datetime.fromisoformat(self.policy['day_ahead_cutoff'])
        with opened(self.f.db,write=True) as c:
            for i in range(1,201):
                at=cutoff-timedelta(hours=i)
                if c.execute('SELECT 1 FROM energy_interval WHERE source_id=? AND start_at=?',(self.f.sid,at.isoformat())).fetchone():continue
                values=encoded({'solar_actual_mw':20.,'dam_lmp':-4.,'rt_lmp':-6.,'rt_minus_da_lmp':-2.})
                c.execute('INSERT INTO energy_interval VALUES(?,?,?,?,?,?,?,?,?,?)',(ident('interval'),self.f.sid,at.isoformat(),(at+timedelta(hours=1)).isoformat(),None,None,-i,values,values,'{}'))
    def tearDown(self):self.f.tearDown()
    def model(self,module):
        return {'module':module,'name':'原模型 · 显式单元夹具','manifest':{'original_sequence_protocol':original.PROTOCOL,'checkpoint_revision':original.REVISION,
            'native_python':'explicit-unit-fixture','sdk_manifest':{'path':'sdk.json','sha256':'a'*64},
            'native_artifact':{'path':'model.safetensors','sha256':original.WEIGHT_SHA,'config_path':'config.json','config_sha256':'a'*64}}}
    def test_daily_context_never_reads_target_day_and_preserves_lead(self):
        with opened(self.f.db) as c:
            targets=[dict(r) for r in c.execute('SELECT * FROM energy_interval WHERE source_id=? AND substr(start_at,1,10)=? ORDER BY start_at',(self.f.sid,'2025-01-02'))]
            first=original.prepare(c,self.f.sid,self.model('pv_day'),targets,self.policy['day_ahead_cutoff'],self.policy)
            for target in targets:target['values_json']=encoded({'solar_actual_mw':1e30})
            second=original.prepare(c,self.f.sid,self.model('pv_day'),targets,self.policy['day_ahead_cutoff'],self.policy)
        self.assertTrue(first['ready']);self.assertEqual(first['values_hash'],second['values_hash'])
        self.assertEqual(first['matrix'][0]['lead'],12);self.assertEqual(first['matrix'][-1]['lead'],35)
        self.assertLessEqual(first['snapshots'][0]['evidence'][0]['window_end'],self.policy['day_ahead_cutoff'])
        self.assertEqual(first['snapshots'][0]['feature_names'],original.NAMES)
    def test_update_cannot_borrow_a_missing_baseline(self):
        with opened(self.f.db) as c:
            target=dict(c.execute('SELECT * FROM energy_interval WHERE source_id=? AND start_at=?',(self.f.sid,self.policy['start'])).fetchone())
            result=original.prepare(c,self.f.sid,self.model('pv_update'),[target],self.policy['start'],self.policy)
        self.assertFalse(result['ready']);self.assertTrue(result['issues'][0]['blocking'])
    def test_native_level_and_business_delta_remain_distinct(self):
        m=self.model('pv_update');payload={'groups':[{'values':[88.],'lower':[80.],'upper':[95.]}]}
        with patch.object(original,'checked',return_value=self.f.root/'model.safetensors'),patch.object(original,'sdk_verified'),patch.object(original.subprocess,'run',return_value=SimpleNamespace(returncode=0,stdout=json.dumps(payload))):
            values=original.predict(m,self.f.root,[{'history':[1.]*168,'baseline':100.,'lead':0}])
        self.assertEqual(values,[-12.]);self.assertEqual(m['_native_output']['levels'],[88.]);self.assertEqual(m['_native_output']['bounds'],[[80.,95.]])
    def test_negative_spread_and_price_anchor_are_not_clipped(self):
        m=self.model('price_update');payload={'groups':[{'values':[-5.],'lower':[-9.],'upper':[-2.]}]}
        with patch.object(original,'checked',return_value=self.f.root/'model.safetensors'),patch.object(original,'sdk_verified'),patch.object(original.subprocess,'run',return_value=SimpleNamespace(returncode=0,stdout=json.dumps(payload))):
            values=original.predict(m,self.f.root,[{'history':[-1.]*168,'baseline':30.,'lead':0}])
        self.assertEqual(values,[-5.]);self.assertEqual(m['_native_output']['bounds'],[[21.,28.]])
    def test_missing_sequence_is_not_replaced_with_zero(self):
        with self.assertRaises(ValueError):original.fill([None]*300)
        values=[float(i) for i in range(170)];values[20]=None
        self.assertEqual(original.fill(values)[20],20.)


if __name__=='__main__':unittest.main()
