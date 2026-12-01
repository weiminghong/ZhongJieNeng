"""Make the old synthetic fixture explicit; product API defaults stay production."""
from urllib.parse import urlsplit
import httpx
from fastapi.testclient import TestClient

class DemoTestClient(TestClient):
 def request(self,method,url,**kwargs):
  params=httpx.QueryParams(kwargs.get('params') or {})
  kwargs['params']=httpx.QueryParams({'source_mode':'synthetic'}).merge(httpx.QueryParams(urlsplit(str(url)).query)).merge(params)
  path=urlsplit(str(url)).path
  if path in {'/api/v1/agent/query','/api/v1/models/predict','/api/v1/agent/proactive/run','/api/v1/workbench/trading/recalculate','/api/v1/workbench/trading/sandbox'} and isinstance(kwargs.get('json'),dict):
   kwargs['json']={'source_mode':'synthetic',**kwargs['json']}
  return super().request(method,url,**kwargs)
