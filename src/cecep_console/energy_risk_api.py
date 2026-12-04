"""Read-only risk routes using the application's existing authentication guard."""
import json
from pathlib import Path

from fastapi import Request

from .energy_risk import context_report
from .energy_store import opened


def attach(app, path: Path, read_access):
    if any(getattr(route, "path", None) == "/api/v1/energy/risk" for route in app.router.routes):
        return
    first=len(app.router.routes)

    @app.get("/api/v1/energy/risk")
    def risk(request: Request, source_id: str, day: str, cutoff: str, mode: str = "reconstruction", bundle_id: str | None = None):
        read_access(request)
        with opened(path) as c:
            if bundle_id:
                from .energy_context import checked_context
                ctx=checked_context(c,dict(source_id=source_id,day=day,cutoff=cutoff,mode=mode,bundle_id=bundle_id))
                return context_report(c,source_id,day,cutoff,mode,run_ids={x['key']:x['run_id'] for x in ctx['coverage']})
            return context_report(c, source_id, day, cutoff, mode)

    @app.get('/api/v1/energy/forecast-warnings')
    def forecast_warnings(request:Request,source_id:str,day:str,cutoff:str,purpose:str,mode:str='reconstruction',bundle_id:str|None=None):
        read_access(request)
        if purpose not in ('day_ahead','intraday'):
            raise ValueError('请选择日前量价或日内修订用途')
        from .energy_forecast_risk import report
        with opened(path) as c:
            from .energy_context import checked_context
            ctx=checked_context(c,dict(source_id=source_id,day=day,cutoff=cutoff,mode=mode,**({'bundle_id':bundle_id} if bundle_id else {})))
            if ctx.get('simulation'):
                from .energy_simulation_risk import report
                row=c.execute("SELECT detail FROM energy_action WHERE kind='simulation_risk_assessed_v1' AND object_id=? AND json_extract(detail,'$.report.purpose')=? ORDER BY id DESC LIMIT 1",(ctx['simulation']['id'],purpose)).fetchone()
                prior=json.loads(row['detail']) if row else None
                result=prior['report'] if prior and prior.get('bundle_id')==ctx.get('bundle_id') else report(ctx,purpose,prior['report'] if prior else None)
                return {**result,'context_key':ctx['context_key']}
            return {**{key:ctx[key] for key in ('source_id','day','cutoff','mode','context_key')},
                    'purpose':purpose,'record_kind':'history','active':False,'warnings':[],
                    'automatic_actions':[],'new_inference':False,
                    'notice':'历史预测与实绩供记录回看，不作为本轮仿真的当前风险提醒。'}

    # Applications may already contain retired-API and SPA fallbacks. The new
    # concrete endpoint must precede those fallbacks even when attached late.
    added=app.router.routes[first:];del app.router.routes[first:]
    index = next((i for i, existing in enumerate(app.router.routes)
                  if ":path}" in getattr(existing, "path", "")), len(app.router.routes))
    app.router.routes[index:index]=added
    from .energy_online_api import attach as attach_online
    attach_online(app,path,read_access)
