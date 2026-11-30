"""Local workbench accounts. They do not establish enterprise identity or approval."""
from datetime import datetime,timedelta,timezone
import hashlib,hmac,json,os,secrets,sqlite3
from uuid import uuid4
from urllib.parse import urlsplit
from fastapi import APIRouter,Request,Response,HTTPException,Depends
from pydantic import BaseModel,ConfigDict,Field,SecretStr,model_validator
from .storage import Store,instant
from .serving import now
from .learning_api import store_dep

router=APIRouter(prefix='/api/v1/auth',tags=['local-account'])
COOKIE='cecep_session'
def required():return os.environ.get('CECEP_AUTH_REQUIRED','0')=='1'
def sha(value):return hashlib.sha256(value.encode()).hexdigest()
def password_hash(password,salt=None):
    salt=salt or secrets.token_hex(16)
    value=hashlib.scrypt(password.encode(),salt=bytes.fromhex(salt),n=16384,r=8,p=1,dklen=32).hex()
    return 'scrypt$'+salt+'$'+value
def matches(password,stored):
    try:return hmac.compare_digest(password_hash(password,stored.split('$')[1]),stored)
    except (ValueError,IndexError):return False
def origin(request):
    if request.headers.get('origin') and urlsplit(request.headers['origin']).netloc!=request.headers.get('host'):raise HTTPException(403,'请从本站登录页面操作')
def event(store,kind,username,request,uid=None):
    store.db.execute('INSERT INTO auth_event VALUES(?,?,?,?,?,?)',(uuid4().hex,uid,kind,sha(username),sha(request.client.host if request.client else 'local'),now()))
def limited(store,kind,username,request):
    cutoff=instant(datetime.now(timezone.utc)-timedelta(minutes=10));client=sha(request.client.host if request.client else 'local')
    n=store.db.execute('SELECT count(*) FROM auth_event WHERE kind=? AND created_at>=? AND (subject_hash=? OR client_hash=?)',(kind,cutoff,sha(username),client)).fetchone()[0]
    if n>=10:raise HTTPException(429,'尝试次数较多，请十分钟后再试')
def public_user(row):return dict(username=row['username'],display_name=row['display_name'],enterprise_verified=False,role_name='内网工作台账号')
def session(store,token):
    if not token:return None
    row=store.db.execute('SELECT a.*,s.expires_at FROM auth_session s JOIN auth_account a USING(user_id) WHERE s.token_hash=? AND s.revoked=0 AND s.expires_at>? AND a.active=1',(sha(token),now())).fetchone()
    return dict(row) if row else None
def issue(store,row,response,request):
    token=secrets.token_urlsafe(32);expires=instant(datetime.now(timezone.utc)+timedelta(hours=8))
    store.db.execute('INSERT INTO auth_session VALUES(?,?,?,?,0)',(sha(token),row['user_id'],now(),expires))
    response.set_cookie(COOKIE,token,max_age=8*3600,httponly=True,samesite='strict',secure=request.url.scheme=='https',path='/')
    response.headers['Cache-Control']='no-store'

class Login(BaseModel):
    model_config=ConfigDict(extra='forbid')
    username:str=Field(min_length=3,max_length=64,pattern=r'^[A-Za-z0-9_.@-]+$')
    password:SecretStr=Field(min_length=1,max_length=128)
class Register(Login):
    display_name:str=Field(min_length=1,max_length=80)
    confirm_password:SecretStr=Field(min_length=10,max_length=128)
    @model_validator(mode='after')
    def validate_password(self):
        if not self.display_name.strip() or len(self.password.get_secret_value())<10:raise ValueError('请填写姓名并设置至少10位密码')
        if self.password.get_secret_value()!=self.confirm_password.get_secret_value():raise ValueError('两次密码不一致')
        return self

@router.get('/session')
def get_session(request:Request,response:Response,store:Store=Depends(store_dep)):
    response.headers['Cache-Control']='no-store';row=session(store,request.cookies.get(COOKIE))
    return dict(authenticated=bool(row),required=required(),user=public_user(row) if row else None,notice='本地账号用于工作台登录与操作留痕，不代表企业实名认证或正式业务授权。')

@router.post('/register')
def register(b:Register,request:Request,response:Response,store:Store=Depends(store_dep)):
    origin(request);name=b.username.lower()
    store.db.execute('BEGIN IMMEDIATE')
    try:
        limited(store,'register',name,request)
        if store.db.execute('SELECT 1 FROM auth_account WHERE username=?',(name,)).fetchone():raise HTTPException(409,'该账号不能重复注册，请更换账号或直接登录')
        encoded=password_hash(b.password.get_secret_value())
        uid=uuid4().hex;store.db.execute('INSERT INTO auth_account VALUES(?,?,?,?,1,?)',(uid,name,b.display_name.strip(),encoded,now()))
        row=dict(user_id=uid,username=name,display_name=b.display_name.strip());event(store,'register',name,request,uid);issue(store,row,response,request);store.db.commit()
        return dict(authenticated=True,user=public_user(row))
    except Exception:store.db.rollback();raise

@router.post('/login')
def login(b:Login,request:Request,response:Response,store:Store=Depends(store_dep)):
    origin(request);name=b.username.lower();store.db.execute('BEGIN IMMEDIATE')
    try:
        limited(store,'failed_login',name,request)
        row=store.db.execute('SELECT * FROM auth_account WHERE username=? AND active=1',(name,)).fetchone()
        valid=matches(b.password.get_secret_value(),row['password_hash'] if row else 'scrypt$'+'00'*16+'$'+'00'*32)
        if not row or not valid:
            event(store,'failed_login',name,request);store.db.commit();raise HTTPException(401,'账号或密码不正确')
        event(store,'login',name,request,row['user_id']);issue(store,row,response,request);store.db.commit();return dict(authenticated=True,user=public_user(row))
    except Exception:store.db.rollback();raise

@router.post('/logout')
def logout(request:Request,response:Response,store:Store=Depends(store_dep)):
    origin(request);token=request.cookies.get(COOKIE);row=session(store,token)
    with store.db:
        if row:store.db.execute('UPDATE auth_session SET revoked=1 WHERE token_hash=?',(sha(token),));event(store,'logout',row['username'],request,row['user_id'])
    response.delete_cookie(COOKIE,path='/');response.headers['Cache-Control']='no-store';return dict(authenticated=False)

async def gate(request,call_next):
    path=request.url.path
    row=None
    if request.cookies.get(COOKIE):
      with Store(readonly=True,check_same_thread=False) as store:
        # A missing migration is a real setup failure, not an anonymous session.
        exists=store.db.execute("SELECT 1 FROM sqlite_master WHERE name='auth_account'").fetchone()
        row=session(store,request.cookies.get(COOKIE)) if exists else None
    request.state.local_user={k:row[k] for k in ('user_id','username','display_name')} if row else None
    if required() and path.startswith('/api/') and path!='/api/health' and not path.startswith('/api/v1/auth/'):
        machine=False
        if os.environ.get('CECEP_KNOWLEDGE_ACCESS_JSON') and request.headers.get('x-knowledge-token'):
            from .knowledge_core import access_from_request
            machine=access_from_request(request).principal!='anonymous'
        if not row and not machine:
            from fastapi.responses import JSONResponse
            return JSONResponse({'error':'请先登录工作台'},status_code=401,headers={'Cache-Control':'no-store'})
    return await call_next(request)

def access(principal):
    from .knowledge_core import Access
    with Store(readonly=True) as s:row=s.db.execute('SELECT active FROM auth_account WHERE user_id=?',(principal.removeprefix('local:'),)).fetchone()
    if not row or not row['active']:raise PermissionError('账号已停用，任务不能继续执行')
    if os.environ.get('CECEP_KNOWLEDGE_ACCESS_JSON'):
        return Access(principal=principal,roles=('reader',),visibilities=('public',),scopes=('*',),environments=('research',),verified=False)
    return Access(principal=principal,verified=False)
