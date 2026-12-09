import json
import os
from pathlib import Path
import tempfile
from unittest import TestCase
from unittest.mock import patch

from cecep_console.energy_sites import directory,DEFAULT_SITES


class SiteDirectoryTests(TestCase):
    def test_first_plant_is_independent_of_research_source(self):
        with patch.dict(os.environ,{'CECEP_SITES_PATH':''}):result=directory()
        self.assertEqual(result['count'],4)
        self.assertEqual(result['sites'][0]['name'],'镇海岚能光伏电厂')
        self.assertEqual(result['sites'][0]['location']['precision'],'area_reference')
        self.assertNotIn('source_id',result['sites'][0])
        result['sites'][0]['name']='changed'
        self.assertEqual(DEFAULT_SITES[0]['name'],'镇海岚能光伏电厂')
        self.assertEqual([s['capacity_mw'] for s in result['sites'][1:]],[50,80,60])
        for site in result['sites'][1:]:
            self.assertEqual(site['source_mode'],'synthetic')
            self.assertIn('假设',site['name']);self.assertNotIn('source_id',site)

    def test_multi_plant_registry_and_invalid_location(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'plants.json';sites=json.loads(json.dumps(DEFAULT_SITES));other=json.loads(json.dumps(sites[0]));other.update(id='explicit-test-second-site',name='多站扩展软件夹具');sites.append(other)
            p.write_text(json.dumps(sites),encoding='utf-8')
            with patch.dict(os.environ,{'CECEP_SITES_PATH':str(p)}):
                self.assertEqual(directory()['count'],len(sites))
                sites[1]['location']['latitude']=91;p.write_text(json.dumps(sites),encoding='utf-8')
                with self.assertRaises(ValueError):directory()
                sites[1]['location']['latitude']=True;p.write_text(json.dumps(sites),encoding='utf-8')
                with self.assertRaises(ValueError):directory()

    def test_hypothetical_site_must_keep_explicit_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'sites.json';sites=json.loads(json.dumps(DEFAULT_SITES));sites[1]['name']='未标识的电厂'
            path.write_text(json.dumps(sites),encoding='utf-8')
            with patch.dict(os.environ,{'CECEP_SITES_PATH':str(path)}):
                with self.assertRaises(ValueError):directory()

    def test_corrupt_registry_is_not_silently_replaced(self):
        with patch.dict(os.environ,{'CECEP_SITES_PATH':'/nonexistent/explicit-test.json'}):
            with self.assertRaises(ValueError):directory()
