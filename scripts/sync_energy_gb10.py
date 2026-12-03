"""Publish one verified CAISO source tree and dist; retain retired databases."""
from pathlib import Path
import argparse
import hashlib
import json
import shlex
import subprocess
import time
from urllib.request import urlopen
import paramiko

ROOT=Path(__file__).resolve().parents[1]
REMOTE='/home/priv/ZhongJieNeng'
BRANCH='codex/agent-workbench'


def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--manifest',type=Path,required=True);args=p.parse_args()
    manifest=args.manifest.resolve()
    if not manifest.is_relative_to(ROOT/'runtime'):raise ValueError('发布清单必须位于当前项目runtime')
    spec=json.loads(manifest.read_text(encoding='utf-8'))
    head=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip()
    tree=subprocess.check_output(['git','rev-parse','HEAD^{tree}'],cwd=ROOT,text=True).strip()
    if spec['tree']!=tree:raise ValueError('构建来源与待发布提交不一致')
    if subprocess.check_output(['git','rev-parse','origin/'+BRANCH],cwd=ROOT,text=True).strip()!=head:raise ValueError('请先推送已经验证的本次提交')
    dist=Path(spec['dist_dir']).resolve()
    if not dist.is_relative_to(ROOT/'runtime'):raise ValueError('仅发布隔离验证的构建目录')
    files={p.relative_to(dist).as_posix():{'bytes':p.stat().st_size,'sha256':sha(p)} for p in dist.rglob('*') if p.is_file()}
    if files!=spec['files'] or 'index.html' not in files:raise ValueError('构建产物校验失败')
    bundle=ROOT/'runtime/caiso-release.bundle'
    subprocess.run(['git','bundle','create',str(bundle),BRANCH],cwd=ROOT,check=True)
    c=paramiko.SSHClient();c.load_system_host_keys();c.connect('10.21.179.91',username='priv',key_filename=str(Path.home()/'.ssh/id_ed25519'),timeout=15)
    receipt={'commit':head,'tree':tree,'profile':'caiso_np15','authenticated_ui':'not_claimed_by_deployment_script','checks':[]}
    def run(command,timeout=180):
        _,o,e=c.exec_command(command,timeout=timeout)
        import threading
        errors=[];reader=threading.Thread(target=lambda:errors.append(e.read().decode(errors='replace')));reader.start();text=o.read().decode(errors='replace');reader.join()
        code=o.channel.recv_exit_status()
        if code:raise RuntimeError('远程发布步骤未完成：'+text[-1600:]+''.join(errors)[-1600:])
        return text.strip()
    def python(code,timeout=180):
        return run('cd '+REMOTE+' && PYTHONPATH=src TMPDIR='+REMOTE+'/runtime/tmp XDG_CACHE_HOME='+REMOTE+'/runtime/cache .venv/bin/python -c '+shlex.quote(code),timeout)
    def get(path,port=8503):
        with urlopen('http://10.21.179.91:'+str(port)+path,timeout=30) as r:return r.status,r.read()
    def snapshot(prefix=None):
        code="""import sqlite3,json,hashlib
c=sqlite3.connect('runtime/data/cecep.sqlite3');c.row_factory=sqlite3.Row
tables=['ml_object','op_record','rule_version','station_actual','weather_observation','rag_document','rag_chunk','model_version']
known={r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")};result={};prefix=PREFIX
for table in tables:
 if table not in known:continue
 query='SELECT * FROM "'+table+'" ORDER BY rowid'
 if prefix is not None:query+=' LIMIT '+str(prefix[table]['rows'])
 rows=[list(r) for r in c.execute(query)];result[table]={'rows':len(rows),'sha256':hashlib.sha256(json.dumps(rows,ensure_ascii=False,default=str,separators=(',',':')).encode()).hexdigest()}
c.close();print(json.dumps(result))""".replace('PREFIX',repr(prefix))
        return json.loads(python(code))
    try:
        receipt['other_ports_before']={str(p):get('/',p)[0] for p in (8501,8502)}
        receipt['listeners_before']=run("ss -ltn '( sport = :8501 or sport = :8502 )'")
        receipt['protected_before']=snapshot()
        receipt['private_settings_before']=python("from pathlib import Path;import hashlib;p=Path('runtime/private/llm-settings.json');print(hashlib.sha256(p.read_bytes()).hexdigest())")
        run('cd '+REMOTE+' && git diff --quiet --ignore-submodules && git diff --cached --quiet')
        target=REMOTE+'/runtime/source-transfers/caiso-'+head[:12]+'.bundle'
        staging=REMOTE+'/apps/web/.energy-upload-'+head[:12]
        run('mkdir -p '+shlex.quote(str(Path(target).parent).replace('\\','/'))+' '+shlex.quote(staging+'/assets'))
        with c.open_sftp() as f:
            f.put(str(bundle),target)
            for name in files:
                if name!='index.html' and not (name.startswith('assets/') and '/' not in name[7:]):raise ValueError('构建含未登记入口')
                f.put(str(dist/name),staging+'/'+name)
        python("from pathlib import Path;import hashlib,subprocess;p=Path("+repr(target)+");assert hashlib.sha256(p.read_bytes()).hexdigest()=="+repr(sha(bundle))+";subprocess.run(['git','bundle','verify',str(p)],check=True,capture_output=True)")
        run('cd '+REMOTE+' && git fetch --no-tags '+shlex.quote(target)+' refs/heads/'+BRANCH+':refs/remotes/origin/'+BRANCH+' && test "$(git rev-parse origin/'+BRANCH+')" = '+head+' && git merge --ff-only origin/'+BRANCH)
        receipt['remote_head']=run('cd '+REMOTE+' && git rev-parse HEAD')
        if receipt['remote_head']!=head:raise ValueError('发布提交不一致')
        receipt['main_backup']=python("from pathlib import Path;import sqlite3,json;d=Path('runtime/backups/before-caiso-"+head[:12]+".sqlite3');d.parent.mkdir(exist_ok=True);assert not d.exists();s=sqlite3.connect('runtime/data/cecep.sqlite3');t=sqlite3.connect(d);s.backup(t);t.close();s.close();print(json.dumps({'path':str(d),'bytes':d.stat().st_size}))")
        env='CECEP_ENERGY_DB_PATH='+REMOTE+'/runtime/data/energy.sqlite3 CECEP_ENERGY_KNOWLEDGE_DB_PATH='+REMOTE+'/runtime/data/energy_knowledge.sqlite3 '
        receipt['source_import']=run('cd '+REMOTE+' && '+env+'PYTHONPATH=src .venv/bin/python -m cecep_console.energy_imports runtime/assets/caiso_original_20261203/handoff.json',120)
        embedding='CECEP_KNOWLEDGE_EMBED_BACKEND=fastembed CECEP_KNOWLEDGE_EMBED_MODEL=BAAI/bge-small-zh-v1.5 CECEP_KNOWLEDGE_EMBED_CACHE='+REMOTE+'/runtime/cache/fastembed CECEP_KNOWLEDGE_EMBED_PATH='+REMOTE+'/runtime/cache/fastembed/models--Qdrant--bge-small-zh-v1.5/snapshots/46fbe35fd4374a00fee7de77dfddaeb6dd6a2c59 '
        receipt['project_material_import']=run('cd '+REMOTE+' && '+env+embedding+'PYTHONPATH=src OMP_NUM_THREADS=4 OPENBLAS_NUM_THREADS=4 TMPDIR='+REMOTE+'/runtime/tmp XDG_CACHE_HOME='+REMOTE+'/runtime/cache .venv/bin/python -m cecep_console.energy_knowledge runtime/assets/caiso_original_20261203/project_documents/retrieval_manifest.json',240)
        receipt['dist']=json.loads(python("""from pathlib import Path
import hashlib,json
root=Path('/home/priv/ZhongJieNeng').resolve();staging=Path(STAGING).resolve();assert staging.is_relative_to(root/'apps/web')
files=FILES
for rel,spec in files.items():
 p=staging/rel;assert p.stat().st_size==spec['bytes'];assert hashlib.sha256(p.read_bytes()).hexdigest()==spec['sha256']
dest=root/'apps/web/dist';old=root/'runtime/backups/web-before-caiso-HEAD';assert not old.exists()
if dest.exists():dest.rename(old)
staging.rename(dest);print(json.dumps({'files':files,'verified':True}))""".replace('STAGING',repr(staging)).replace('FILES',repr(files)).replace('HEAD',head[:12])))
        run('systemctl --user restart cecep-storage.service')
        for _ in range(30):
            try:
                health=json.loads(get('/api/health')[1])
                if health.get('profile')=='caiso_np15' and health.get('source_count')==1:break
            except OSError:pass
            time.sleep(.5)
        else:raise RuntimeError('新版服务未通过就绪核验')
        receipt['health']=health
        html=get('/')[1].decode();assert '<div id="root">' in html
        for name,specification in files.items():
            content=get('/'+name)[1]
            if hashlib.sha256(content).hexdigest()!=specification['sha256']:raise ValueError('线上静态文件与已验证构建不一致')
        receipt['protected_after']=snapshot(receipt['protected_before'])
        if receipt['protected_after']!=receipt['protected_before']:raise ValueError('封存原记录发生变化')
        receipt['private_settings_after']=python("from pathlib import Path;import hashlib;print(hashlib.sha256(Path('runtime/private/llm-settings.json').read_bytes()).hexdigest())")
        assert receipt['private_settings_after']==receipt['private_settings_before']
        receipt['db']=json.loads(python("from cecep_console.energy_store import opened;import json;\nwith opened() as c: print(json.dumps({'integrity':c.execute('PRAGMA integrity_check').fetchone()[0],'foreign_keys':len(c.execute('PRAGMA foreign_key_check').fetchall()),'sources':c.execute('select count(*) from energy_source').fetchone()[0],'intervals':c.execute('select count(*) from energy_interval').fetchone()[0],'models':c.execute('select count(*) from energy_model').fetchone()[0],'runs':c.execute('select count(*) from energy_run').fetchone()[0],'points':c.execute('select count(*) from energy_prediction').fetchone()[0],'plans':c.execute('select count(*) from energy_plan').fetchone()[0]}))"))
        assert receipt['db']['integrity']=='ok' and receipt['db']['foreign_keys']==0
        receipt['other_ports_after']={str(p):get('/',p)[0] for p in (8501,8502)}
        assert receipt['other_ports_after']==receipt['other_ports_before']
        receipt['service']=run('systemctl --user show cecep-storage.service --property=ActiveState,SubState,MainPID,ExecMainStatus')
        receipt['status']='published'
    finally:
        c.close();out=ROOT/'runtime/caiso-deployment-receipt.json';out.write_text(json.dumps(receipt,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'status':receipt['status'],'commit':head,'health':receipt['health'],'db':receipt['db']},ensure_ascii=False))


if __name__=='__main__':main()
