"""Regression cases for the December scope and money audit."""
import json
import sqlite3
import unittest
from cecep_console import energy_feedback_trial as trials, energy_execution_lines as lines
from cecep_console.energy_input_contracts import inspect
from cecep_console.energy_delivery_contract import validate_offers
from cecep_console.energy_dispatch_search import filled
from cecep_console.energy_simulation import prediction_coverage,ORDER
from cecep_console.energy_contract_ledger import net_replacements
from cecep_console.energy_business_terms import separate_attribute
from cecep_console.energy_period_forecasts import period_sessions


class RepairedFlow(unittest.TestCase):
    def test_incompatible_versions_and_rejections(self):
        ref=dict(institution='隔离单位',document_number='001',line_number='A',revision='1')
        a=dict(kind='submission',values=dict(status='accepted',quantity=5),external=ref)
        b=dict(kind='submission',values=dict(status='rejected',quantity=4),external=dict(ref,line_number='B'))
        self.assertFalse(lines.unambiguous([a,b],'submission'))
        self.assertIsNone(lines.aggregate([a,b],'submission','quantity'))
        self.assertEqual(lines.aggregate([a,b],'submission','quantity',legacy=True),9)
        self.assertEqual(lines.submission_totals([a,b]),dict(accepted=5,rejected=4))
        second=dict(a,external=dict(ref,revision='2'))
        self.assertIsNone(lines.aggregate([a,second],'submission','quantity'))
        self.assertEqual(lines.aggregate([a,dict(a,external=b['external'])],'submission','quantity'),10)

    def test_ordinary_quote_limits_without_contract(self):
        pt=dict(start='2025-12-31T11:00:00+00:00',end='2025-12-31T12:00:00+00:00')
        row=dict(start=pt['start'],entitled_quantity=11,quantity=11,price=-7)
        d={'body':dict(rows=[row],components={'quotation':{'values':{'quote_floor':-7,'quote_cap':50}}})}
        validate_offers(dict(points=[pt]),d,adopting=True)
        for q,price in [(11.1,10),(1,-8),(10,55)]:
            row.update(quantity=q,price=price)
            for adopting in (False,True):
                with self.assertRaises(ValueError):validate_offers(dict(points=[pt]),d,adopting=adopting)

    def test_center_acceptance_negative_zero_and_partial(self):
        curve=[dict(quantity=1,price=-2),dict(quantity=2,price=0),dict(quantity=4,price=21)]
        self.assertEqual([filled(curve,x,'price_taker') for x in (-3,-2,0,20,21)],[0,1,3,3,7])
        self.assertEqual(filled(curve,-10,'all_accepted'),7)
        with self.assertRaises(ValueError):filled(curve,0,'undocumented')

    def test_local_loss_blocks_trial_and_groups_never_pool(self):
        def arm(index,values):
            return dict(index=index,mode=index,scale=1,name=str(index),net=sum(values),
                        rows=[dict(start=str(i),net=v) for i,v in enumerate(values)])
        entry=dict(identity='same',params='fixed',object_name='隔离对象',
                   replay=dict(count=4,hash='h',applied_index=0,values=[arm(0,[0]*4),arm(1,[-1000,1001,0,0])]))
        s=trials.ranked([entry],4)
        self.assertEqual((s['change'],s['worst_change'],s['regressed_hours']),(1,-1000,1))
        self.assertFalse(s['eligible'])
        self.assertFalse(trials.safe_strategy(dict(eligible=True)))
        entry['replay']['values'][1]=arm(1,[1,2,0,0])
        self.assertTrue(trials.safe_strategy(trials.ranked([entry],4)))
        self.assertFalse(trials.ranked([entry,dict(entry,identity='other')],4)['eligible'])

    def test_native_coverage_checks_exact_points(self):
        with sqlite3.connect(':memory:') as c:
            c.execute('create table energy_prediction(run_id,start_at,predicted)')
            c.execute('create table energy_run(id,module,input_json)')
            targets=[dict(start_at=f'{i:02d}') for i in range(24)]
            for name in ORDER:
                c.execute('insert into energy_run values(?,?,?)',(name,name,'{}'))
                for x in targets[int(name.endswith('update')):]:
                    c.execute('insert into energy_prediction values(?,?,1)',(name,x['start_at']))
            check=lambda:prediction_coverage(c,targets,{m:m for m in ORDER},{'price_update','pv_update'})
            self.assertTrue(all(not x['missing'] for x in check().values()))
            self.assertEqual(check()['pv_update']['excluded'],['00'])
            c.execute("update energy_prediction set start_at='00' where start_at='02' and run_id='pv_update'")
            self.assertEqual(check()['pv_update']['missing'],['02'])
            c.execute('update energy_run set input_json=? where id=?',(json.dumps(dict(stage='pre_declaration')),'price_update'))
            self.assertEqual(check()['price_update']['covered'],0)

    def test_incremental_reservations(self):
        with sqlite3.connect(':memory:') as c:
            c.execute('create table energy_plan(id,family_id)')
            c.execute('create table energy_action(id,kind,object_id,detail)')
            c.execute("insert into energy_plan values('new','fork')")
            c.execute("insert into energy_action values(1,'simulation_plan_forked_from_archive','new',?)",
                      (json.dumps(dict(archived_plan_id='base')),))
            original=dict(plan_id='base',root_id='a',state='adopted',quantity=4,start='a',end='b')
            for n,expect in [(3,4),(4,4),(5,5)]:
                new=dict(original,plan_id='new',family_id='fork',state='reserved',quantity=n)
                self.assertEqual(sum(x['quantity'] for x in net_replacements(c,[original,new])),expect)

    def test_attribute_price_exclusive(self):
        def mode(*args):return separate_attribute(dict(body=dict(contracts=[
            {'record':{'contract_details':dict(attribute_pricing=key)}} for key in args])))
        from cecep_console.energy_business_terms import attribute_volume
        def volume(key):return attribute_volume({'body':{'contracts':[{'record':{'contract_details':{'attribute_pricing':key}}}]}},4,6,0)
        self.assertEqual(volume('bundled'),0)
        self.assertEqual(volume('separate'),4)
        self.assertFalse(mode('included'))
        self.assertTrue(mode('separate'))
        with self.assertRaises(ValueError):mode('separate','included')

    def test_recover_only_verified_generation_batches(self):
        from cecep_console import energy_report_generation as gr
        from unittest.mock import patch
        from types import SimpleNamespace
        settings=SimpleNamespace(ready=True,max_output_tokens=810,model='test',base_url='offline')
        saved={};calls=[]
        def checkpoint(key,value):
            if value:saved[key]=value
            return saved.get(key)
        def generate(facts,context,settings):
            calls.append(context['instances'][0]['id'])
            if len(calls)==2:return {'status':'provider_failed'}
            return dict(instances=context['instances'],status='succeeded',summary='隔离测试')
        ctx=dict(scope={'source_id':'synthetic'},instances=[dict(id=k,evidence=[]) for k in ('a','b','c')],_checkpoint=checkpoint)
        with patch.object(gr,'load_settings',return_value=settings),patch.object(gr,'_batch',side_effect=generate):
            self.assertEqual(gr.analyze([],ctx)['status'],'provider_failed')
            self.assertEqual(gr.analyze([],ctx)['status'],'succeeded')
            self.assertEqual(calls,['a','b','b','c'])
            self.assertEqual(gr.analyze([],dict(ctx,scope={'source_id':'new'}))['status'],'succeeded')
            self.assertEqual(calls[-3:],['a','b','c'])

    def test_monitor_assignment_requires_owner_for_release(self):
        from cecep_console.energy_monitor_policy import disposition
        def act(state,old=None,actor='qa:handler'):
            return disposition(None,{'peak':{'start':'a'}},{'handling':old},dict(result='confirmed',handling=state),actor)
        with self.assertRaises(ValueError):act('resolved')
        assigned=act('claimed')
        with self.assertRaises(ValueError):act('resolved',assigned,'qa:other')
        escalated=act('escalated',assigned)
        reassigned=act('claimed',escalated,'qa:other')
        self.assertEqual(act('resolved',reassigned,'qa:other')['state'],'resolved')

    def test_sample_validation(self):
        r=dict(object='隔离场站',field='温度',unit='km',value=4,role='forecast',quality='不合格',
               start='2025-12-31T11:00:00Z',end='2025-12-31T12:00:00Z',
               issued_at='2025-12-31T08:00:00Z',available_at='2025-12-31T09:00:00Z')
        self.assertEqual(len(inspect('nwp',[r])[1]),2)
        self.assertFalse(inspect('nwp',[dict(r,unit='℃',quality='原值')])[1])

    def test_period_pins_anchor_and_rejects_other_model(self):
        from cecep_console.energy_simulation import SESSION,STATE
        with sqlite3.connect(':memory:') as c:
            c.row_factory=sqlite3.Row
            c.execute('create table energy_action(id integer primary key,kind,object_id,at,detail)')
            anchor=dict(id='anchor',source_id='same',model_ids={'pv_day':'m'},day='2025-12-31')
            for day,model in [('29','old'),('30','m'),('31','m')]:
                session=dict(anchor,id=day,day='2025-12-'+day,model_ids={'pv_day':model})
                for key,obj in [(SESSION,session),(STATE,dict(state='ended'))]:
                    c.execute('insert into energy_action(kind,object_id,at,detail)values(?,?,?,?)',(key,day,'1',json.dumps(obj)))
            data=period_sessions(c,anchor,['2025-12-29','2025-12-30','2025-12-31'],'2')
            self.assertEqual({k:v['id'] for k,v in data.items()},{'2025-12-31':'anchor','2025-12-30':'30'})
