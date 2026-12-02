import {createRoot} from 'react-dom/client';
import AuthGate from './AuthGate';
import ReplayWorkbench from './ReplayWorkbench';
import './styles/tokens.css';
import './styles/app.css';
import './styles/workbench-layout.css';
createRoot(document.getElementById('root')!).render(<AuthGate>{()=> <ReplayWorkbench/>}</AuthGate>);
