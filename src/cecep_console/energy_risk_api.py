"""Read-only risk routes using the application's existing authentication guard."""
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
        from .energy_forecast_risk import report
        with opened(path) as c:
            return report(c,source_id,day,cutoff,mode,purpose,bundle_id)

    # Applications may already contain retired-API and SPA fallbacks. The new
    # concrete endpoint must precede those fallbacks even when attached late.
    added=app.router.routes[first:];del app.router.routes[first:]
    index = next((i for i, existing in enumerate(app.router.routes)
                  if ":path}" in getattr(existing, "path", "")), len(app.router.routes))
    app.router.routes[index:index]=added
