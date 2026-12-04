"""Business actions call the agent within the original operation flow."""
from fastapi import Request,HTTPException
from pydantic import BaseModel,ConfigDict,Field
from . import auth,energy_business_agent as service
from .knowledge_core import Access,access_from_request

class Command(BaseModel):
    model_config=ConfigDict(extra='forbid')
    key:str=Field(min_length=8,max_length=160)
    payload:dict

def attach(app,path,read_access,write_actor):
    prefix='/api/v1/energy/prediction-workflows'
    if any(getattr(r,'path','')==prefix for r in app.router.routes):return
    first=len(app.router.routes)
    def access(request):
        a=read_access(request)
        return a if isinstance(a,Access) else access_from_request(request)
    @app.post(prefix)
    def predict(b:Command,request:Request):
        auth.origin(request);a=access(request);actor=write_actor(request)
        try:return service.enqueue_prediction(path,b.payload,actor,b.key,a)
        except ValueError as exc:raise HTTPException(422,str(exc)) from None
    @app.get(prefix+'/{run_id}')
    def result(run_id:str,request:Request):
        a=access(request);return service.prediction_result(path,run_id,a.principal,a)
    @app.get('/api/v1/energy/reviews/{review_id}/analysis')
    def review(review_id:str,request:Request):
        a=access(request);return service.review_result(path,review_id,a.principal,a)
    @app.get('/api/v1/energy/model-services/receipts/{receipt_id}/analysis')
    def prediction_analysis(receipt_id:str,request:Request):
        a=access(request);return service.model_result_analysis(path,receipt_id,a.principal,a)
    added=app.router.routes[first:];del app.router.routes[first:]
    index=next((i for i,r in enumerate(app.router.routes) if ':path}' in getattr(r,'path','')),len(app.router.routes))
    app.router.routes[index:index]=added
