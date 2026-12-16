import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from cecep_console import energy_period_report as reports
from cecep_console.energy_store import initialize, opened


class ReportUpgrade(unittest.TestCase):
    def test_repeat_gap_mismatch_and_partial_upgrade(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'test.sqlite3'
            initialize(path)
            base = reports.REPORT_SQL/'001_reports.sql'
            original = Path(tmp)/base.name
            original.write_bytes(base.read_bytes())
            with patch.object(reports, 'REPORT_SQL', Path(tmp)):
                reports.initialize(path)
                reports.initialize(path)
                missing = Path(tmp)/'003_gap.sql'
                missing.write_text('CREATE TABLE never_run(n);')
                with self.assertRaises(ValueError):
                    reports.initialize(path)
                missing.rename(Path(tmp)/'002_gap.sql')
                original.write_text('SELECT 1;')
                with self.assertRaises(ValueError):
                    reports.initialize(path)
                with opened(path) as c:
                    self.assertIsNone(c.execute("SELECT name FROM sqlite_master WHERE name='never_run'").fetchone())
                original.write_bytes(base.read_bytes())
                reports.initialize(path)
                reports.initialize(path)
                (Path(tmp)/'002_gap.sql').rename(Path(tmp)/'unused.txt')
                with self.assertRaises(ValueError):
                    reports.initialize(path)
