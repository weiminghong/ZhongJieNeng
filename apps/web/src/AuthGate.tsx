import {useEffect,useRef,useState,type FormEvent,type ReactNode} from 'react';
import {Sunrise,Eye,EyeOff} from 'lucide-react';
import {request} from './api';
import './styles/auth.css';
export type Account={username:string;display_name:string;enterprise_verified:boolean;role_name:string};
function clearChoices(){for(const key of Object.keys(sessionStorage))if(key.startsWith('cecep-'))sessionStorage.removeItem(key);localStorage.removeItem('cecep-research-actor');}
export default function AuthGate({children}:{children:(user:Account,logout:()=>Promise<void>)=>ReactNode}){
 const [user,setUser]=useState<Account|null>(null),[checking,setChecking]=useState(true),[mode,setMode]=useState<'login'|'register'>(location.pathname==='/register'?'register':'login');
 const [username,setUsername]=useState(''),[name,setName]=useState(''),[password,setPassword]=useState(''),[confirm,setConfirm]=useState(''),[visible,setVisible]=useState(false),[busy,setBusy]=useState(false),[error,setError]=useState('');const submitting=useRef(false),accountInput=useRef<HTMLInputElement>(null);
 async function check(){setChecking(true);setError('');try{const r=await request<{authenticated:boolean;user:Account|null}>('/api/v1/auth/session');setUser(r.authenticated?r.user:null);}catch(e){setError((e as Error).message);}finally{setChecking(false);}}
 useEffect(()=>{void check();const expired=()=>{clearChoices();setUser(null);setPassword('');setConfirm('');setError('登录已失效，请重新登录。');};window.addEventListener('cecep-session-expired',expired);return()=>window.removeEventListener('cecep-session-expired',expired);},[]);
 function switchMode(next:'login'|'register'){setMode(next);setError('');setPassword('');setConfirm('');setVisible(false);accountInput.current?.focus();}
 async function submit(e:FormEvent){e.preventDefault();if(submitting.current)return;setError('');if(mode==='register'&&password!==confirm){setError('两次密码不一致，请重新核对');return;}submitting.current=true;setBusy(true);try{const r=await request<{user:Account}>('/api/v1/auth/'+mode,{username:username.trim().toLowerCase(),password,...(mode==='register'?{display_name:name.trim(),confirm_password:confirm}:{})});clearChoices();setUser(r.user);setPassword('');setConfirm('');if(['/login','/register'].includes(location.pathname))history.replaceState(null,'','/?tab=raw');}catch(e){setError((e as Error).message);}finally{submitting.current=false;setBusy(false);}}
 async function logout(){if(submitting.current)return;submitting.current=true;try{await request('/api/v1/auth/logout',{});clearChoices();setUser(null);setPassword('');setConfirm('');setMode('login');history.replaceState(null,'','/login');}catch(e){setError((e as Error).message);}finally{submitting.current=false;}}
 if(user)return <>{error&&<p className="state error" role="alert">{error}</p>}{children(user,logout)}</>;
 return <main className="cecep-auth-page" data-theme="situational-light">
  <div className="cecep-auth-shell">
   <div className="cecep-auth-brand">
    <div className="cecep-auth-brand-top"><Sunrise size={34} strokeWidth={1.55}/><strong>中节能</strong><span>光伏交易工作台</span></div>
   </div>
   <section className="cecep-auth-form-panel" aria-labelledby="cecep-auth-form-title">
    <div className="cecep-auth-form-inner">
     <Sunrise size={38} strokeWidth={1.6} className="cecep-auth-mark"/>
     <h1 id="cecep-auth-form-title">{checking?'正在确认登录状态':mode==='login'?'登录工作台':'注册账号'}</h1>
     {checking?<p role="status">正在检查会话…</p>:<>
      <form onSubmit={submit} aria-label={mode==='login'?'登录表单':'注册表单'}><label>账号<input ref={accountInput} aria-label="账号" autoComplete="username" value={username} onChange={e=>setUsername(e.target.value)} title="字母、数字或工作邮箱" required minLength={3} maxLength={64} pattern="[A-Za-z0-9_.@\-]+" disabled={busy}/></label>{mode==='register'&&<label>姓名或工作称呼<input aria-label="姓名或工作称呼" value={name} onChange={e=>setName(e.target.value)} autoComplete="name" maxLength={80} required disabled={busy}/></label>}<label>密码<span className="cecep-auth-password"><input aria-label="密码" autoComplete={mode==='login'?'current-password':'new-password'} type={visible?'text':'password'} value={password} onChange={e=>setPassword(e.target.value)} required minLength={mode==='register'?10:1} maxLength={128} placeholder={mode==='register'?'至少10位，请使用独立密码':''} disabled={busy}/><button type="button" aria-label={visible?'隐藏密码':'显示密码'} onClick={()=>setVisible(v=>!v)}>{visible?<EyeOff size={18}/>:<Eye size={18}/>}</button></span></label>{mode==='register'&&<label>确认密码<input aria-label="确认密码" autoComplete="new-password" type={visible?'text':'password'} value={confirm} onChange={e=>setConfirm(e.target.value)} required minLength={10} maxLength={128} disabled={busy}/></label>}{error&&<p className="cecep-auth-error" role="alert">{error}</p>}<button className="cecep-auth-submit" type="submit" disabled={busy}>{busy?'正在处理…':mode==='login'?'登录':'提交注册'}</button></form>
      <nav className="cecep-auth-switch" aria-label="账号操作"><button type="button" disabled={busy} onClick={()=>switchMode(mode==='login'?'register':'login')}>{mode==='login'?'注册账号':'返回登录'}</button></nav>
      {error&&<button type="button" className="cecep-auth-retry" onClick={()=>void check()}>重新检查登录状态</button>}
     </>}
    </div>
   </section>
  </div>
 </main>;
}
