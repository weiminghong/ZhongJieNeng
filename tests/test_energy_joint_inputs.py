"""Explicit software contracts. Actual frozen-model calls have separate receipts."""
import json,unittest
from copy import deepcopy
from unittest.mock import Mock,patch
from cecep_console import energy_joint_contract as contract
from cecep_console import energy_joint_inputs as inputs
from cecep_console.energy_simulation_time import make_policy
from cecep_console.energy_contracts import hours


def model(role):
    return {'module':'pv_day' if role=='pv_seed' else 'price_update' if role=='price_predeclaration' else role,'manifest':{'joint_protocol':contract.PROTOCOL,'joint_role':role,
            'feature_names':list(contract.FEATURES[role]),'output_target':contract.TARGETS[role],'checkpoint_revision':contract.REVISION,
            'native_artifact':{'sha256':contract.WEIGHT_SHA},'day_context':contract.DAY_CONTEXT,'update_context':contract.UPDATE_CONTEXT,
            'baseline_history_days':contract.BASELINE_DAYS,'future_input_policy':'known_or_frozen_upstream_otherwise_historical',
            'builder_sources':{k:{} for k in contract.BUILDERS}}}


class JointInputTests(unittest.TestCase):
    def test_predeclaration_uses_new_supply_and_excludes_unknown_target_day_prices(self):
        import pandas as pd
        import numpy as np
        cutoff='2025-12-30T12:00:00+00:00';at=pd.Timestamp(cutoff)
        index=pd.date_range(at-pd.Timedelta(hours=336),periods=372,freq='h')
        names=contract.FEATURES['price_predeclaration']
        frame=pd.DataFrame({n:np.arange(372,dtype=float)+1 for n in names if n!=contract.SUPPLY},index=index)
        frame['rt_minus_da_lmp']=1.;frame['dam_lmp']=2.
        frame.loc[index>=at,['dam_lmp']]=np.nan
        generation=pd.DataFrame({'solar_actual_mw_clean':np.arange(372,dtype=float)},index=index)
        generation.loc[index>=at,'solar_actual_mw_clean']=np.nan
        cache={'spread':frame,'generation':generation,'price':frame.copy()}
        path={t.isoformat():10.+i for i,t in enumerate(pd.date_range(at,periods=36,freq='h'))}
        def ref(c,rid,*args,**kwargs):return {'run_id':rid,'values':path,'cutoff':cutoff,'content_hash':rid}
        targets=[{'start_at':p['start'],'end_at':p['end']} for p in hours('2025-12-31')]
        with patch.object(inputs,'reference',side_effect=ref),patch.object(inputs,'source',return_value={'content_hash':'synthetic'}):
            result=inputs.prepare(None,'synthetic',model('price_predeclaration'),targets,cutoff,make_policy('2025-12-31'),cache=cache,dependency_id='new-power',baseline_id='new-price')
        native=result['native_input'];self.assertEqual(native['indices'],list(range(12,36)))
        self.assertIn(contract.SUPPLY,native['future_names']);self.assertIn('dam_lmp',native['past_names'])
        self.assertEqual(result['baseline_values'],path)

    def test_original_features_and_new_feedback_channels_have_distinct_contracts(self):
        for role,count in [('pv_seed',10),('pv_day',10),('price_day',19),('pv_update',10),('price_update',19)]:
            m=model(role);self.assertIsNone(contract.contract_issue(m));self.assertEqual(len(m['manifest']['feature_names']),count)
            bad=deepcopy(m);bad['manifest']['feature_names']=bad['manifest']['feature_names'][:-1]
            self.assertIsNotNone(contract.contract_issue(bad))
        self.assertEqual(model('price_day')['manifest']['feature_names'][:-1],contract.DAY_PRICE)

    def test_physical_power_is_independent_of_price_and_supplies_price_model(self):
        import pandas as pd
        import numpy as np
        cutoff='2025-12-30T12:00:00+00:00';at=pd.Timestamp(cutoff);index=pd.date_range(at-pd.Timedelta(hours=336),periods=372,freq='h')
        names=set(contract.DAY_POWER+contract.DAY_PRICE)
        frame=pd.DataFrame({n:np.arange(372,dtype=float)+1 for n in names},index=index)
        frame['solar_actual_mw_clean']=np.arange(372,dtype=float)
        frame['dam_lmp']=10.
        frame.loc[frame.index>=at,['direct_radiation','shortwave_radiation']]=np.nan
        cache={'generation':frame.copy(),'price':frame.copy(),'spread':frame.copy()}
        path={t.isoformat():-3.+i/10 for i,t in enumerate(pd.date_range(at,periods=36,freq='h'))}
        reference={'run_id':'isolated-new-power','source_id':'synthetic','cutoff':cutoff,'values':path,'content_hash':'software-source-hash'}
        targets=[{'start_at':p['start'],'end_at':p['end']} for p in hours('2025-12-31')]
        def prepare(role='pv_day',dependency=None):
            with patch.object(inputs,'reference',return_value=reference),patch.object(inputs,'source',return_value={'content_hash':'synthetic-source'}):
                return inputs.prepare(None,'synthetic',model(role),targets,cutoff,make_policy('2025-12-31'),cache=cache,dependency_id=dependency)
        result=prepare();native=result['native_input'];self.assertEqual(native['horizon'],36);self.assertEqual(native['indices'],list(range(12,36)))
        self.assertEqual(len(native['target_context']),336);self.assertNotIn(contract.PRICE,native['future_names']+native['past_names']);self.assertIn('direct_radiation',native['past_names'])
        cache['price']['dam_lmp']=1e9
        self.assertEqual(prepare()['native_input'],native)
        with self.assertRaises(ValueError):prepare(dependency='forbidden-price')
        priced=prepare('price_day',reference['run_id'])['native_input']
        position=priced['future_names'].index(contract.SUPPLY);self.assertEqual(priced['past_future'][position][-36:],np.asarray(list(path.values()),dtype=np.float32).tolist())
        before=deepcopy(native);cache['generation'].loc[index>=at,'solar_actual_mw_clean']=1e12
        self.assertEqual(prepare()['native_input'],before)

    def test_legacy_contract_remains_readable_but_cannot_execute_as_current(self):
        m=model('pv_day');m['manifest']['joint_protocol']=contract.LEGACY_PROTOCOL
        m['manifest']['feature_names']=contract.DAY_POWER+[contract.PRICE]
        self.assertIsNone(contract.contract_issue(m))
        with self.assertRaisesRegex(ValueError,'旧量价调用版本'):
            inputs.prepare(None,'synthetic',m,[],'2025-12-30T12:00:00Z',make_policy('2025-12-31'))

    def test_unknown_history_never_becomes_default_zero_but_real_zero_is_valid(self):
        import pandas as pd
        import numpy as np
        with self.assertRaises(ValueError):inputs._filled(pd.Series([np.nan,np.nan]))
        self.assertEqual(inputs._filled(pd.Series([0.,0.])).tolist(),[0.,0.])

    def test_recorded_wrong_source_and_wrong_cutoff_cannot_be_coupling(self):
        c=Mock();record={'source_id':'one','origin':'recorded','module':'pv_day','day':'2025-12-31','cutoff_at':'2025-12-30T12:00:00+00:00',
                        'input_json':json.dumps({'joint_protocol':contract.PROTOCOL,'native_output':{'future_points':[{'start':'2025-12-31T00:00:00+00:00','value':0.}]}})}
        c.execute.return_value.fetchone.return_value=record
        with self.assertRaises(ValueError):inputs.reference(c,'recorded','one')
        record['origin']='inference'
        with self.assertRaises(ValueError):inputs.reference(c,'new','other')
        with self.assertRaises(ValueError):inputs.reference(c,'new','one',cutoff='2025-12-30T13:00:00Z')
        ref=inputs.reference(c,'new','one',cutoff='2025-12-30T12:00:00Z',module='pv_day')
        self.assertEqual(list(ref['values'].values()),[0.])
        with self.assertRaises(ValueError):inputs.reference(c,'new','one',graph_key='another-code-version')
        with self.assertRaises(ValueError):inputs.reference(c,'new','one',role='pv_day',stage='day_power_feedback')

    def test_residual_interval_is_not_reverse_derived_from_clipped_power_interval(self):
        from cecep_console.energy_joint_views import interval
        start='2025-12-31T12:00:00+00:00'
        run={'id':'software-run','origin':'inference','source_id':'synthetic','day':'2025-12-31','module':'pv_update','model_id':'software-model',
             'input_json':json.dumps({'joint_protocol':contract.PROTOCOL,'session_id':'software-round','native_output':{'future_points':[
                 {'start':start,'lower':0.,'q50':0.,'upper':5.,'raw_lower':-100.,'raw_q50':-30.,'raw_upper':-15.}]}})}
        raw=interval(None,run,start,'correction');level=interval(None,run,start)
        self.assertEqual((raw['q10'],raw['q50'],raw['q90']),(-100.,-30.,-15.))
        self.assertEqual((level['q10'],level['q50'],level['q90']),(0.,0.,5.))
        self.assertFalse(raw['joint_calibration_claimed'])

if __name__=='__main__':unittest.main()
