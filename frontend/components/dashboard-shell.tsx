"use client";
import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { KeyRound, Menu, Moon, ShieldCheck, Sun, Waypoints, X } from "lucide-react";
import { Navigation } from "./navigation";
import { Button } from "./ui/button";
import { json, post, SESSION_CREDENTIAL } from "@/lib/client";

type Auth = { operator: string; reviewer: string; demo: string };
const blank = { operator: "", reviewer: "", demo: "" };
type Context = Auth & { readOnly: boolean; demoEnabled: boolean; setAuth: (value: Auth) => void; openCredentials: () => void };
const Dashboard = createContext<Context | null>(null);
export function useDashboard() {
  const value = useContext(Dashboard);
  if (!value) throw new Error("Dashboard provider missing");
  return value;
}

type Principal = { username: string; role: "viewer" | "operator" | "reviewer" | "admin" };

export function DashboardShell({ children, readOnly, demoEnabled, strictAuth }: { children: ReactNode; readOnly: boolean; demoEnabled: boolean; strictAuth: boolean }) {
  const [auth, setAuth] = useState<Auth>(blank);
  const [dark, setDark] = useState(false);
  const [menu, setMenu] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);
  const [draft, setDraft] = useState<Auth>(blank);
  const [principal, setPrincipal] = useState<Principal | null>(null);
  const [username,setUsername] = useState("");
  const [password,setPassword] = useState("");
  const [authError,setAuthError] = useState("");
  const [authBusy,setAuthBusy] = useState(false);
  function connectSession(user: Principal, demo = "") {
    setPrincipal(user);
    setAuth({operator:SESSION_CREDENTIAL, reviewer:user.role === "reviewer" || user.role === "admin" ? SESSION_CREDENTIAL : "", demo});
  }
  useEffect(()=>{
    if (!strictAuth) return;
    let active = true;
    json<Principal>("auth/me").then(user=>{if(active)connectSession(user);}).catch(()=>{
      if(active){sessionStorage.removeItem("resolveai-chat");dialog.current?.showModal();}
    });
    return ()=>{active=false;};
  },[strictAuth]);
  async function signIn() {
    setAuthBusy(true);setAuthError("");
    try {
      const user=await json<Principal>("auth/login","",post({username,password}));
      sessionStorage.removeItem("resolveai-chat");connectSession(user,draft.demo);dialog.current?.close();
    } catch(error) {setAuthError(error instanceof Error?error.message:"Sign-in failed.");}
    finally {setAuthBusy(false);setPassword("");}
  }
  async function signOut() {
    setAuthBusy(true);setAuthError("");
    try {await json("auth/logout","",post({}));sessionStorage.removeItem("resolveai-chat");setPrincipal(null);setAuth(blank);setDraft(blank);}
    catch(error){setAuthError(error instanceof Error?error.message:"Sign-out failed.");}
    finally {setAuthBusy(false);}
  }
  useEffect(() => {
    const preference = localStorage.getItem("resolveai-theme") === "dark";
    setDark(preference); document.documentElement.dataset.theme = preference ? "dark" : "light";
  }, []);
  const toggle = () => {
    const next = !dark; setDark(next); document.documentElement.dataset.theme = next ? "dark" : "light";
    localStorage.setItem("resolveai-theme", next ? "dark" : "light");
  };
  function openCredentials() { setDraft(auth); dialog.current?.showModal(); }
  const effectiveReadOnly = readOnly || principal?.role === "viewer";
  return <Dashboard.Provider value={{ ...auth, readOnly: effectiveReadOnly, demoEnabled, setAuth, openCredentials }}>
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
            <Button variant="outline" aria-label="Credentials" onClick={openCredentials}><KeyRound size={15}/><span className="credential-label">{strictAuth?principal?.username??"Sign in":"Credentials"}</span></Button>
          </div>
        </header>
        <main id="content" className="content" key={strictAuth?principal?.username??"signed-out":"local"}>{strictAuth&&!principal?<div className="panel p-6 max-w-md"><h1 className="text-xl font-semibold">Sign in to ResolveAI</h1><p className="muted text-sm mt-2 mb-4">Use your assigned operator account to access the workspace.</p><Button onClick={openCredentials}>Sign in</Button></div>:children}</main>
      </div>
    </div>
    <dialog ref={dialog} className="credential-dialog" aria-labelledby="credentials-title">
      <form onSubmit={e => { e.preventDefault(); if(strictAuth){if(principal){setAuth({...auth,demo:draft.demo});dialog.current?.close();}else void signIn();}else {setAuth(draft);dialog.current?.close();} }}>
        <div className="flex items-center justify-between"><h2 id="credentials-title" className="text-xl font-semibold">Session credentials</h2><button type="button" className="icon-button" aria-label="Close credentials" onClick={() => dialog.current?.close()}><X size={20}/></button></div>
        {strictAuth?<>{principal?<p className="muted text-sm mt-2 mb-5">Signed in as {principal.username} ({principal.role}).</p>:<><p className="muted text-sm mt-2 mb-5">Your session is protected by a server-managed cookie.</p><label className="field mb-3">Username<input autoComplete="username" required value={username} onChange={e=>setUsername(e.target.value)}/></label><label className="field mb-3">Password<input type="password" autoComplete="current-password" required value={password} onChange={e=>setPassword(e.target.value)} minLength={12}/></label></>}{authError&&<p role="alert" className="text-sm text-red-500">{authError}</p>}</>:<p className="muted text-sm mt-2 mb-5">Tokens stay in this browser session's memory. Enter credentials configured in your local environment.</p>}
        {([...(strictAuth?[]:[["operator", "Telemetry / knowledge token"], ["reviewer", "Human reviewer token"]]), ...(demoEnabled ? [["demo", "Local demo token"]] : [])] as [keyof Auth, string][]).map(([key,label]) =>
          <label key={key} className="field mb-3">{label}<input type="password" autoComplete="off" value={draft[key]} onChange={e => setDraft({...draft,[key]:e.target.value})} placeholder="Optional for unprotected reads" /></label>)}
        <div className="flex justify-end gap-2 mt-5">{strictAuth? <>{principal&&<Button type="button" variant="outline" disabled={authBusy} onClick={()=>void signOut()}>Sign out</Button>}</>:<Button variant="outline" type="button" onClick={() => { setDraft(blank); setAuth(blank); dialog.current?.close(); }}>Clear</Button>}<Button type="submit" disabled={authBusy}>{strictAuth?principal?"Save":"Sign in":"Connect"}</Button></div>
      </form>
    </dialog>
  </Dashboard.Provider>;
}
