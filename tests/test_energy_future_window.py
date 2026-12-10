"""Native future windows; no estimator loading or fabricated market records."""
import unittest
from datetime import datetime,timedelta,timezone
from pathlib import Path
from unittest.mock import patch,Mock
from cecep_console import energy_intraday_forecaster as native
from cecep_console.energy_contracts import hours
from cecep_console.energy_simulation_time import make_policy

class FutureWindowTests(unittest.TestCase):
    def test_existing_current_batch_upgrades_once_and_preserves_new_window(self):
        import json
        from cecep_console.energy_simulation import _window_upgrade_due
        from cecep_console.energy_simulation_effects import ADVICE_PROTOCOL
        c=Mock();c.execute.return_value.fetchone.return_value={'manifest':json.dumps({'original_multivariate_protocol':native.PROTOCOL})}
        at='2025-01-09T09:00:00+00:00';session={'model_ids':{'pv_update':'fixed-power','price_update':'fixed-price'},'rolling_window_hours':4}
        old={'phase':'intraday','business_time':at,'modules':{'pv_update':{'state':'succeeded'},'price_update':{'state':'succeeded'}}}
        self.assertTrue(_window_upgrade_due(c,session,old,at))
        submitted={**old,'rolling_protocol':native.ROLLING_PROTOCOL,'rolling_window_hours':4,'advice_protocol':ADVICE_PROTOCOL}
        self.assertFalse(_window_upgrade_due(c,session,submitted,at))
        completed={**old,'advice_protocol':ADVICE_PROTOCOL,'modules':{m:{'rolling_contract':{'protocol':native.ROLLING_PROTOCOL}} for m in ('pv_update','price_update')}}
        self.assertFalse(_window_upgrade_due(c,session,completed,at))
        self.assertFalse(_window_upgrade_due(c,session,old,'2025-01-09T10:00:00+00:00'))
    def test_review_delay_still_leaves_new_forecasts_for_adoption(self):
        cutoff='2025-01-09T09:00:00+00:00';targets=hours('2025-01-09')
        selected=native.future_targets([{'start_at':r['start'],'end_at':r['end']} for r in targets],cutoff,4)
        self.assertEqual([r['start_at'][11:13] for r in selected],['10','11','12','13'])
        confirmed=datetime.fromisoformat(cutoff)+timedelta(minutes=20)
        self.assertTrue(all(datetime.fromisoformat(r['start_at'])>=confirmed for r in selected))
        late=native.future_targets([{'start_at':r['start'],'end_at':r['end']} for r in targets],'2025-01-09T23:00:00+00:00',4)
        self.assertEqual(late,[])
        with self.assertRaises(ValueError):native.future_targets([],cutoff,15)

    def test_old_current_hour_correction_cannot_silently_become_baseline_adoption(self):
        from cecep_console.energy_simulation_effects import adoption_window
        points=[{'start':'2025-01-09T09:00:00+00:00','pv':12,'price':0,'updated_pv':12,'updated_price':0,'manual':{}},
                {'start':'2025-01-09T10:00:00+00:00','pv':0,'price':0,'updated_pv':None,'updated_price':None,'manual':{}}]
        old=adoption_window(points,'intraday','2025-01-09T09:00:01+00:00')
        self.assertFalse(old['allowed']);self.assertEqual(old['revised_starts'],[])
        points[1]['updated_pv']=0
        new=adoption_window(points,'intraday','2025-01-09T09:20:00+00:00')
        self.assertTrue(new['allowed']);self.assertEqual(new['revised_starts'],['2025-01-09T10:00:00+00:00'])

    def test_multistep_inputs_keep_unknown_covariates_historical(self):
        import numpy as np
        import pandas as pd
        cutoff='2025-01-09T09:00:00+00:00';at=pd.Timestamp(cutoff)
        index=pd.date_range(at-pd.Timedelta(hours=240),periods=245,freq='h')
        names=native.FEATURES['pv_update'];frame=pd.DataFrame({n:np.arange(245,dtype=float)+1 for n in names},index=index)
        frame[native.TARGETS['pv_update']]=np.arange(245,dtype=float)
        frame['solar_da_model_pred_mw']=50.
        frame.loc[frame.index>at,'solar_actual_mw_clean_lag_1h']=np.nan
        selected=native.future_targets([{'start_at':r['start'],'end_at':r['end']} for r in hours('2025-01-09')],cutoff)
        baseline={r['start_at']:50. for r in selected}
        model={'module':'pv_update','manifest':{'original_multivariate_protocol':native.PROTOCOL,'feature_names':names,'output_target':native.TARGETS['pv_update'],'checkpoint_revision':native.REVISION,'native_artifact':{'sha256':native.WEIGHT_SHA},'baseline_asset':{'sha256':native.BASELINE_SHA},'future_input_policy':'known_only_otherwise_historical'}}
        def prepare():
            with patch.object(native,'_frame',return_value=(frame,Path('/isolated-fixture'))),patch.object(native,'baseline_values',return_value=baseline):
                return native.prepare(None,'synthetic-source',model,selected,cutoff,make_policy('2025-01-09'),{'run_id':'fixed-reference','values':baseline})
        result=prepare();self.assertEqual(result['rolling_contract']['target_lead_hours'],[1.,2.,3.,4.])
        for i,row in enumerate(result['matrix']):
            self.assertEqual(row['horizon'],5);self.assertEqual(row['target_index'],i+1)
            self.assertEqual(len(row['past_names'])+len(row['future_names']),10)
            self.assertIn('solar_actual_mw_clean_lag_1h',row['past_names']);self.assertIn('shortwave_radiation',row['past_names'])
            self.assertNotIn('solar_actual_mw_clean_lag_1h',row['future_names'])
            self.assertTrue(all(len(values)==len(row['target_context'])+5 for values in row['past_future']))
        before=[r['target_context'] for r in result['matrix']]
        frame.loc[frame.index>=at,native.TARGETS['pv_update']]=1e12
        self.assertEqual([r['target_context'] for r in prepare()['matrix']],before)

if __name__=='__main__':unittest.main()
