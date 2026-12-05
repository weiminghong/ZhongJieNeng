"""Saved history remains viewable independently of a blocked current model."""
import json
import unittest
from unittest.mock import patch

from tests.test_energy_workflow import EnergyFlow
from cecep_console.energy_history_view import read
from cecep_console.energy_store import opened,ident,now


class HistoryViewTests(unittest.TestCase):
    def setUp(self):
        class Boundaries(EnergyFlow):
            def write_csv(self,name,headers,rows):
                if name=='source.csv':
                    rows[1][1]='0';rows[2][2:5]=['-3','-1','2']
                if name=='pred.csv':
                    rows[2][4],rows[2][6]='-2','0'
                return super().write_csv(name,headers,rows)
        self.f=Boundaries(methodName='runTest');self.f.setUp()
    def tearDown(self):self.f.tearDown()
    def view(self,cutoff='2025-01-02T00:00:00Z',day='2025-01-01'):
        with opened(self.f.db) as c:return read(c,self.f.sid,day,cutoff)
    def test_all_four_original_results_without_jobs_or_plans(self):
        with opened(self.f.db) as c:before={t:c.execute('SELECT count(*) FROM '+t).fetchone()[0] for t in ('energy_job','energy_plan','energy_run','energy_action')}
        with patch('cecep_console.energy_runtime.native_predict',side_effect=AssertionError('Historical playback must never run a model')):
            result=self.view()
        self.assertTrue(result['history_view']['full_day_observation'])
        self.assertFalse(result['history_view']['new_inference_performed'])
        self.assertNotIn('simulation',result)
        self.assertTrue(all(item['count']==24 and not item['callable'] for item in result['coverage']))
        with opened(self.f.db) as c:self.assertEqual(before,{t:c.execute('SELECT count(*) FROM '+t).fetchone()[0] for t in before})
    def test_last_source_day_is_available_without_starting_simulation(self):
        result=self.view('2025-01-03T00:00:00Z','2025-01-02')
        self.assertTrue(all(item['count']==24 for item in result['coverage']))
        self.assertTrue(all(p['actual_visible'] for p in result['points']))
    def test_original_null_zero_and_negative_price_are_not_replaced(self):
        rows=self.view()['points']
        self.assertIsNone(rows[0]['pv_comparison']);self.assertEqual(rows[1]['pv_comparison'],0)
        self.assertEqual(rows[2]['predictions']['price_day']['value'],-2)
        self.assertEqual(rows[2]['predictions']['price_update']['value'],0)
        self.assertEqual(rows[2]['observation_values']['dam_lmp'],-3)
        self.assertEqual(rows[2]['observation_values']['rt_lmp'],-1)
    def test_partial_observation_keeps_day_clearing_but_hides_future_realtime(self):
        rows=self.view('2025-01-01T10:00:00Z')['points']
        self.assertIsNotNone(rows[9]['observation_values']['rt_lmp'])
        self.assertIsNone(rows[10]['observation_values']['rt_lmp'])
        self.assertIsNone(rows[10]['pv_comparison'])
        self.assertIsNotNone(rows[10]['observation_values']['dam_lmp'])
        self.assertEqual(sum(p['observation_values']['rt_lmp'] is not None for p in rows),10)
    def test_new_inference_does_not_replace_selected_recorded_version(self):
        first=self.view()
        with opened(self.f.db,write=True) as c:
            old=dict(c.execute("SELECT * FROM energy_run WHERE module='pv_day' AND day='2025-01-01' ORDER BY rowid LIMIT 1").fetchone())
            old.update(id=ident('run'),origin='inference',created_at=now(),input_json=json.dumps({'session_id':'explicit-other-round'}),request_key='history-view-new-model')
            c.execute('INSERT INTO energy_run VALUES('+','.join('?' for _ in old)+')',list(old.values()))
            c.execute('INSERT INTO energy_prediction VALUES(?,?,?,?,?,?,?,?,?)',(old['id'],first['points'][0]['start'],first['points'][0]['end'],999,None,None,999,None,None))
        again=self.view()
        self.assertEqual(again['history_view']['run_ids'],first['history_view']['run_ids'])
        self.assertEqual(again['points'][0]['predictions']['pv_day']['value'],18)
    def test_mismatched_update_is_excluded_without_filling_from_day_ahead(self):
        from unittest.mock import Mock
        with opened(self.f.db) as c:
            proxy=Mock(wraps=c)
            def execute(sql,args=()):
                cursor=c.execute(sql,args)
                if sql.startswith('SELECT * FROM energy_run WHERE source_id=') and 'pv_update' in args:
                    return [{**dict(r),'baseline_id':'explicit-unrelated-baseline'} for r in cursor]
                return cursor
            proxy.execute.side_effect=execute
            result=read(proxy,self.f.sid,'2025-01-01','2025-01-02T00:00:00Z')
        self.assertTrue(all(p['predictions']['pv_update'] is None for p in result['points']))
        self.assertTrue(all(p['predictions']['pv_day'] is not None for p in result['points']))


if __name__=='__main__':unittest.main()
