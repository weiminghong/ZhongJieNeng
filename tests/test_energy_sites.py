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
        self.assertEqual(result['count'],1)
        self.assertEqual(result['sites'][0]['name'],'镇海岚能光伏电厂')
        self.assertEqual(result['sites'][0]['location']['precision'],'area_reference')
        self.assertNotIn('source_id',result['sites'][0])
        result['sites'][0]['name']='changed'
        self.assertEqual(DEFAULT_SITES[0]['name'],'镇海岚能光伏电厂')

    def test_multi_plant_registry_and_invalid_location(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'plants.json';sites=json.loads(json.dumps(DEFAULT_SITES));other=json.loads(json.dumps(sites[0]));other.update(id='explicit-test-second-site',name='多站扩展软件夹具');sites.append(other)
            p.write_text(json.dumps(sites),encoding='utf-8')
            with patch.dict(os.environ,{'CECEP_SITES_PATH':str(p)}):
                self.assertEqual(directory()['count'],2)
                sites[1]['location']['latitude']=91;p.write_text(json.dumps(sites),encoding='utf-8')
                with self.assertRaises(ValueError):directory()
                sites[1]['location']['latitude']=True;p.write_text(json.dumps(sites),encoding='utf-8')
                with self.assertRaises(ValueError):directory()

    def test_corrupt_registry_is_not_silently_replaced(self):
        with patch.dict(os.environ,{'CECEP_SITES_PATH':'/nonexistent/explicit-test.json'}):
            with self.assertRaises(ValueError):directory()
