import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import "./styles/tokens.css";
import "./styles/tailwind-theme.css";
import "./styles/app.css";
import "./styles/moqing.css";
import "./styles/light-workspace.css";
createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
