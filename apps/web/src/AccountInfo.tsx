import {Panel} from './components';
import type {Account} from './AuthGate';

export default function AccountInfo({account,close}:{account:Account;close:()=>void}){
 return <Panel title="账户信息" subtitle="以下信息来自当前登录会话。" action={<button type="button" onClick={close}>收起账户信息</button>}>
  <dl className="unified-source-facts">
   <div><dt>姓名 / 工作称呼</dt><dd>{account.display_name}</dd></div>
   <div><dt>用户ID（登录账号）</dt><dd>{account.username}</dd></div>
   <div><dt>账号类型</dt><dd>{account.role_name}</dd></div>
   <div><dt>企业身份核验</dt><dd>{account.enterprise_verified?'已核验':'尚未核验'}</dd></div>
  </dl>
  <p className="research-help">登录账号用于识别工作台用户；企业业务授权仍按具体业务范围核验。</p>
 </Panel>;
}
