import Workbench from "./Workbench";
import AuthGate from './AuthGate';
export default function App() {
  return <AuthGate>{(account,logout)=><Workbench account={account} logout={logout}/>}</AuthGate>;
}
