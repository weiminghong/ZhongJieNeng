"""Plant directory for the GIS workspace, independent of research datasets."""
from copy import deepcopy
import json
import math
import os
from pathlib import Path

DEFAULT_SITES=[dict(id='zhenhai-lanneng',name='镇海岚能光伏电厂',company='宁波镇海岚能新能源科技有限公司',
 region='浙江省宁波市镇海区',capacity_mw=112,market='浙江电力市场',
 location=dict(latitude=30.02352,longitude=121.6294,precision='area_reference',label='岚山水库项目区域'),
 data_status='场站运行数据待接入',capacity_note='项目书信息',source_mode='project_reference'),
 dict(id='hypothetical-xihu',name='西湖光伏电厂（假设）',company='假设项目单位',
      region='浙江省杭州市萧山区',capacity_mw=50,market='浙江电力市场',
      location=dict(latitude=30.18,longitude=120.28,precision='area_reference',label='萧山示意区域'),
      data_status='假设电厂展示',capacity_note='用户指定的假设示例',source_mode='synthetic'),
 dict(id='hypothetical-nanhu',name='南湖光伏电厂（假设）',company='假设项目单位',
      region='浙江省嘉兴市南湖区',capacity_mw=80,market='浙江电力市场',
      location=dict(latitude=30.75,longitude=120.83,precision='area_reference',label='南湖示意区域'),
      data_status='假设电厂展示',capacity_note='用户指定的假设示例',source_mode='synthetic'),
 dict(id='hypothetical-linhai',name='临海光伏电厂（假设）',company='假设项目单位',
      region='浙江省台州市临海市',capacity_mw=60,market='浙江电力市场',
      location=dict(latitude=28.85,longitude=121.15,precision='area_reference',label='临海示意区域'),
      data_status='假设电厂展示',capacity_note='用户指定的假设示例',source_mode='synthetic')]


def directory():
    configured=os.environ.get('CECEP_SITES_PATH')
    try:
        sites=json.loads(Path(configured).read_text(encoding='utf-8')) if configured else deepcopy(DEFAULT_SITES)
        if not isinstance(sites,list) or not 1<=len(sites)<=1000:raise ValueError()
        seen=set()
        for site in sites:
            if not isinstance(site,dict) or not all(isinstance(site.get(k),str) and 0<len(site[k])<=200 for k in ('id','name','region','market','company','data_status','capacity_note')):raise ValueError()
            if site['id'] in seen:raise ValueError()
            mode=site.setdefault('source_mode','project_reference')
            if mode not in ('project_reference','synthetic') or mode=='synthetic' and '假设' not in site['name']:raise ValueError()
            seen.add(site['id']);n=site.get('capacity_mw')
            if type(n) not in (int,float) or not math.isfinite(n) or n<=0:raise ValueError()
            loc=site['location']
            if loc.get('precision') not in ('area_reference','verified'):raise ValueError()
            if not isinstance(loc.get('label'),str) or len(loc['label'])>200:raise ValueError()
            for key,limit in [('latitude',90),('longitude',180)]:
                n=loc.get(key)
                if type(n) not in (int,float) or not math.isfinite(n) or abs(n)>limit:raise ValueError()
    except (OSError,ValueError,KeyError,TypeError):
        raise ValueError('电厂档案暂不可用，请联系管理员核对；原有业务仍可查看') from None
    return dict(sites=sites,count=len(sites),default_site=sites[0]['id'])
