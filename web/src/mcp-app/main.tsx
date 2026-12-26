import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { McpApp } from "./App";
import "./styles.css";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <McpApp />
  </StrictMode>,
);
