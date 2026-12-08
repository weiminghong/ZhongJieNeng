"""Explicit software fixtures for local forecast selection, cache and failure."""
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from cecep_console import energy_site_weather as weather
from cecep_console.energy_ingest_api import attach


AT=datetime(2026,12,8,15,7,tzinfo=timezone.utc)


def payload():
    def row(hour,temperature):
        return {'time':f'2026-12-08T{hour}:00:00Z','data':{'instant':{'details':{'air_temperature':temperature,'wind_speed':0,'cloud_area_fraction':100}},'next_1_hours':{'summary':{'symbol_code':'cloudy'}}}}
    return {'properties':{'meta':{'updated_at':'2026-12-08T13:00:00Z','units':{'air_temperature':'celsius','wind_speed':'m/s'}},'timeseries':[row('14',9),row('15',0),row('16',99)]}}


class Response:
    status=200
    headers={'Expires':'Tue, 08 Dec 2026 15:30:00 GMT'}
    def __enter__(self):return self
    def __exit__(self,*args):pass
    def read(self,limit):return json.dumps(payload()).encode()


class SiteWeatherTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.env=patch.dict(os.environ,{'CECEP_SITE_WEATHER_CACHE':self.tmp.name,'CECEP_SITES_PATH':''});self.env.start()
    def tearDown(self):self.env.stop();self.tmp.cleanup()

    def test_current_hour_zero_units_and_no_future_weather(self):
        item=weather.project(payload(),AT)
        self.assertEqual(item['temperature_c'],0);self.assertEqual(item['wind_speed_ms'],0)
        self.assertEqual(item['condition'],'阴');self.assertIn('T15:',item['valid_at'])
        future=payload();future['properties']['timeseries']=future['properties']['timeseries'][-1:]
        with self.assertRaises(ValueError):weather.project(future,AT)
        old=payload();old['properties']['meta']['updated_at']='2026-12-06T00:00:00Z'
        with self.assertRaises(ValueError):weather.project(old,AT)

    def test_registered_coordinates_and_three_hour_persistent_cache(self):
        with patch.object(weather,'urlopen',return_value=Response()) as fetch:
            first=weather.current('zhenhai-lanneng',at=AT)
            second=weather.current('zhenhai-lanneng',at=AT+timedelta(minutes=30))
            self.assertEqual(fetch.call_count,1);self.assertEqual(first['status'],'ready')
            self.assertEqual(second['temperature_c'],0)
            url=fetch.call_args.args[0].full_url
            self.assertTrue(url.startswith(weather.URL+'?'));self.assertIn('lat=30.0235',url);self.assertIn('lon=121.6294',url)
            self.assertEqual(first['kind'],'local_public_forecast')
            self.assertTrue(list(Path(self.tmp.name).glob('*.json')))
            with self.assertRaises(ValueError):weather.current('unknown-or-url-injection',at=AT)
            self.assertEqual(fetch.call_count,1)

    def test_failed_fetch_has_persistent_cooldown_and_never_fabricates_sunshine(self):
        with patch.object(weather,'urlopen',side_effect=OSError('network down')) as fetch:
            first=weather.current('zhenhai-lanneng',at=AT)
            again=weather.current('zhenhai-lanneng',at=AT+timedelta(minutes=1))
            self.assertEqual(fetch.call_count,1)
            self.assertEqual(first['status'],'unavailable');self.assertIsNone(again['condition'])
            self.assertIsNone(again['temperature_c']);self.assertIsNone(again['wind_speed_ms'])
            weather.current('zhenhai-lanneng',at=AT+timedelta(minutes=6))
            self.assertEqual(fetch.call_count,2)

    def test_corrupt_cache_is_recovered_and_old_forecast_is_not_served_as_current(self):
        with patch.object(weather,'urlopen',return_value=Response()):weather.current('zhenhai-lanneng',at=AT)
        cache=next(Path(self.tmp.name).glob('*.json'));cache.write_text('{bad',encoding='utf-8')
        with patch.object(weather,'urlopen',return_value=Response()) as fetch:
            self.assertEqual(weather.current('zhenhai-lanneng',at=AT)['status'],'ready');self.assertEqual(fetch.call_count,1)
        with patch.object(weather,'urlopen',side_effect=OSError('down')):
            self.assertEqual(weather.current('zhenhai-lanneng',at=AT+timedelta(days=2))['status'],'unavailable')

    def test_route_requires_existing_read_access(self):
        app=FastAPI()
        def denied(request):raise HTTPException(403,'需要登录')
        attach(app,Path(self.tmp.name)/'unused.sqlite3',denied,lambda request:'unused')
        with TestClient(app) as client,patch.object(weather,'urlopen') as fetch:
            self.assertEqual(client.get('/api/v1/energy/sites/zhenhai-lanneng/weather').status_code,403)
            fetch.assert_not_called()
