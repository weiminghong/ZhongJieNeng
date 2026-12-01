import {UserRound,X,LogOut,Monitor,Contrast} from 'lucide-react';
import type {Account} from './AuthGate';

export default function AccountInfo({account,close,logout,theme,setTheme}:{account:Account;close:()=>void;logout?:()=>Promise<void>;theme:string;setTheme:(theme:'standard-light'|'high-contrast-light')=>void}){
 return <section className="account-panel-content" aria-labelledby="account-panel-title">
  <header><h2 id="account-panel-title">账户与偏好</h2><button type="button" aria-label="关闭账户信息" onClick={close}><X size={18}/></button></header>
  <div className="account-identity"><span className="account-identity-icon"><UserRound size={22}/></span><div><strong>{account.display_name}</strong><span>{account.role_name}</span></div></div>
  <dl className="account-facts"><div><dt>用户ID / 登录账号</dt><dd>{account.username}</dd></div><div><dt>企业身份核验</dt><dd>{account.enterprise_verified?'已核验':'尚未核验'}</dd></div></dl>
  <div className="account-display"><h3>显示方式</h3><div><button type="button" aria-pressed={theme==='standard-light'} onClick={()=>setTheme('standard-light')}><Monitor size={16}/>标准</button><button type="button" aria-pressed={theme==='high-contrast-light'} onClick={()=>setTheme('high-contrast-light')}><Contrast size={16}/>高对比</button></div></div>
  <p className="account-scope-note">企业业务权限按具体范围核验。</p>
  {logout&&<button type="button" className="account-logout" onClick={()=>void logout()}><LogOut size={16}/>退出登录</button>}
 </section>;
}
