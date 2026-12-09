"""Small explicit software fixtures for pilot ownership, not plant performance."""
from copy import deepcopy
import json
import sqlite3
import unittest
from unittest.mock import patch

from fastapi import FastAPI,HTTPException
from fastapi.testclient import TestClient
from tests.test_energy_workflow import EnergyFlow
from cecep_console import energy_site_bindings as sites,energy_simulation as sim
from cecep_console.energy_store import opened,encoded,ident,now,action
from cecep_console.energy_ingest_api import attach
from cecep_console.knowledge_core import Access

AT='2026-12-09T02:30:00+00:00'


class PilotBindingsTests(unittest.TestCase):
    def setUp(self):
        self.f=EnergyFlow(methodName='runTest');self.f.setUp()
        self.clocks=[patch('cecep_console.energy_site_bindings.now',return_value=AT),patch('cecep_console.energy_simulation.now',return_value=AT),patch('cecep_console.energy_day_ahead_view.now',return_value=AT)]
        for p in self.clocks:p.start()
        self.fixed={}
        with opened(self.f.db,write=True) as c:
            for row in c.execute("SELECT * FROM energy_run WHERE source_id=? AND day='2025-01-02' AND module IN ('pv_day','price_day')",(self.f.sid,)).fetchall():
                baseline=dict(row);old=baseline['id'];baseline.update(id=ident('run'),cutoff_at='2025-01-01T12:00:00+00:00',request_key=ident('test-baseline'))
                c.execute('INSERT INTO energy_run VALUES('+','.join('?' for _ in baseline)+')',tuple(baseline.values()))
                c.execute('INSERT INTO energy_prediction SELECT ?,start_at,end_at,raw_prediction,baseline_value,correction,predicted,lower_value,upper_value FROM energy_prediction WHERE run_id=?',(baseline['id'],old))
                self.fixed[baseline['module']]=baseline['id']
    def tearDown(self):
        for p in reversed(self.clocks):p.stop()
        self.f.tearDown()
    def start(self,key='pilot-start',restart=False):
        with patch('cecep_console.energy_intraday_forecaster.session_references',return_value=self.fixed):return sim.start(self.f.db,{'source_id':self.f.sid,**({'restart':True} if restart else {})},self.f.actor,key)['session_id']
    def register(self):return sites.register(self.f.db,self.f.sid,self.f.actor,AT)
    def context(self,view='current'):
        with opened(self.f.db) as c:c.execute('BEGIN');return sites.context(c,sites.PILOT,view)
    def counts(self):
        with opened(self.f.db) as c:return {t:c.execute('SELECT count(*) FROM '+t).fetchone()[0] for t in ('energy_site_archive','energy_site_source_binding','energy_site_cycle','energy_site_cycle_state')}
    def new_run(self,c,session,module,*,source_id=None,baseline=None,at='2025-01-02T08:00:00+00:00',input_session=None):
        template=dict(c.execute('SELECT * FROM energy_run WHERE source_id=? AND module=? AND day=?',(self.f.sid,module,session['day'])).fetchone())
        template.update(id=ident('run'),source_id=source_id or self.f.sid,origin='inference',cutoff_at=at,baseline_id=baseline,input_json=encoded({'session_id':input_session or session['id']}),request_key=ident('request'))
        c.execute('INSERT INTO energy_run VALUES('+','.join('?' for _ in template)+')',tuple(template.values()));return template['id']

    def test_backfill_idempotence_foreign_keys_and_read_only_shared_context(self):
        sid=self.start();before=self.facts();self.register();first=self.counts();self.register();self.assertEqual(self.counts(),first);self.assertEqual(before,self.facts())
        current=self.context();day=self.context('day_ahead');self.assertEqual(current['site_binding'],day['site_binding']);self.assertEqual(current['cutoff'],day['cutoff']);self.assertEqual(current['site_binding']['session_id'],sid)
        self.assertEqual(current['site_binding']['run_ids']['pv_day'],self.fixed['pv_day']);self.assertEqual(day['coverage'][0]['run_id'],self.fixed['pv_day'])
        self.assertEqual([p['predictions'] for p in current['points']],[p['predictions'] for p in day['points']])
        self.assertEqual(current['simulation']['successful_model_calls'],0)
        before_counts=self.counts();self.context();sites.directory(self.f.db);self.assertEqual(before_counts,self.counts())
        with opened(self.f.db) as c:self.assertEqual(c.execute('pragma foreign_key_check').fetchall(),[])
    def facts(self):
        with opened(self.f.db) as c:return {table:[tuple(r) for r in c.execute('SELECT * FROM '+table+' ORDER BY rowid')] for table in ('energy_source','energy_interval','energy_model','energy_run','energy_prediction','energy_bundle','energy_plan')}

    def test_new_daily_cycle_and_state_are_captured_without_copying_predictions(self):
        self.register();first=self.start();before=self.facts()
        with patch('cecep_console.energy_simulation.now',return_value='2026-12-10T02:30:00+00:00'):
            second=self.start('next-day')
        with patch('cecep_console.energy_site_bindings.now',return_value='2026-12-10T02:30:00+00:00'),patch('cecep_console.energy_simulation.now',return_value='2026-12-10T02:30:00+00:00'):
            self.assertEqual(self.context()['site_binding']['session_id'],second)
        self.assertNotEqual(first,second);self.assertEqual(before,self.facts());self.assertEqual(self.counts()['energy_site_cycle'],2)

    def test_intraday_run_is_bound_to_this_cycle_and_its_fixed_baseline(self):
        self.register();sid=self.start()
        with opened(self.f.db,write=True) as c:
            session=sim.get_session(c,sid);state=sim.get_state(c,sid);rid=self.new_run(c,session,'pv_update',baseline=self.fixed['pv_day']);state.update(business_time='2025-01-02T08:00:00+00:00',runs={'pv_update':rid})
            sim._save_state(c,session,state)
        self.assertEqual(self.context()['site_binding']['run_ids']['pv_update'],rid)

    def test_wrong_cycle_baseline_and_future_cutoff_are_rejected_atomically(self):
        self.register();sid=self.start()
        for changes in [{'input_session':'foreign-cycle'},{'baseline':self.fixed['price_day']},{'at':'2025-01-02T09:00:00+00:00'}]:
            before=self.counts()
            with self.assertRaises(sqlite3.IntegrityError):
                with opened(self.f.db,write=True) as c:
                    session=sim.get_session(c,sid);state=sim.get_state(c,sid);rid=self.new_run(c,session,'pv_update',**{'baseline':self.fixed['pv_day'],**changes});state.update(business_time='2025-01-02T08:00:00+00:00',runs={'pv_update':rid});sim._save_state(c,session,state)
            self.assertEqual(self.counts(),before)

    def test_cross_source_run_and_display_site_source_binding_are_rejected(self):
        self.register();sid=self.start()
        with self.assertRaises(sqlite3.IntegrityError):
            with opened(self.f.db,write=True) as c:
                original=dict(c.execute('SELECT * FROM energy_source WHERE id=?',(self.f.sid,)).fetchone());original.update(id='foreign-source',content_hash='f'*64,meta_hash='e'*64);c.execute('INSERT INTO energy_source VALUES(?,?,?,?,?)',tuple(original.values()))
                session=sim.get_session(c,sid);state=sim.get_state(c,sid);rid=self.new_run(c,session,'pv_update',source_id='foreign-source',baseline=self.fixed['pv_day']);state.update(business_time='2025-01-02T08:00:00+00:00',runs={'pv_update':rid});sim._save_state(c,session,state)
        with self.assertRaises(sqlite3.IntegrityError):
            with opened(self.f.db,write=True) as c:
                sha=c.execute('SELECT content_hash FROM energy_source WHERE id=?',(self.f.sid,)).fetchone()[0]
                c.execute("INSERT INTO energy_site_source_binding(site_id,archive_version,source_id,source_hash,purpose,created_at,actor) VALUES('hypothetical-xihu',1,?,?,'prototype_reference',?,?)",(self.f.sid,sha,AT,self.f.actor))

    def test_archives_are_versioned_and_all_binding_records_are_append_only(self):
        self.register();self.start()
        with patch.object(sites,'configured_directory',return_value=deepcopy(__import__('cecep_console.energy_sites',fromlist=['directory']).directory())) as config:
            changed=config.return_value;changed['sites'][0]['company']='显式测试的新档案单位';self.register()
        self.assertEqual(self.counts()['energy_site_archive'],5)
        # The active cycle keeps its original archive; later cycles can use v2.
        self.assertEqual(self.context()['site_archive']['archive_version'],1)
        self.assertEqual(sites.directory(self.f.db)['sites'][0]['archive_version'],1)
        for table in self.counts():
            with self.assertRaises(sqlite3.IntegrityError):
                with opened(self.f.db,write=True) as c:c.execute('DELETE FROM '+table)

    def test_day_rollover_never_returns_yesterdays_context_and_unlinked_state_blocks(self):
        self.register();sid=self.start()
        with patch('cecep_console.energy_site_bindings.now',return_value='2026-12-10T00:00:00+00:00'):
            with self.assertRaises(ValueError):self.context()
        with opened(self.f.db,write=True) as c:
            state=sim.get_state(c,sid);state['revision']+=1;action(c,self.f.actor,sim.STATE,sid,state)
        with self.assertRaises(ValueError):self.context()

    def test_display_values_have_no_prediction_cycle_and_requests_cannot_rebind_source(self):
        self.register();self.start()
        with opened(self.f.db) as c:
            demo=sites.display(c,'hypothetical-xihu');self.assertTrue(demo['display_only']);self.assertEqual(demo['values']['power'],20)
            with self.assertRaises(ValueError):sites.context(c,'hypothetical-xihu')
            with self.assertRaises(ValueError):sites.context(c,sites.PILOT,expected_source='wrong-source')
            with self.assertRaises(ValueError):sites.context(c,sites.PILOT,expected_day='2020-01-01')
            self.assertEqual(c.execute('SELECT count(*) FROM energy_site_cycle c JOIN energy_site_source_binding b ON b.id=c.source_binding_id WHERE b.site_id<>?',(sites.PILOT,)).fetchone()[0],0)

    def test_one_read_uses_one_wall_clock_snapshot(self):
        self.register();self.start();expected=self.context()
        with patch('cecep_console.energy_simulation.now',return_value='2026-12-10T02:30:00+00:00'),patch('cecep_console.energy_day_ahead_view.now',return_value='2026-12-10T02:30:00+00:00'):
            actual=self.context();fixed=self.context('day_ahead')
        self.assertEqual(actual['cutoff'],expected['cutoff']);self.assertTrue(actual['simulation']['wall_clock']['is_current_cycle']);self.assertEqual(actual['cutoff'],fixed['cutoff']);self.assertEqual(actual['site_binding'],fixed['site_binding'])

    def test_api_auth_scope_and_same_binding_for_both_views(self):
        self.register();self.start();access=Access(principal=self.f.actor,roles=('reader',),visibilities=('internal',),environments=('research',),scopes=('energy_project',))
        app=FastAPI();attach(app,self.f.db,lambda request:access,lambda request:self.f.actor)
        client=TestClient(app);a=client.get('/api/v1/energy/sites/'+sites.PILOT+'/context').json();b=client.get('/api/v1/energy/sites/'+sites.PILOT+'/context?view=day_ahead').json();self.assertEqual(a['site_binding'],b['site_binding'])
        self.assertFalse(a['simulation']['can_control'])
        self.assertEqual(client.get('/api/v1/energy/sites/hypothetical-xihu/context').status_code,422)
        denied=FastAPI()
        def no_access(request):raise HTTPException(403,'需要业务身份')
        attach(denied,self.f.db,no_access,lambda request:self.f.actor)
        self.assertEqual(TestClient(denied).get('/api/v1/energy/sites/pilot').status_code,403)
