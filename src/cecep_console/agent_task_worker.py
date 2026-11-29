"""Single persistent research-task controller, independent of model training."""
import os
for name in ("OMP_NUM_THREADS","OPENBLAS_NUM_THREADS","MKL_NUM_THREADS","NUMEXPR_NUM_THREADS"):
    os.environ[name]="4"
from pathlib import Path
import signal
import time
from .storage import Store
from . import learning as ml
from .agent_tasks import execute


def controller():
    import fcntl
    base=Path(os.environ.get("CECEP_AGENT_ROOT",str(ml.root().parent/"agent"))).resolve()
    base.mkdir(parents=True,exist_ok=True)
    for name in ("tmp","cache"):(base/name).mkdir(exist_ok=True)
    os.environ["TMPDIR"]=str(base/"tmp")
    stopped=False
    def stop(*_):
        nonlocal stopped
        stopped=True
    signal.signal(signal.SIGTERM,stop);signal.signal(signal.SIGINT,stop)
    with (base/"controller.lock").open("a+") as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:return
        with Store() as store:
            from . import operating_store as operating
            for row in store.db.execute("SELECT record_id FROM op_record WHERE kind='workflow_task'").fetchall():
                if operating.raw(store,row[0])['state'] in {'running','cancel_requested'}:
                    operating.event(store,row[0],'interrupted',__import__('cecep_console.knowledge_core',fromlist=['Access']).Access(),'执行器','原控制器已退出，完成步骤与业务对象保留',error='执行中断，可明确创建重试')
            store.db.commit()
            for row in store.db.execute("SELECT object_id FROM ml_object WHERE kind='agent_business_task'").fetchall():
                if ml.state(store,row[0])["state"] in {"running","cancel_requested"}:
                    ml.event(store,row[0],"interrupted",error="原执行器已停止，已完成工具证据保留，可创建重试")
            ml.event(store,"agent-task-worker","ready",pid=os.getpid(),engine="LangGraph",threads=4);store.db.commit()
        heartbeat=0
        while not stopped:
            with Store() as store:
                if time.monotonic()-heartbeat>15:
                    ml.event(store,"agent-task-worker","ready",pid=os.getpid());store.db.commit();heartbeat=time.monotonic()
                queued=[r[0] for r in store.db.execute("SELECT object_id FROM ml_object WHERE kind='agent_business_task' ORDER BY rowid") if ml.state(store,r[0])["state"]=="queued"]
                operating_queued=[r[0] for r in store.db.execute("SELECT record_id FROM op_record WHERE kind='workflow_task' ORDER BY rowid") if operating.raw(store,r[0])['state']=='queued']
                if queued:execute(store,queued[0])
                elif operating_queued:
                    from .operating_tasks import execute as execute_operating
                    execute_operating(store,operating_queued[0])
            if not queued and not operating_queued:time.sleep(.5)


if __name__=="__main__":controller()
