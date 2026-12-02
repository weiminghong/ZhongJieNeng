"""Append a version of the already-configured 21-column file; no source discovery/downloads."""
import csv,hashlib,json,os,shutil
from pathlib import Path
from datetime import date
from . import foundation_engine as engine,public_data

SUPPLY_COLUMNS=['直调负荷(预测)','联络线受电负荷(预测)','风电总加(预测)','非市场化核电总加(预测)','自备机组总加(预测)','地方电厂发电总加(预测)','直调负荷(实际)','联络线受电负荷(实际)','风电总加(实际)','抽蓄(实际)','地方电厂发电总加(实际)','非市场化核电总加(实际)','自备机组总加(实际)']

def ingest(c):
    meta,dates,_=public_data.dataset()
    digest=meta['source_hash'];vid='source_'+digest
    found=c.execute('SELECT source_version_id FROM source_version WHERE content_sha256=?',(digest,)).fetchone()
    source=public_data.source_path()
    configured=c.execute('SELECT * FROM configured_input WHERE id=?',('existing_public21',)).fetchone()
    if configured:
        if configured['canonical_path']!=str(source):raise ValueError('配置的数据路径已变化，未自动切换为未经确认的新来源')
    else:
        if not found:raise ValueError('首次自动接入须与已经核验的原始来源版本一致')
        with c:c.execute('INSERT INTO configured_input VALUES(?,?,?,?,?)',('existing_public21',str(source),digest,json.dumps(meta['source_columns'],ensure_ascii=False),engine.now()))
    if found:return engine.import_l1(c,found[0]),False
    original=c.execute('SELECT raw_column_names_json FROM source_version ORDER BY rowid LIMIT 1').fetchone()
    if not original or json.loads(original[0])!=meta['source_columns'] or len(meta['source_columns'])!=21:raise ValueError('已有来源的21列合同不一致，未自动接入新字段或新来源')
    root=engine.DB.resolve().parent/'foundation_sources';root.mkdir(exist_ok=True)
    if shutil.disk_usage(root).free<source.stat().st_size*3+10485760:raise OSError('来源归档空间不足')
    archive=root/(digest+'.csv')
    if not archive.exists():
        temporary=root/(digest+'.pending')
        with source.open('rb') as inp,temporary.open('wb') as out:shutil.copyfileobj(inp,out);out.flush();os.fsync(out.fileno())
        if hashlib.sha256(temporary.read_bytes()).hexdigest()!=digest:raise ValueError('源文件更新中，未接入不完整版本')
        temporary.replace(archive)
    if hashlib.sha256(archive.read_bytes()).hexdigest()!=digest:raise ValueError('来源归档校验不一致')
    rows=[];powers=[];supply=[];prices=[]
    next_id=c.execute('SELECT coalesce(max(interval_id),0)+1 FROM raw_interval').fetchone()[0]
    with archive.open(encoding='utf-8-sig',newline='') as stream:
        for line,r in enumerate(csv.DictReader(stream),2):
            if None in r or any(value is None for value in r.values()):raise ValueError('来源行不是完整21列，旧版本保持不变')
            day=date.fromisoformat(r['日期'].strip()).isoformat();h,m=map(int,r['时刻'].strip().split(':'));slot=(h*60+m)//15
            iid=next_id+len(rows)
            rows.append((iid,vid,line,r['日期'],r['时刻'],r['是否节假日'],r['是否周末休息日'],slot))
            powers.append(('public-data-plant',iid,vid,r['光伏总加(预测)'],r['光伏总加(实际)']))
            supply.append((iid,vid,*[r[col] for col in SUPPLY_COLUMNS]));prices.append((iid,vid,r['日前价格'],r['实时价格']))
    if len(rows)!=meta['row_count']:raise ValueError('来源行数与归档不一致')
    with c:
        c.execute('INSERT INTO source_version VALUES(?,?,?,?,?,?,?,?,?,?,?)',(vid,digest,str(archive),meta['bytes'],len(rows),'public_reference',json.dumps(meta['source_columns'],ensure_ascii=False),None,None,engine.now(),engine.now()))
        c.execute('INSERT INTO simulation_source VALUES(?,?,?,?)',('public-data-plant',vid,'existing_public21',engine.now()))
        c.executemany('INSERT INTO raw_interval VALUES(?,?,?,?,?,?,?,?)',rows)
        c.executemany('INSERT INTO plant_output_versioned VALUES(?,?,?,?,?)',powers)
        c.executemany('INSERT INTO market_supply_background VALUES('+','.join('?' for _ in range(15))+')',supply)
        c.executemany('INSERT INTO market_price VALUES(?,?,?,?)',prices)
    return engine.import_l1(c,vid),True
