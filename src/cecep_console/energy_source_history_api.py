"""Authenticated, source-scoped GET only. No model/plan execution side effects."""
from fastapi import Request
from .energy_store import opened
from .energy_source_history import history


def attach(app,path,read_access):
    @app.get('/api/v1/energy/source-history')
    def source_history(request:Request,source_id:str,start:str|None=None,end:str|None=None):
        read_access(request,source_id)
        if set(request.query_params)-{'source_id','start','end'}:
            raise ValueError('历史查看只接受来源和日期范围，不接受模型、输出或任意观察截止')
        with opened(path) as c:return history(c,source_id,start,end)
