import "@fontsource-variable/schibsted-grotesk/index.css";
import "@fontsource/dm-mono/400.css";
import "@fontsource/dm-mono/500.css";
import "./styles/tokens.css";
import "./styles/base.css";
import "./styles/app.css";

import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import { App } from "./app/App";
import { applyStoredTheme } from "./app/theme";

applyStoredTheme();

const root = document.getElementById("root");
if (!root) {
  throw new Error("The page has no root element.");
}

createRoot(root).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
