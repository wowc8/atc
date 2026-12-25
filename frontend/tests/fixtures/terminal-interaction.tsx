// Actual shared hook + xterm; only transport is mocked by Playwright.
import React from "react";
import { createRoot } from "react-dom/client";
import { useTerminal } from "../../src/hooks/useTerminal";

declare global {
  interface Window {
    interactionTerminals: Record<string, ReturnType<typeof useTerminal>>;
  }
}
const api: Window["interactionTerminals"] = {};
window.interactionTerminals = api;
interface Props { role: string }
function Pane({ role }: Props) {
  // Snapshot arrives before Ace's first non-zero fit, after the other fits.
  const [sized, setSized] = React.useState(role !== "Ace");
  React.useEffect(() => {
    const timer = setTimeout(() => setSized(true), 250);
    return () => clearTimeout(timer);
  }, []);
  const terminal = useTerminal({ channel: `terminal:${role}` });
  api[role] = terminal;
  return <div id={role} ref={terminal.attachRef} style={{ width: "100%", height: sized ? 300 : 0, background: "#0d1117" }} />;
}
function App() {
  return <div style={{ display: "flex", gap: 12, marginTop: 20 }}>{["Tower", "Leader", "Ace"].map(role => <section key={role} style={{ width: "32%" }}><h2>{role}</h2><Pane role={role} /></section>)}</div>;
}
createRoot(document.getElementById("root")!).render(<App />);
