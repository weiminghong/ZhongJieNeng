"""GB10 acceptance with existing originals only; no training, downloads or fake trades."""
from pathlib import Path
from datetime import datetime,timezone
import json,time
from urllib.request import Request,build_opener,ProxyHandler
from urllib.parse import urlencode


def main():
    root=Path('/home/priv/ZhongJieNeng')
    if Path.cwd().resolve()!=root:raise RuntimeError('Run on authorized GB10 workspace only')
    from cecep_console.storage import Store
    from cecep_console import knowledge_core as kb
    from scripts.accept_data21 import training_snapshot
    before=json.loads((root/'runtime/policy-chain-before.json').read_text())
    opener=build_opener(ProxyHandler({}));serial=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%f')
    def api(path,body=None):
        with opener.open(Request('http://127.0.0.1:8503'+path,data=json.dumps(body).encode() if body else None,headers={'Content-Type':'application/json'}),timeout=120) as r:return json.load(r)
    with Store() as s:
        old=dict(s.db.execute("SELECT * FROM knowledge_version WHERE parse_status='needs_ocr' AND document_number='浙发改能源〔2025〕250号' ORDER BY rowid LIMIT 1").fetchone())
        raw=kb.original_path(s,old).read_bytes()
        keys=['title','issuer','document_number','source_url','published_at','effective_from','effective_to','region','market','scope','authority','environment','visibility']
        meta={k:old[k] for k in keys};meta['title']='浙江新能源电价改革方案 · 28页完整原件自动识别（待内容审核）'
        recognized=kb.upload(s,meta,old['filename'],raw,'既有政策识别技术验收','仅识别已有原件，保留自动识别页和置信度；不发布、不批准规则、不改旧引用。','policy-chain-existing-original-v1',kb.Access(),document_id=old['document_id'],parent_version_id=old['version_id'])
        pages={c['anchor']['page'] for c in recognized['clauses']}
        assert pages==set(range(1,29)) and recognized['version']['parse_status']=='ready'
        scanned=[c for c in recognized['clauses'] if c['anchor'].get('extraction')=='ocr']
        assert scanned and all(c['anchor']['page']==2 for c in scanned)
        assert any('2026年1月1日' in c['text'] for c in scanned)
        assert recognized['version']['state']=='draft'
        profile=s.db.execute("SELECT record_id FROM op_record WHERE kind='profile' AND source_kind='actual_declared' ORDER BY rowid LIMIT 1").fetchone()[0]
    params=urlencode(dict(profile_id=profile,period_start='2026-11-30',period_end='2026-11-30'))
    r=api('/api/v1/operations/policy-readiness?'+params)
    assert len(r['coverage'])==8 and len(r['materials'])==11
    assert all(not c['usable'] for c in r['coverage'])
    assert all(m['count']==0 for m in r['materials'] if m['kind'] not in {'profile'})
    state=api('/api/v1/operations/readiness?'+params)
    assert not state['stages'][1]['ready'] and state['overall']=='资料尚未齐备'
    task=api('/api/v1/operations/commands',dict(action='start_workflow',workflow=dict(profile_id=profile,period_start='2026-11-30',period_end='2026-11-30',task_type='readiness_scan'),actor='政策业务链技术验收',reason='用户授权：按实际已有资料盘点政策适用与业务缺口，不生成交易或金额。',key='policy-chain-scan:'+serial))
    end=time.monotonic()+90
    while True:
        detail=api('/api/v1/operations/records/'+task['id'])
        if detail['state'] not in {'queued','running'}:break
        if time.monotonic()>end:raise RuntimeError('Readiness task timeout')
        time.sleep(1)
    assert detail['state']=='completed'
    report=detail['history'][-1]['outputs']['report_text']
    assert '平台回执' in report and '账单' in report and '机制' in report and '规则' in report
    assert training_snapshot()==before['protected']
    with Store(readonly=True) as s:
        facts=[list(r) for r in s.db.execute("SELECT record_id,kind,source_kind FROM op_record WHERE kind NOT IN ('workflow_task') ORDER BY rowid")]
        assert facts==before['facts']
        assert [list(r) for r in s.db.execute('SELECT * FROM schema_migration ORDER BY rowid')]==before['migrations']
        assert s.db.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
        assert not s.db.execute('PRAGMA foreign_key_check').fetchall()
    receipt=dict(status='passed',recognized_pages=len(pages),ocr_pages=[2],new_version=recognized['version']['id'],publication='draft_content_review_required',coverage_tools=8,material_categories=11,task_id=task['id'],training_rsi_weights_unchanged=True,formal_facts_unchanged=True,migrations_unchanged=True,no_downloads=True,missing=r['materials'])
    (root/'runtime/policy-chain-live.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({k:v for k,v in receipt.items() if k!='missing'},ensure_ascii=False))


if __name__=='__main__':main()
