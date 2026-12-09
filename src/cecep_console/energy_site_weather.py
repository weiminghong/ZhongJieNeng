"""Current local forecast for the map; never an input to the CAISO replay.

MET Norway permits reuse under CC BY 4.0. Outside the Nordic region identical
requests are cached for at least three hours. Only registered coordinates leave
the server; neither user identity nor model/business data are sent upstream.
"""
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
import hashlib
import json
import math
import os
from pathlib import Path
import tempfile
import threading
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from .energy_sites import directory

URL = 'https://api.met.no/weatherapi/locationforecast/2.0/compact'
ATTRIBUTION = 'MET Norway'
LICENSE = 'https://api.met.no/doc/License'
_LOCKS = [threading.Lock() for _ in range(32)]
_SYMBOLS = {'clearsky':'晴','fair':'晴间多云','partlycloudy':'多云','cloudy':'阴',
            'fog':'雾','lightrain':'小雨','rain':'雨','heavyrain':'大雨',
            'lightrainshowers':'小阵雨','rainshowers':'阵雨','heavyrainshowers':'强阵雨',
            'lightsleet':'小雨夹雪','sleet':'雨夹雪','heavysleet':'强雨夹雪',
            'lightsnow':'小雪','snow':'雪','heavysnow':'大雪',
            'lightsnowshowers':'小阵雪','snowshowers':'阵雪','heavysnowshowers':'强阵雪',
            'lightsleetshowers':'雨夹雪','sleetshowers':'雨夹雪','heavysleetshowers':'强雨夹雪'}


def _time(value):
    result = datetime.fromisoformat(value.replace('Z','+00:00'))
    if result.tzinfo is None: raise ValueError('天气时区缺失')
    return result.astimezone(timezone.utc)


def _number(value, low, high):
    if type(value) not in (int,float) or not math.isfinite(value) or not low<=value<=high:
        return None
    return value


def _save(root, cache, record):
    fd,tmp=tempfile.mkstemp(dir=root,prefix='weather-',suffix='.tmp')
    try:
        with os.fdopen(fd,'w',encoding='utf-8') as out: json.dump(record,out,ensure_ascii=False,allow_nan=False)
        os.replace(tmp,cache)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)


def project(payload, at):
    """Select the forecast valid for the present hour, not a later forecast."""
    props=payload['properties'];meta=props['meta'];units=meta['units']
    issued=_time(meta['updated_at'])
    if issued>at+timedelta(minutes=10) or at-issued>timedelta(hours=24):
        raise ValueError('天气产品已过期')
    eligible=[item for item in props['timeseries'] if _time(item['time'])<=at]
    if not eligible: raise ValueError('尚无当前时段天气')
    row=max(eligible,key=lambda item:_time(item['time']));valid=_time(row['time'])
    if at-valid>timedelta(minutes=90): raise ValueError('当前时段天气已过期')
    detail=row['data']['instant']['details']
    temperature=_number(detail.get('air_temperature'),-100,70) if units.get('air_temperature')=='celsius' else None
    wind=_number(detail.get('wind_speed'),0,150) if units.get('wind_speed')=='m/s' else None
    symbol=row['data'].get('next_1_hours',{}).get('summary',{}).get('symbol_code','')
    base=symbol.split('_')[0].replace('andthunder','')
    condition=_SYMBOLS.get(base)
    if condition and 'thunder' in symbol: condition+='伴雷电'
    if temperature is None and wind is None and condition is None: raise ValueError('天气读数缺失')
    return dict(valid_at=valid.isoformat(),issued_at=issued.isoformat(),condition=condition,
                temperature_c=temperature,wind_speed_ms=wind,
                cloud_cover_percent=_number(detail.get('cloud_area_fraction'),0,100))


def current(site_id, *, at=None,db_path=None):
    if db_path is not None:
        from .energy_site_bindings import directory as stored_directory
        sites=stored_directory(db_path)['sites']
    else:sites=directory()['sites']
    site=next((s for s in sites if s['id']==site_id),None)
    if site is None: raise ValueError('所选电厂不存在')
    at=at or datetime.now(timezone.utc)
    loc=site['location'];coords={'lat':f"{loc['latitude']:.4f}",'lon':f"{loc['longitude']:.4f}"}
    query=urlencode(coords);key=hashlib.sha256(query.encode()).hexdigest()
    root=Path(os.environ.get('CECEP_SITE_WEATHER_CACHE',str(Path(__file__).resolve().parents[2]/'runtime/cache/site-weather')))
    root.mkdir(parents=True,exist_ok=True);cache=root/(key+'.json')
    record=None;upstream_failed=False
    with _LOCKS[int(key[:4],16)%len(_LOCKS)]:
        try:
            candidate=json.loads(cache.read_text(encoding='utf-8'))
            _time(candidate['refresh_after']);_time(candidate['fetched_at'])
            if candidate['query']==query and isinstance(candidate.get('payload'),(dict,type(None))): record=candidate
        except (OSError,ValueError,KeyError,TypeError): pass
        if not record or _time(record['refresh_after'])<=at:
            try:
                headers={'User-Agent':'ZhongJieNengWeather/1.0 https://github.com/weiminghong/ZhongJieNeng','Accept':'application/json'}
                with urlopen(Request(URL+'?'+query,headers=headers),timeout=8) as response:
                    if response.status!=200: raise ValueError('天气接口暂不可用')
                    raw=response.read(512*1024+1)
                    if len(raw)>512*1024: raise ValueError('天气响应过大')
                    payload=json.loads(raw);project(payload,at)
                    refresh=at+timedelta(hours=3)
                    expires=response.headers.get('Expires')
                    if expires: refresh=max(refresh,parsedate_to_datetime(expires).astimezone(timezone.utc))
                record={'query':query,'fetched_at':at.isoformat(),'refresh_after':refresh.isoformat(),'payload':payload}
                _save(root,cache,record)
            except (OSError,ValueError,KeyError,TypeError,OverflowError):
                upstream_failed=True
                # Persist cooldown even when the first request fails; user polling
                # and process restarts must not multiply identical upstream calls.
                record={**(record or {'query':query,'payload':None,'fetched_at':at.isoformat()}),
                        'refresh_after':(at+timedelta(minutes=5)).isoformat(),'upstream_failed':True}
                try: _save(root,cache,record)
                except OSError: pass
        base=dict(site_id=site_id,provider=ATTRIBUTION,license_url=LICENSE,kind='local_public_forecast',
                  requested_location={'latitude':float(coords['lat']),'longitude':float(coords['lon'])})
        if record and record.get('payload'):
            try:
                values=project(record['payload'],at)
                return {**base,**values,'status':'stale' if upstream_failed or record.get('upstream_failed') else 'ready',
                        'fetched_at':record['fetched_at'],'message':'天气更新暂缓' if upstream_failed else None}
            except (ValueError,KeyError,TypeError,OverflowError): pass
        return {**base,'status':'unavailable','valid_at':None,'issued_at':None,'condition':None,
                'temperature_c':None,'wind_speed_ms':None,'message':'当地天气暂不可用，系统将自动重试。'}
