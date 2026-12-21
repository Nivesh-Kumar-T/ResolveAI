"use client";
import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { KeyRound, Menu, Moon, ShieldCheck, Sun, Waypoints, X } from "lucide-react";
import { Navigation } from "./navigation";
import { Button } from "./ui/button";

type Auth = { operator: string; reviewer: string; demo: string };
const blank = { operator: "", reviewer: "", demo: "" };
type Context = Auth & { readOnly: boolean; demoEnabled: boolean; setAuth: (value: Auth) => void; openCredentials: () => void };
const Dashboard = createContext<Context | null>(null);
export function useDashboard() {
  const value = useContext(Dashboard);
  if (!value) throw new Error("Dashboard provider missing");
  return value;
}

export function DashboardShell({ children, readOnly, demoEnabled }: { children: ReactNode; readOnly: boolean; demoEnabled: boolean }) {
  const [auth, setAuth] = useState<Auth>(blank);
  const [dark, setDark] = useState(false);
  const [menu, setMenu] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);
  const [draft, setDraft] = useState<Auth>(blank);
  useEffect(() => {
    const preference = localStorage.getItem("resolveai-theme") === "dark";
    setDark(preference); document.documentElement.dataset.theme = preference ? "dark" : "light";
  }, []);
  const toggle = () => {
    const next = !dark; setDark(next); document.documentElement.dataset.theme = next ? "dark" : "light";
    localStorage.setItem("resolveai-theme", next ? "dark" : "light");
  };
  function openCredentials() { setDraft(auth); dialog.current?.showModal(); }
  return <Dashboard.Provider value={{ ...auth, readOnly, demoEnabled, setAuth, openCredentials }}>
    <div className="app-shell">
      <aside className={"sidebar " + (menu ? "mobile-open" : "")}>
        <div className="brand">
          <span className="brand-mark"><Waypoints size={21} aria-hidden="true" /></span>
          <span><strong>ResolveAI</strong><small>Operations workspace</small></span>
          <button className="mobile-close" aria-label="Close navigation" onClick={() => setMenu(false)}><X size={20}/></button>
        </div>
        <Navigation demoEnabled={demoEnabled} onNavigate={() => setMenu(false)} />
        <div className="sidebar-footer"><ShieldCheck size={17}/><span>{readOnly ? "Read-only access" : "Operator workspace"}<small>Evidence-based investigations</small></span></div>
      </aside>
      {menu && <button aria-label="Close menu" className="mobile-overlay" onClick={() => setMenu(false)} />}
      <div className="workspace">
        <header className="topbar">
          <div className="flex items-center gap-3 min-w-0"><button className="mobile-menu icon-button" aria-label="Open navigation" aria-expanded={menu} onClick={() => setMenu(true)}><Menu size={21}/></button>
            <span className="workspace-label"><span className="live-dot"/>ResolveAI / {readOnly ? "Read-only" : "Operations"}</span></div>
          <div className="flex items-center gap-2">
            <button className="icon-button" aria-label={dark ? "Switch to light theme" : "Switch to dark theme"} onClick={toggle}>{dark ? <Sun size={19}/> : <Moon size={19}/>}</button>
            <Button variant="outline" aria-label="Credentials" onClick={openCredentials}><KeyRound size={15}/><span className="credential-label">Credentials</span></Button>
          </div>
        </header>
        <main id="content" className="content">{children}</main>
      </div>
    </div>
    <dialog ref={dialog} className="credential-dialog" aria-labelledby="credentials-title">
      <form onSubmit={e => { e.preventDefault(); setAuth(draft); dialog.current?.close(); }}>
        <div className="flex items-center justify-between"><h2 id="credentials-title" className="text-xl font-semibold">Session credentials</h2><button type="button" className="icon-button" aria-label="Close credentials" onClick={() => dialog.current?.close()}><X size={20}/></button></div>
        <p className="muted text-sm mt-2 mb-5">Tokens stay in this browser session's memory. Enter credentials configured in your local environment.</p>
        {([["operator", "Telemetry / knowledge token"], ["reviewer", "Human reviewer token"], ...(demoEnabled ? [["demo", "Local demo token"]] : [])] as [keyof Auth, string][]).map(([key,label]) =>
          <label key={key} className="field mb-3">{label}<input type="password" autoComplete="off" value={draft[key]} onChange={e => setDraft({...draft,[key]:e.target.value})} placeholder="Optional for unprotected reads" /></label>)}
        <div className="flex justify-end gap-2 mt-5"><Button variant="outline" onClick={() => { setDraft(blank); setAuth(blank); dialog.current?.close(); }}>Clear</Button><Button type="submit">Connect</Button></div>
      </form>
    </dialog>
  </Dashboard.Provider>;
}
