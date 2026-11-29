"""GB10 acceptance: real frozen weights, isolated transaction samples, honest live gaps.

The isolated branch never trains or writes to the running business database.
The live branch imports only an official original, a rule candidate and a pending
profile; it never invents a contract, receipt, clearing, meter or bill.
"""
from pathlib import Path
import argparse,base64,hashlib,io,json,os,sqlite3,sys,tempfile,time
from datetime import datetime,timedelta
from urllib.request import Request,build_opener,ProxyHandler
from urllib.parse import urlencode

ROOT=Path('/home/priv/ZhongJieNeng')
MODEL='model_943de0cb56174b869fc8b2546ca60731'
DAY='2025-11-29'
POLICY='https://zjjcmspublic.oss-cn-hangzhou-zwynet-d01-a.internet.cloud.zj.gov.cn/jcms_files/jcms1/web3586/site/attach/0/263a57cbda10408ca316d4b13cb54c9e.pdf'
OPENER=build_opener(ProxyHandler({}))


def protected(db):
    names=[r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'") if r[0].startswith('ml_') or r[0] in {'model_lifecycle_event','review_feedback','model_version','training_dataset_version','rule_version'}]
    result={}
    for n in sorted(names):
        query='SELECT * FROM "'+n+'"'+(" WHERE subject_id NOT IN ('worker','agent-task-worker','monitor')" if n=='ml_event' else '')+' ORDER BY rowid'
        result[n]=hashlib.sha256(json.dumps([list(r) for r in db.execute(query)],ensure_ascii=False,default=str,separators=(',',':')).encode()).hexdigest()
    return result


def isolated():
    import numpy as np
    live=sqlite3.connect(ROOT/'runtime/data/cecep.sqlite3');before=protected(live)
    dest=Path(tempfile.mkdtemp(prefix='isolated-operating-',dir=ROOT/'runtime/acceptance'))
    assert dest.resolve().is_relative_to(ROOT/'runtime/acceptance')
    target=sqlite3.connect(dest/'acceptance.sqlite3');live.backup(target);target.close()
    os.environ.update(CECEP_DB_PATH=str(dest/'acceptance.sqlite3'),CECEP_ML_ROOT=str(ROOT/'runtime/ml'),CECEP_KNOWLEDGE_ROOT=str(dest/'knowledge'),CECEP_OPERATING_ROOT=str(dest/'originals'),CECEP_KNOWLEDGE_ACCESS_JSON='',CECEP_ML_WORKER='0',CECEP_AGENT_WORKER='0',CECEP_KNOWLEDGE_EMBED_BACKEND='',CECEP_KNOWLEDGE_EMBED_MODEL='')
    from cecep_console.storage import Store
    from cecep_console import learning as ml,public_data,optimized_models as opt,operating_store as ledger,operating_tasks
    from cecep_console.knowledge_core import Access
    from cecep_console.api import create_app
    from fastapi.testclient import TestClient
    sys.path.insert(0,str(ROOT/'tests'))
    from operating_fixture import exercise
    s=Store();s.initialize();model=ml.get_object(s,MODEL,'model');p=model['payload']
    weight=ml.file_path(p['weights']['path']);weight_before=hashlib.sha256(weight.read_bytes()).hexdigest();assert weight_before==p['weights']['sha256']
    metadata,dates,days=public_data.dataset();data=opt.input_data(days,DAY,p['task'],p['policy'])
    start=datetime.fromisoformat(DAY+'T00:00:00+08:00')
    rows=[dict(start=(start+timedelta(minutes=15*int(slot))).isoformat(),end=(start+timedelta(minutes=15*(int(slot)+1))).isoformat(),features=[float(v) if np.isfinite(v) else None for v in x]) for slot,x in zip(data['slots'],data['x'])]
    with TestClient(create_app()) as client:result=exercise(client,model,rows,DAY)
    operating_tasks.execute(s,result['records']['task'])
    task=ledger.get(s,result['records']['task'],Access());assert task['state']=='completed',task
    reference=next(json.loads(r[0]) for r in s.db.execute("SELECT payload_json FROM ml_object WHERE kind='prediction'") if json.loads(r[0]).get('model_id')==MODEL and json.loads(r[0]).get('date')==DAY)
    actual=np.array([r['value'] for r in result['forecast']['rows']]);expected=np.array([r['predicted'] for r in reference['points']])
    error=float(np.max(np.abs(actual-expected)));assert error==0,error
    assert protected(live)==before and protected(s.db)==before
    assert hashlib.sha256(weight.read_bytes()).hexdigest()==weight_before
    assert not s.db.execute('PRAGMA foreign_key_check').fetchall()
    receipt=dict(status='passed',isolated_database=str(dest/'acceptance.sqlite3'),model_name=model['display_name'],model_id=MODEL,weight_sha256=weight_before,source_hash=metadata['source_hash'],source_rows=metadata['row_count'],date=DAY,prediction_points=len(actual),max_difference_from_existing_prediction=error,independent_expected_yuan=result['expected_total'],actual_total_yuan=result['calculation']['total_yuan'],matched=result['verification']['matched'],rights=result['balance'],task_state=task['state'],live_and_isolated_training_rsi_unchanged=True,notice=result['notice'])
    s.close();live.close();return receipt


def live():
    actor='技术验收（用户授权）';reason='只收录真实官方原件和待核经营档案，核验缺口；未发送交易、未生成虚构经营数据。'
    count=0
    def api(path,body=None):
        request=Request('http://127.0.0.1:8503'+path,data=json.dumps(body,ensure_ascii=False).encode() if body is not None else None,headers={'Content-Type':'application/json'})
        with OPENER.open(request,timeout=90) as response:return json.load(response)
    def command(action,**body):
        nonlocal count
        count+=1
        return api('/api/v1/operations/commands',dict(action=action,actor=actor,reason=reason,key='operating-live-v1:'+action+':'+str(count),confirmed=True,**body))
    def put(kind,metadata,profile=None):
        key='operating-live-import-v1:'+kind
        body=dict(kind=kind,profile_id=profile,source_kind='actual_declared',metadata=metadata,actor=actor,reason=reason,key=key)
        preview=api('/api/v1/operations/preview',body);assert preview['valid'],preview
        body.update(confirmed=True,preview_hash=preview['preview_hash']);return api('/api/v1/operations/imports',body)['id']
    db=sqlite3.connect(ROOT/'runtime/data/cecep.sqlite3');before=protected(db)
    destination=ROOT/'runtime/policy-sources/zhejiang-250-2025.pdf';destination.parent.mkdir(parents=True,exist_ok=True)
    if destination.is_file():raw=destination.read_bytes()
    else:
        with OPENER.open(POLICY,timeout=60) as response:raw=response.read(8388609)
        assert raw.startswith(b'%PDF') and 0<len(raw)<=8388608
        with destination.open('xb') as f:f.write(raw)
    assert raw.startswith(b'%PDF') and len(raw)<=8388608
    from pypdf import PdfReader,PdfWriter
    reader=PdfReader(io.BytesIO(raw));assert len(reader.pages)==28
    def document(title,filename,content):
        metadata=dict(title=title,filename=filename,content_base64=base64.b64encode(content).decode(),issuer='浙江省发展和改革委员会、浙江省能源局',document_number='浙发改能源〔2025〕250号',source_url=POLICY,published_at=None,effective_from='2026-01-01',effective_to=None,region='浙江',market='全部',scope='*',authority='official',environment='research',visibility='public',actor=actor,reason=reason+' 原文签署2025-10-31，网站公开日期2025-11-04；未核时分，不虚填发布时间。',key='operating-250-v1:'+hashlib.sha256(content).hexdigest())
        return api('/api/v1/knowledge/documents',metadata)
    original=document('浙江新能源电价改革方案 · 官方完整原件（待完整识别核对）','浙江新能源电价改革250号.pdf',raw)
    writer=PdfWriter()
    for index in [4,5,6]:writer.add_page(reader.pages[index])
    buffer=io.BytesIO();writer.write(buffer);excerpt_bytes=buffer.getvalue()
    excerpt=document('浙江新能源电价改革方案 · 官方原件第5—7页摘页（研究参考）','官方原件第5—7页摘页.pdf',excerpt_bytes)
    text=''.join(c['text'] for c in excerpt['clauses']);assert '机制' in text and '上网' in text and ('三者' in text or '最小' in text),text
    assert excerpt['version']['parse_status']=='ready',excerpt['version']
    actions={'draft':['submit','approve','publish'],'submitted':['approve','publish'],'approved':['publish'],'published':[]}
    for action in actions[excerpt['version']['state']]:
        excerpt=api('/api/v1/knowledge/publication-commands',dict(version_id=excerpt['version']['id'],action=action,actor=actor,reason=reason+' 仅核对原件第5—7页摘页，摘页页码加4对应完整原件；不是主体业务授权，也不表示完整政策已识别。',key='operating-excerpt-v1:'+action,confirmed=True))
    indexed=api('/api/v1/knowledge/index-commands',dict(version_id=excerpt['version']['id'],actor=actor,reason=reason,key='operating-excerpt-index-v1'))
    today=datetime.now().astimezone(__import__('datetime').timezone(timedelta(hours=8))).date().isoformat()
    profile=put('profile',dict(name='岚能光伏 · 经营档案待核',station='岚能光伏（资料待核）',source_ref='用户项目申报材料所述场站；原件、市场主体、节点、计量与资格尚未入本经营账本，容量亦待原件核验',effective_from=today))
    clause=next(c for c in excerpt['clauses'] if '机制' in c['text'] and ('差价' in c['text'] or '结算' in c['text']))
    rule=put('rule',dict(name='浙江机制差价 · 首月口径技术验核候选',source_ref=POLICY,period_start='2026-01-01',period_end='2026-01-31',region='浙江',market='通用',subject_type='光伏',tool='mechanism_monthly_v1',clause_ids=[clause['id']],parameters=dict(reference_type='现货实时光伏同类项目月度加权均价'),applicability_basis='2026年首月规则候选；具体场站存量/增量、机制资格、机制价、比例、年度余额及适用版本仍缺原件核对',exceptions='不替代市场化电能结算；机制电量与绿电、绿证防重；后续修订及实际主体适用性未完整核验',example_source='explicit_test',example_input=dict(actual_export_mwh='2800',ratio='0.5',mechanism_price='100',market_reference='80',annual_limit_mwh='1000',prior_settled_mwh='900'),expected=dict(amount='2000')),profile)
    test=command('test_rule',record_id=rule);assert test['passed']
    # No business approval is issued by a declared intranet identity.
    task=command('start_workflow',workflow=dict(profile_id=profile,period_start=today,period_end=today,task_type='readiness_scan'))
    for _ in range(30):
        task_detail=api('/api/v1/operations/records/'+task['id'])
        if task_detail['state'] not in {'queued','running'}:break
        time.sleep(1)
    assert task_detail['state']=='completed',task_detail
    readiness=api('/api/v1/operations/readiness?'+urlencode(dict(profile_id=profile,period_start=today,period_end=today)))
    assert readiness['overall']=='资料尚未齐备'
    records=api('/api/v1/operations/catalog?profile_id='+profile)['records']
    forbidden={'contract','right','reservation','right_use','bid','submission','receipt','clearing','meter','reference','assessment','bill'}
    assert not any(r['kind'] in forbidden for r in records)
    search=api('/api/v1/knowledge/search?'+urlencode(dict(q='机制电量差价结算和绿色电力三者取小',region='浙江',market='全部',business_date='2026-01-01',environment='research')))
    assert any(h['authority']=='official' and h['version_id']==excerpt['version']['id'] for h in search['hits']),search
    assert before==protected(db);db.close()
    return dict(status='passed',profile_id=profile,rule_id=rule,task_id=task['id'],official_original=dict(sha256=hashlib.sha256(raw).hexdigest(),pages=28,parse_status=original['version']['parse_status'],state=original['version']['state']),official_excerpt=dict(original_pages=[5,6,7],version_id=excerpt['version']['id'],state=excerpt['version']['state'],index_status=indexed.get('semantic',{}).get('status')),candidate_sample_passed=True,rule_state='draft',readiness=readiness,no_fabricated_operating_facts=True,training_rsi_unchanged=True,notice='完整原件待识别；摘页仅为研究证据。实际业务规则未启用，市场资格、合同权益、申报回执、出清、计量与账单仍待真实资料。')


def main():
    if os.name!='posix' or Path.cwd().resolve()!=ROOT:raise RuntimeError('Run only in the authorized GB10 product workspace')
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('mode',choices=['isolated','live']);args=parser.parse_args()
    destination=ROOT/'runtime/acceptance';destination.mkdir(parents=True,exist_ok=True)
    assert destination.resolve()==destination
    result=isolated() if args.mode=='isolated' else live()
    target=destination/('operating-'+args.mode+'.json');target.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(dict(status=result['status'],receipt=str(target),mode=args.mode),ensure_ascii=False))


if __name__=='__main__':main()
