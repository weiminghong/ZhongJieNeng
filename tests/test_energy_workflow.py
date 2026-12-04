"""Behavioral checks use a tiny explicit fixture, never product measurements."""
import csv
from datetime import datetime,timedelta,timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from cecep_console.energy_imports import import_original
from cecep_console.energy_store import opened,initialize,encoded
from cecep_console.energy_views import catalog,context,raw_detail,inputs
from cecep_console.energy_workflow import create_plan,mutate,plan_detail
from cecep_console.energy_runtime import enqueue,run_one,validate_features


class EnergyFlow(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.db=self.root/'energy.sqlite3'
        headers=['timestamp_utc','solar_actual_mw','dam_lmp','rt_lmp','rt_minus_da_lmp','temperature_2m','node']
        rows=[];pred=[]
        start=datetime(2025,1,1,tzinfo=timezone.utc)
        for i in range(48):
            t=(start+timedelta(hours=i)).isoformat()
            rows.append([t,'' if i==0 else str(20+i),str(10+i),str(12+i),'2',str(15+i/10),'TH_NP15_GEN-APND'])
            pred.append([t,str(18+i),str(18+i),str(0),str(9+i),str(2),str(11+i)])
        self.write_csv('source.csv',headers,rows)
        self.write_csv('pred.csv',['timestamp_utc','pv','pv_update','residual','da','spread','rt'],pred)
        units={'timestamp_utc':'ISO8601','solar_actual_mw':'MW','dam_lmp':'USD/MWh','rt_lmp':'USD/MWh','rt_minus_da_lmp':'USD/MWh','temperature_2m':'°C','node':'标识'}
        fields=[dict(key=k,name=k,unit=units[k],group='power',role='timestamp' if k=='timestamp_utc' else 'actual',product='test_fixture') for k in headers]
        for f in fields:
            if f['key'] in ('dam_lmp','rt_lmp','rt_minus_da_lmp'):
                f.update(provider='CAISO',spatial_scope='TH_NP15_GEN-APND',native_time_semantics='hour_start_utc')
                f['product']={'dam_lmp':'PRC_LMP_DAM','rt_lmp':'PRC_INTVL_LMP_RTM','rt_minus_da_lmp':'original_rt_minus_da'}[f['key']]
                f['aggregation']='mean' if f['key']=='rt_lmp' else 'value'
            if f['key']=='rt_minus_da_lmp':f.update(role='derived_actual',transform='rt_lmp - dam_lmp')
            if f['key']=='node':f['role']='identity'
        models=[]
        for module,column,baseline,correction in [('pv_day','pv',None,None),('pv_update','pv_update','pv','residual'),('price_day','da',None,None),('price_update','rt','da','spread')]:
            models.append(dict(module_id=module,feature_count=2,feature_names=['solar_actual_mw_lag_2h','hour'],model_dependencies=[module.replace('update','day')] if baseline else [],output={'addback_baseline':module.replace('update','day') if baseline else None},reference_predictions=dict(relative_path='pred.csv',sha256=self.sha('pred.csv'),timestamp_column='timestamp_utc',output_column=column,baseline_column=baseline,correction_column=correction,rows=48),preprocessor={'script':'explicit-test-fixture'},strict_pit_supported=False))
        self.handoff={'profile':'caiso_np15','source_name':'显式单元测试夹具，不是业务资料','datasets':[dict(relative_path='source.csv',sha256=self.sha('source.csv'),time_column='timestamp_utc',timezone='UTC',interval_minutes=60,currency='USD',fields=fields)],'models':models,'known_gaps':['测试未提供权重或发布时点']}
        self.hp=self.root/'handoff.json';self.hp.write_text(encoded(self.handoff),encoding='utf-8')
        result=import_original(self.hp,self.db);self.sid=result['source_id'];self.body=self.scope('2025-01-01');self.actor='test:authenticated-user'

    def tearDown(self):self.temp.cleanup()
    def write_csv(self,name,headers,rows):
        with (self.root/name).open('w',newline='',encoding='utf-8') as f:
            w=csv.writer(f);w.writerow(headers);w.writerows(rows)
    def sha(self,name):return hashlib.sha256((self.root/name).read_bytes()).hexdigest()
    def scope(self,day,mode='reconstruction'):
        with opened(self.db) as c:r=context(c,self.sid,day,day+'T23:59:00Z',mode)
        return dict(source_id=self.sid,day=day,cutoff=r['cutoff'],mode=mode,context_key=r['context_key'],purpose='intraday',reason='显式测试业务理由')
    def plan(self,body=None,key='plan-create'):
        return create_plan(self.db,body or self.body,self.actor,key,llm=False)['plan_id']
    def details(self,pid):
        with opened(self.db) as c:return plan_detail(c,pid)

    def test_import_raw_null_zero_and_idempotence(self):
        again=import_original(self.hp,self.db);self.assertEqual(self.sid,again['source_id'])
        with opened(self.db) as c:
            self.assertEqual(c.execute('select count(*) from energy_interval').fetchone()[0],48)
            self.assertEqual(c.execute('select count(*) from energy_run').fetchone()[0],8)
            row=c.execute("select raw_prediction,correction from energy_prediction p join energy_run r on r.id=p.run_id where r.module='pv_update' limit 1").fetchone()
            self.assertEqual(tuple(row),(0,0))
            detail=raw_detail(c,self.sid,'2025-01-01T00:00:00Z');self.assertIsNone(next(f for f in detail['fields'] if f['key']=='solar_actual_mw')['value'])

    def test_strict_blocks_predictions_not_archive_data(self):
        with opened(self.db) as c:
            r=context(c,self.sid,'2025-01-01','2024-12-31T12:00:00Z','strict')
            self.assertTrue(all(x['count']==0 for x in r['coverage']))
            self.assertIsNone(r['points'][3]['values']['dam_lmp'])
            study=context(c,self.sid,'2025-01-01','2025-01-01T12:00:00Z','reconstruction')
            self.assertEqual(sum(p['actual_visible'] for p in study['points']),12)
            self.assertEqual(study['points'][20]['values']['dam_lmp'],30)
            from cecep_console.energy_views import history
            calendar=history(c,self.sid,'price_day','2025-01','2025-01-01T12:00:00Z')
            future=next(d for d in calendar['days'] if d['day']=='2025-01-02')
            self.assertEqual(future['prediction_count'],24);self.assertEqual(future['count'],0);self.assertIsNone(future['mae'])

    def test_new_baseline_does_not_relabel_old_update(self):
        from cecep_console.energy_store import ident,now
        with opened(self.db,write=True) as c:
            row=dict(c.execute("SELECT * FROM energy_run WHERE module='pv_day' LIMIT 1").fetchone())
            row.update(id=ident('run'),created_at=now(),request_key='new-baseline-version')
            c.execute('INSERT INTO energy_run VALUES('+','.join('?' for _ in row)+')',list(row.values()))
            c.execute('INSERT INTO energy_prediction VALUES(?,?,?,?,?,?,?,?,?)',(row['id'],'2025-01-01T00:00:00+00:00','2025-01-01T01:00:00+00:00',200,None,None,200,None,None))
        with opened(self.db) as c:
            view=context(c,self.sid,'2025-01-01','2025-01-01T23:59:00Z','reconstruction')
            self.assertEqual(view['points'][0]['predictions']['pv_day']['value'],200)
            self.assertIsNone(view['points'][0]['predictions']['pv_update'])

    def test_history_uses_the_same_latest_run_and_baseline_pair_as_curves(self):
        from cecep_console.energy_store import ident,now
        from cecep_console.energy_views import history
        with opened(self.db,write=True) as c:
            row=dict(c.execute("SELECT * FROM energy_run WHERE module='pv_day' AND day='2025-01-01' LIMIT 1").fetchone())
            row.update(id=ident('run'),created_at=now(),request_key='history-new-baseline')
            c.execute('INSERT INTO energy_run VALUES('+','.join('?' for _ in row)+')',list(row.values()))
            c.execute('INSERT INTO energy_prediction VALUES(?,?,?,?,?,?,?,?,?)',(row['id'],'2025-01-01T02:00:00+00:00','2025-01-01T03:00:00+00:00',200,None,None,200,None,None))
        with opened(self.db) as c:
            ctx=context(c,self.sid,'2025-01-01','2025-01-02T00:00:00Z','reconstruction')
            day=next(x for x in history(c,self.sid,'pv_day','2025-01')['days'] if x['day']=='2025-01-01')
            self.assertEqual(day,{'day':'2025-01-01','count':1,'prediction_count':1,'mae':178})
            self.assertEqual(len([x for x in history(c,self.sid,'pv_day','2025-01')['days'] if x['day']=='2025-01-01']),1)
            self.assertEqual(ctx['points'][2]['predictions']['pv_day']['value'],200)
            update=next(x for x in history(c,self.sid,'pv_update','2025-01')['days'] if x['day']=='2025-01-01')
            self.assertEqual(update['prediction_count'],0)
            self.assertEqual(next(x['count'] for x in ctx['coverage'] if x['key']=='pv_update'),0)

    def test_complete_version_archive_review_experience(self):
        pid=self.plan();p=self.details(pid);start=p['points'][2]['start']
        b={**self.body,'changes':[{'start':start,'pv':25,'price':21}],'reason':'核对后调整当前参考'}
        new=mutate(self.db,'revise',pid,b,self.actor,'revise-1')['plan_id']
        self.assertEqual(self.details(pid)['points'][2]['pv'],20)
        q=self.details(new);self.assertEqual(q['points'][2]['model_pv'],20);self.assertEqual(q['points'][2]['pv'],25)
        newer=mutate(self.db,'revise',new,{**self.body,'changes':[{'start':start,'pv':26}],'reason':'再次核对修订理由'},self.actor,'revise-2')['plan_id']
        f=[x for x in self.details(newer)['evidence'] if x['kind']=='manual' and x['start']==start]
        self.assertIn(26,[x['value'] for x in f]);self.assertNotIn(25,[x['value'] for x in f])
        mutate(self.db,'archive',newer,{**self.body,'reason':'已核对当前版本归档','confirmed':True},self.actor,'archive-1')
        with self.assertRaises(ValueError):mutate(self.db,'revise',newer,b,self.actor,'bad-edit')
        rv=mutate(self.db,'review',newer,{**self.body,'observed_until':'2025-01-02T00:00:00Z'},self.actor,'review-1')['review_id']
        detail=self.details(newer);self.assertEqual(detail['reviews'][0]['metrics']['pv']['count'],23)
        sample=detail['reviews'][0]['samples'][2];parts=sample['price_error_parts']
        self.assertAlmostEqual(parts['day']+parts['spread'],sample['model_price']-sample['price_actual'])
        self.assertAlmostEqual(parts['day']+parts['spread']+parts['manual'],sample['price']-sample['price_actual'])
        mutate(self.db,'confirm_review',rv,{**self.body,'reason':'核对共同样本后确认','text':'事后研究中当前小时参考需继续观察','kind':'uncertain','confirmed':True},self.actor,'exp-1')
        nextid=self.plan(self.scope('2025-01-02'),'next-plan')
        self.assertEqual(self.details(nextid)['experience_uses'][0]['decision'],'used')
        self.assertIn('事后',self.details(nextid)['experience_uses'][0]['reason'])
        from cecep_console.energy_graph import adjacency
        with opened(self.db) as c:g=adjacency(c,newer)
        ids={n['id'] for n in g['nodes']}
        self.assertTrue(all(e['source'] in ids and e['target'] in ids for e in g['edges']))
        self.assertTrue(any(e['target']==nextid and e['relation']=='案例参考' and not e['automatic_adoption'] for e in g['edges']))

    def test_no_empty_or_same_value_versions(self):
        pid=self.plan();p=self.details(pid);point=p['points'][2]
        for changes in ([{'start':point['start']}],[{'start':point['start'],'pv':point['pv']}]):
            with self.assertRaisesRegex(ValueError,'没有有效'):mutate(self.db,'revise',pid,{**self.body,'reason':'空变更不应保存','changes':changes},self.actor,'empty'+str(changes))

    def test_cross_context_and_identity_rejected(self):
        with self.assertRaises(ValueError):create_plan(self.db,self.body,'','empty-user',llm=False)
        with self.assertRaisesRegex(ValueError,'变化'):create_plan(self.db,{**self.body,'day':'2025-01-02'},self.actor,'stale-plan',llm=False)
        pid=self.plan()
        with self.assertRaisesRegex(ValueError,'快照不同'):mutate(self.db,'archive',pid,{**self.body,'day':'2025-01-02','confirmed':True},self.actor,'bad-ctx')

    def test_review_without_actuals_cannot_succeed(self):
        pid=self.plan();mutate(self.db,'archive',pid,{**self.body,'reason':'先归档当前研究版本','confirmed':True},self.actor,'archive')
        with self.assertRaisesRegex(ValueError,'没有同点'):mutate(self.db,'review',pid,{**self.body,'observed_until':'2024-12-31T00:00:00Z'},self.actor,'premature')

    def test_append_only_and_checksum(self):
        initialize(self.db)
        with opened(self.db,write=True) as c:
            with self.assertRaises(sqlite3.IntegrityError):c.execute('update energy_interval set source_row=999')

    def test_missing_weights_queue_fails_honestly(self):
        b={**self.body,'module':'pv_day'};job=enqueue(self.db,b,self.actor,'inference-key')
        self.assertEqual(enqueue(self.db,b,self.actor,'inference-key')['job_id'],job['job_id'])
        self.assertTrue(run_one(self.db));self.assertFalse(run_one(self.db))
        with opened(self.db) as c:
            r=c.execute('select * from energy_job').fetchone();self.assertEqual(r['state'],'failed');self.assertIn('未保存可加载权重',r['error']);self.assertEqual(c.execute("select count(*) from energy_run where origin='inference'").fetchone()[0],0)

    def test_missing_predictions_do_not_generate_fictitious_guidance(self):
        from cecep_console.energy_guidance import analyze
        with patch('cecep_console.energy_guidance.load_settings',side_effect=AssertionError('must not call external model')):
            result=analyze([{'id':'money','kind':'gap','text':'缺结算依据'}],{'mode':'strict'})
        self.assertEqual(result['status'],'missing_prediction');self.assertIn('不作为',result['summary'])

    def test_singleton_provider_sections_preserve_real_content(self):
        from cecep_console.energy_guidance import validate_report
        item={'title':'核对当前关系','text':'先核对当前量价关系，再由人工判断。','evidence':['fact']}
        report={'summary':'当前关系值得核对。','recommendations':[item],'risks':dict(item),'counterview':dict(item)}
        r=validate_report(report,{'fact'});self.assertEqual(r['risks'],[item]);self.assertEqual(r['counterview'],[item])
        with self.assertRaises(ValueError):validate_report({**report,'risks':{}},{'fact'})

    def test_lag_missing_is_not_neighbor_substitution(self):
        import numpy as np
        d=self.root/'derived';d.mkdir();file=d/'pv_day_retrospective_features.npz'
        np.savez(file,values=np.asarray([[np.nan,2]],dtype=np.float32),timestamp_utc=np.asarray(['2025-01-01T02:00:00+00:00']),feature_names=np.asarray(['solar_actual_mw_lag_2h','hour']))
        self.handoff['models'][0]['feature_reconstruction']={'features_path':str(file.relative_to(self.root)),'features_sha256':hashlib.sha256(file.read_bytes()).hexdigest(),'native_missing_allowed':True}
        self.hp.write_text(encoded(self.handoff),encoding='utf-8');import_original(self.hp,self.db)
        with opened(self.db) as c:
            r=inputs(c,self.sid,'pv_day','2025-01-01T02:00:00Z',0)
            self.assertEqual(len(r['window']['points']),1);self.assertIsNone(r['window']['points'][0]['value']);self.assertIsNone(r['items'][0]['value'])


if __name__=='__main__':unittest.main()
