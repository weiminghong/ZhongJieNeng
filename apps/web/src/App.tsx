import EnergyWorkspace from "./EnergyWorkspace";
import AuthGate from './AuthGate';
export default function App() {
  return <AuthGate>{(account,logout)=><EnergyWorkspace account={account} logout={logout}/>}</AuthGate>;
}
