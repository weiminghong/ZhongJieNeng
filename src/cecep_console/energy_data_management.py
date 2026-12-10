"""Read-only inventory of retained research records and integration boundaries."""
from datetime import date
import json

from .energy_contracts import MODULES, hours
from .energy_store import opened, source


PARTNER_STREAMS = [
    dict(name='场站运行与调度',purpose='设备、限电和调度信息按实际有效时段接续',model_input=True,
         state='接入预留',missing=['真实场站与设备','字段与单位','有效及到达时间','指令与回执版本']),
    dict(name='天空视频与图像', purpose='统一服务器存储、基础查看与管理', model_input=False,
         state='接入预留', missing=['站点与设备','媒体格式与规模','传输方式','存储及访问授权']),
    dict(name='日照与辐照预测产品', purpose='经核验后供功率预测及日内修正使用', model_input=True,
         state='待产品与接口确认', missing=['物理量与单位','时间粒度','起报、有效与到达时间','地点与质量标识','历史覆盖及样例']),
    dict(name='正式规则与经营原件',purpose='规则适用、合同权益及正式结算按真实原件核对',model_input=False,
         state='接入预留',missing=['规则原文及版本','适用市场和主体','合同与权益','出清计量账单','明确费用口径']),
]


def inventory(path, source_id, day, kind='raw', page=0):
    if kind not in ('raw','prediction','plan','review') or type(page) is not int or page<0:
        raise ValueError('请选择有效的数据类别与页码')
    date.fromisoformat(day)
    start,end=hours(day)[0]['start'],hours(day)[-1]['end']
    with opened(path) as c:
        src=source(c,source_id)
        bounds=c.execute('SELECT min(start_at),max(end_at),count(*) FROM energy_interval WHERE source_id=?',(source_id,)).fetchone()
        if not bounds[0] or start<bounds[0] or start>=bounds[1]:
            raise ValueError('所选业务日期不在当前资料覆盖范围内')
        args=(source_id,start,end)
        raw_sql='FROM energy_interval WHERE source_id=? AND start_at>=? AND start_at<?'
        run_sql='FROM energy_run WHERE source_id=? AND day=?'
        plan_sql='FROM energy_plan WHERE source_id=? AND day=?'
        review_sql='FROM energy_review r JOIN energy_plan p ON p.id=r.plan_id WHERE p.source_id=? AND p.day=?'
        def count(sql,params):return c.execute('SELECT count(*) '+sql,params).fetchone()[0]
        totals={'raw':count(raw_sql,args),'prediction':count(run_sql,(source_id,day)),
                'plan':count(plan_sql,(source_id,day)),'review':count(review_sql,(source_id,day))}
        total=totals[kind];page=min(page,max(0,(total-1)//5));offset=page*5
        rows=[]
        if kind=='raw':
            for r in c.execute('SELECT start_at,end_at '+raw_sql+' ORDER BY start_at LIMIT 5 OFFSET ?',(*args,offset)):
                rows.append(dict(name='原始资料',start=r['start_at'],end=r['end_at'],status='已保存',detail='原始字段值保留，可定位所选时段查看'))
        elif kind=='prediction':
            for r in c.execute('SELECT id,module,created_at,origin '+run_sql+' ORDER BY rowid LIMIT 5 OFFSET ?',(source_id,day,offset)):
                n=count('FROM energy_prediction WHERE run_id=?',(r['id'],))
                rows.append(dict(name=MODULES.get(r['module'],{}).get('name','预测运行'),created_at=r['created_at'],
                                 status='历史保存结果' if r['origin']=='recorded' else '模型调用结果',detail=f'保存 {n} 个预测区间'))
        elif kind=='plan':
            for r in c.execute('SELECT version,created_at,purpose,id '+plan_sql+' ORDER BY rowid DESC LIMIT 5 OFFSET ?',(source_id,day,offset)):
                archived=bool(c.execute('SELECT 1 FROM energy_archive WHERE plan_id=?',(r['id'],)).fetchone())
                rows.append(dict(name=('日前' if r['purpose']=='day_ahead' else '日内')+'方案',created_at=r['created_at'],
                                 status='已归档' if archived else '未归档',detail=f'第 {r["version"]} 版'))
        else:
            for r in c.execute('SELECT r.created_at,r.observed_until,r.samples_json,p.version '+review_sql+' ORDER BY r.rowid DESC LIMIT 5 OFFSET ?',(source_id,day,offset)):
                rows.append(dict(name='方案复盘',created_at=r['created_at'],status='已保存',
                                 detail=f'方案第 {r["version"]} 版，保存 {len(json.loads(r["samples_json"]))} 个复盘区间',observed_until=r['observed_until']))
        return dict(source_name=src['metadata'].get('source_name',src['metadata'].get('name','当前资料')),day=day,
                    range_start=bounds[0],range_end=bounds[1],source_rows=bounds[2],field_count=len(src['metadata'].get('fields',[])),
                    totals=totals,kind=kind,items=rows,page=page,pages=max(1,(total+4)//5),total=total)


def integration_status():
    from .model_settings import load_settings
    try:
        config=load_settings()
        model=dict(model=config.model,enabled=config.enabled,ready=config.ready,
                   state='已启用，连通性未在此测试' if config.ready else '外部模型调用暂停或尚未就绪',
                   mode='configured' if config.ready else 'deterministic_tools_only')
    except ValueError:
        model=dict(model=None,enabled=False,ready=False,state='私有配置待管理员核对',mode='deterministic_tools_only')
    return dict(streams=PARTNER_STREAMS,model=model,
                boundary='合作方处理视频图像并提供日照产品；我方负责统一系统整合与专业预测。',
                existing_weather='现有公开历史气象代理继续可查；合作方现场产品另行对接。',
                rsi='先积累数据并验证小模型，再评估本地部署、微调和审核后的迭代。')
