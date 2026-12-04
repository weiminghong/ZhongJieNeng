"""Small explicit software fixtures; never train or simulate business evidence."""
import csv
import hashlib
import json
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from tests import test_energy_snapshots as fixtures
from cecep_console import energy_factor_evidence as factors
from cecep_console.energy_factor_evidence_api import attach
from cecep_console.energy_views import context
from cecep_console.energy_store import opened, encoded
from cecep_console.knowledge_core import Access


class FactorEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.EnergySnapshots();self.f.setUp();self.access=Access(principal='test:factors')
    def tearDown(self):self.f.tearDown()
    def body(self, mode='reconstruction',cutoff=None):
        with opened(self.f.db) as c:ctx=context(c,self.f.sid,self.f.day,cutoff or self.f.cutoff,mode)
        return {**{k:ctx[k] for k in ('source_id','day','cutoff','mode','context_key')},'module':'pv_day','selected_start':self.f.times[0]}
    def read(self,body=None,**kwargs):return factors.evidence(self.f.db,body or self.body(),access=self.access,**kwargs)
    def archive(self):
        summary={'modules':{'day_ahead_generation':{'feature_count':7,'model':'fixture_other_model','family':'lightgbm','target':'fixture_target','train_rows':11,'test_rows':7}},'start':self.f.times[0],'end':self.f.times[-1],'rows':3,'permutation_repeats':3,'shap_sample_size':'all'}
        (self.f.root/'summary.json').write_text(encoded(summary),encoding='utf-8')
        (self.f.root/'script.py').write_text('\n'.join(['# explicit software fixture']*12),encoding='utf-8')
        with (self.f.root/'ranking.csv').open('w',newline='',encoding='utf-8') as file:
            w=csv.DictWriter(file,fieldnames=['module','model','family','target','feature','permutation_mae_increase','permutation_mae_increase_std','rank_permutation','gain','rank_gain','shap_mean_abs','rank_shap'])
            w.writeheader()
            for i in range(7):w.writerow({'module':'day_ahead_generation','model':'fixture_other_model','family':'lightgbm','target':'fixture_target','feature':'solar_actual_mw_clean_lag_'+str(i+1)+'h','permutation_mae_increase':3-i,'permutation_mae_increase_std':0.2,'rank_permutation':i+1,'gain':8-i,'rank_gain':i+1,'shap_mean_abs':8-i,'rank_shap':i+1})
        refs={k:(p,hashlib.sha256((self.f.root/p).read_bytes()).hexdigest()) for k,p in [('summary','summary.json'),('script','script.py'),('ranking','ranking.csv')]}
        return patch.object(factors,'ASSETS',refs)

    def test_current_input_and_same_point_window_without_archive(self):
        r=self.read(index=0)
        self.assertEqual(r['global_analysis']['state'],'unavailable')
        self.assertEqual(r['current_inputs']['features']['total'],2)
        self.assertEqual(r['current_inputs']['features']['items'][0]['value'],15)
        self.assertEqual(r['current_inputs']['window']['sample_count'],1)
        self.assertFalse(r['local_attribution'])
        self.assertEqual(r['current_inputs']['features']['items'][0]['jump']['selected_start'],self.f.times[0])

    def test_original_rank_negative_values_and_independent_pagination(self):
        with self.archive():r=self.read(page=1,input_page=0)
        a=r['global_analysis'];self.assertFalse(a['matches_current_model']);self.assertEqual(a['features']['total'],7)
        self.assertEqual(a['features']['items'][0]['rank'],6);self.assertEqual(a['features']['items'][0]['value'],-2)
        self.assertEqual(r['current_inputs']['features']['total'],2);self.assertEqual(len(a['evidence']),3)
        self.assertTrue(a['reasons'])

    def test_tampered_asset_does_not_invalidate_current_inputs(self):
        with self.archive():
            (self.f.root/'ranking.csv').write_text('changed',encoding='utf-8')
            r=self.read()
        self.assertEqual(r['global_analysis']['state'],'unavailable');self.assertEqual(r['current_inputs']['features']['total'],2)

    def test_strict_withholds_posthoc_rank_and_inputs(self):
        with self.archive():r=self.read(self.body('strict'))
        self.assertEqual(r['global_analysis']['state'],'withheld')
        self.assertEqual(r['current_inputs']['features']['total'],0)

    def test_future_point_cannot_leak_reconstructed_inputs(self):
        r=self.read(self.body(cutoff=self.f.times[0]))
        self.assertEqual(r['current_inputs']['features']['total'],0)

    def test_reject_stale_context_free_path_and_cross_run(self):
        for extra in ({'context_key':'old'},{'path':'/etc/passwd'},{'run_id':'other'},{'verified':True}):
            with self.assertRaises(ValueError):self.read({**self.body(),**extra})

    def test_invalid_controls(self):
        for args in ({'page':-1},{'method':'local_shap'},{'index':999},{'input_query':'x'*121}):
            with self.assertRaises(ValueError):self.read(**args)

    def test_saved_snapshot_values_are_explained_without_changing_them(self):
        self.f.prepare()
        r=self.read(index=0)
        self.assertEqual(r['current_inputs']['features']['items'][0]['value'],15)
        self.assertEqual(r['current_inputs']['features']['items'][0]['transform']['kind'],'direct')

    def test_api_read_only_authenticated_and_no_free_path(self):
        app=FastAPI();calls=[]
        def access(request):calls.append('read');return self.access
        attach(app,self.f.db,access,lambda request:self.fail('must not request write identity'))
        client=TestClient(app)
        with patch('cecep_console.energy_factor_evidence_api.auth.origin'):
            r=client.post('/api/v1/energy/factor-evidence',json={'payload':self.body()})
            self.assertEqual(r.status_code,200);self.assertEqual(calls,['read'])
            r=client.post('/api/v1/energy/factor-evidence',json={'payload':{**self.body(),'path':'x'}})
            self.assertEqual(r.status_code,422)
            self.assertEqual(client.post('/api/v1/energy/factor-evidence',json={'payload':self.body(),'verified':True}).status_code,422)

    def test_read_never_writes_database(self):
        before=hashlib.sha256(self.f.db.read_bytes()).hexdigest()
        with self.archive():self.read(index=0)
        self.assertEqual(before,hashlib.sha256(self.f.db.read_bytes()).hexdigest())
