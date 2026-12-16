"""Offline gates. Do not construct a web application or start workers."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from cecep_console import energy_feedback_trial as trial
from cecep_console.energy_agent_tools import Tools
from cecep_console.energy_api import prepare_databases
from cecep_console.energy_store import action, digest, initialize, opened
from cecep_console.energy_trade_pricing import invoice_total, terms_at, validate, micros


class RemainingCases(unittest.TestCase):
    def test_period_change(self):
        start,cut,end=('2025-12-31T00:00:00Z','2026-01-01T00:00:00Z','2026-02-01T00:00:00Z')
        a=dict(start=start,end=cut,price='-1.50')
        b=dict(start=cut,end=end,price='0')
        terms=dict(type='fixed',currency='USD',rounding='month_half_up',periods=[a,b])
        doc=dict(resource='physical',start=start,end=end,terms=terms)
        i,j,k=map(micros,(start,cut,end))
        self.assertEqual(terms_at(doc,i,j)['price'],'-1.50')
        self.assertEqual(terms_at(doc,j,k)['price'],'0')
        for x,y in ((i,k),(k,k+1),(i-1,j),(j,j)):
            with self.assertRaises(ValueError):
                terms_at(doc,x,y)
        for invalid in (dict(b,price=None),dict(b,start=start),dict(b,start='2026-01-02T00:00:00Z')):
            with self.assertRaises(ValueError):
                validate(dict(doc,terms=dict(terms,periods=[a,invalid])))

    def test_month(self):
        for sign in (1,-1):
            for rule,expected in [('line_half_up',2),('month_half_up',1)]:
                first=dict(raw_amount=sign*5_000_000_000,document='A',effect='a',currency='USD',month='2025-12',rounding=rule)
                second=dict(first,effect='b')
                self.assertEqual(invoice_total([first,second],rule),sign*expected)
                for bad in [first,dict(second,currency='EUR'),dict(second,month='2026-01'),dict(second,document='B')]:
                    with self.assertRaises(ValueError):
                        invoice_total([first,bad],rule)

    def test_start_gate(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'db.sqlite3'
            initialize(path)
            with patch('cecep_console.energy_period_report.initialize',return_value=None):
                with self.assertRaises(ValueError):
                    prepare_databases(path)
            prepare_databases(path)
            prepare_databases(path)

    def test_expiry(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'db.sqlite3'
            initialize(path)
            s=dict(source_id='s',source_hash='h',model_ids={},joint_protocol=trial.PROTOCOL)
            item=dict(active=True,expires_at=trial.instant('2025-02-01T00:00:00Z'),
                      evidence=dict(source_hash='h',model_ids={},until='2025-01-01T00:00:00Z',version=trial.VERSION))
            item['hash']=digest(item)
            with opened(path,write=True) as c:
                action(c,'exercise',trial.TRIAL,'s',item)
                self.assertEqual(trial.active(c,s,'2025-01-31T23:59:59Z'),item)
                self.assertIsNone(trial.active(c,s,'2025-02-01T00:00:00Z'))
                self.assertEqual(trial.recent(c,trial.TRIAL,'s'),item)

    def test_no_agent_signature(self):
        for name in ('review','adopt','payment','submit','allocate','transfer','close'):
            with self.assertRaises(PermissionError):
                Tools.execute(None,name,{},SimpleNamespace(tools=[name]))
