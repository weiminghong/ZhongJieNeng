"""Authenticated access to the shared, public-data-only January simulation."""
from fastapi import APIRouter,Request
from pydantic import BaseModel,Field,ConfigDict
from typing import Literal
from . import live_prediction as live

router=APIRouter(prefix='/live',tags=['january-continuous-prediction'])
from .live_business_api import router as business_router
router.include_router(business_router)

def access(request,write=False):
    from .replay_api import identity
    return identity(request,write)

@router.get('/context')
def context(request:Request,task_id:str|None=None,tick_id:str|None=None):
    access(request)
    return live.context(task_id,tick_id)

@router.get('/inputs')
def inputs(request:Request,tick_id:str,task_id:str,slot:int):
    access(request)
    return live.inputs(tick_id,task_id,slot)

class Control(BaseModel):
    model_config=ConfigDict(extra='forbid')
    action:Literal['pause','resume']
    reason:str=Field(min_length=1,max_length=1000)

@router.post('/control')
def control(b:Control,request:Request):
    actor,_=access(request,True)
    return live.control(b.action,b.reason,actor)
