import React, { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { Activity, ArrowUpRight, BarChart3, BriefcaseBusiness, Building2, CalendarDays, CheckCircle2, ChevronDown, ChevronLeft, ChevronRight, ClipboardList, FileSignature, FileText, Handshake, LayoutDashboard, LogOut, Menu, Moon, Plus, Search, ShieldCheck, Sun, Users, X } from "lucide-react";
import { api, dateLabel, initials, modules, query } from "./workspace";
import { Dashboard } from "./dashboard";
import { Records, RecordDialog, Auxiliary } from "./records";
import { Matching } from "./matching";
import "./styles.css";

const icons = { overview: LayoutDashboard, requisitions: BriefcaseBusiness, candidates: Users, matching: Search, interviews: CalendarDays, offers: FileSignature, placements: CheckCircle2, clients: Building2, projects: ClipboardList, agencies: Handshake, resources: Users, templates: FileText, reports: BarChart3, audit: Activity, users: ShieldCheck };
const groups = [["Workspace", ["overview", "requisitions", "candidates", "matching", "interviews", "offers", "placements"]], ["Operations", ["projects", "clients", "agencies", "resources", "templates"]], ["Administration", ["reports", "audit", "users"]]];
const names = { overview: "Overview", matching: "Talent matching", reports: "Reporting", audit: "Audit log", users: "User access" };
const label = (key) => names[key] || modules[key]?.name;
const demo = { email: "maya@demo.example", password: "TA-Platform-demo-2026!" };

const themeKey = "ta-platform-theme";

function getInitialTheme() {
  try {
    const saved = localStorage.getItem(themeKey);
    if (saved === "light" || saved === "dark") return saved;
  } catch {
    // Theme switching still works when storage is unavailable.
  }
  return "dark";
}

function applyTheme(theme) {
  document.documentElement.dataset.theme = theme;
  document.querySelector('meta[name="theme-color"]').content = theme === "dark" ? "#171b19" : "#f8f9f8";
}

const initialTheme = getInitialTheme();
applyTheme(initialTheme);

function ThemeToggle({ theme, onToggle }) {
  const next = theme === "dark" ? "light" : "dark";
  const label = "Switch to " + next + " theme";
  const Icon = theme === "dark" ? Sun : Moon;
  return <button type="button" className="icon-button theme-toggle" aria-label={label} title={label} onClick={onToggle}>
    <Icon aria-hidden="true" size={18} strokeWidth={1.7} />
  </button>;
}

function Brand() {
  return <div className="brand"><span className="brand-mark" aria-hidden="true"><LayoutDashboard size={20} /></span><strong>TA Platform</strong></div>;
}

function Login({ config, onLogin, initialError, theme, onToggleTheme }) {
  const [error, setError] = useState(initialError);
  const [pending, setPending] = useState(false);
  async function submit(credentials) {
    setPending(true); setError("");
    try { await onLogin(credentials); } catch (error) { setError(error.message); } finally { setPending(false); }
  }
  return <main className="login"><div className="login-theme"><ThemeToggle theme={theme} onToggle={onToggleTheme} /></div><div className="login-brand"><Brand /></div><section className="login-panel">
    <h1>Sign in to your workspace</h1>
    {error && <p className="error" role="alert">{error}</p>}
    {config?.entra && <a className="button primary block" href="/api/ta/auth/entra">Sign in with Microsoft</a>}
    <form onSubmit={event => { event.preventDefault(); submit(Object.fromEntries(new FormData(event.currentTarget))); }}>
      <label>Email<input type="email" name="email" autoComplete="username" required /></label>
      <label>Password<input type="password" name="password" autoComplete="current-password" required /></label>
      <button className="primary block" disabled={pending}>Sign in</button>
    </form>
    {config?.demo && <button className="secondary block" disabled={pending} onClick={() => submit(demo)}>Open demo workspace</button>}
  </section></main>;
}

function App() {
  const [theme, setTheme] = useState(initialTheme);
  const [user, setUser] = useState(null);
  const [access, setAccess] = useState(null);
  const [config, setConfig] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [page, setPage] = useState(() => location.hash.slice(1) || "overview");
  const [navOpen, setNavOpen] = useState(false);
  const [accountOpen, setAccountOpen] = useState(false);
  const [dialog, setDialog] = useState(null);
  const [revision, setRevision] = useState(0);
  const [toast, setToast] = useState("");
  const [search, setSearch] = useState(null);
  function toggleTheme() {
    const next = theme === "dark" ? "light" : "dark";
    applyTheme(next);
    setTheme(next);
    try {
      localStorage.setItem(themeKey, next);
    } catch {
      // Keep the current theme for this visit.
    }
  }
  async function connect(actor) {
    const permissions = await api("/access");
    setAccess(permissions); setUser(actor);
  }
  async function signIn(credentials) { await connect(await api("/login", { method: "POST", body: JSON.stringify(credentials) })); }
  useEffect(() => {
    async function boot() {
      try {
        const settings = await api("/config"); setConfig(settings);
        try { await connect(await api("/me")); }
        catch (error) {
          if (error.status !== 401) throw error;
          if (settings.demo && !sessionStorage.getItem("ta_platform_signed_out")) await signIn(demo);
        }
      } catch (error) { setError(error.message); } finally { setLoading(false); }
    }
    boot();
  }, []);
  useEffect(() => {
    const sync = () => { setPage(location.hash.slice(1) || "overview"); setDialog(null); setNavOpen(false); };
    window.addEventListener("hashchange", sync);
    return () => window.removeEventListener("hashchange", sync);
  }, []);
  useEffect(() => {
    if (!toast) return;
    const timer = setTimeout(() => setToast(""), 3500);
    return () => clearTimeout(timer);
  }, [toast]);
  function navigate(target) { location.hash = target; setNavOpen(false); }
  async function logout() {
    try {
      await api("/logout", { method: "POST" });
      sessionStorage.setItem("ta_platform_signed_out", "1");
      setUser(null); setAccountOpen(false); setDialog(null); navigate("overview");
    } catch (error) { setToast(error.message); }
  }
  if (loading) return <main className="loading-screen" role="status">Opening your workspace…</main>;
  if (!user) return <Login config={config} initialError={error} onLogin={signIn} theme={theme} onToggleTheme={toggleTheme} />;
  const available = new Set(["overview", ...access.view, ...(access.matching ? ["matching"] : []), ...(access.reporting ? ["reports"] : []), ...(access.audit ? ["audit"] : []), ...(user.role === "Admin" ? ["users"] : [])]);
  const current = available.has(page) ? page : "overview";
  const agency = user.role === "Agency";
  const canSearch = access.view.includes("candidates") || access.view.includes("requisitions");
  const open = (kind, record, parent) => setDialog({ kind, record, parent });
  const saved = (message) => { setRevision(revision => revision + 1); setToast(message); };
  return <div className="app-shell">
    {navOpen && <button className="nav-scrim" aria-label="Close navigation" onClick={() => setNavOpen(false)} />}
    <aside className={navOpen ? "sidebar expanded" : "sidebar"}><Brand />
      <nav aria-label="Workspace">
        {groups.map(([group, items]) => items.some(item => available.has(item)) && <div className="nav-section" key={group}>
          <p>{group}</p>{items.filter(item => available.has(item)).map(item => {
            const Icon = icons[item];
            return <a key={item} href={"#" + item} className={current === item ? "nav-link selected" : "nav-link"} aria-current={current === item ? "page" : undefined}><Icon size={16} strokeWidth={1.6} />{agency ? "My submissions" : label(item)}</a>;
          })}
        </div>)}
      </nav>
      <div className="sidebar-foot"><span className="workspace-symbol"><Building2 size={15} /></span><strong>{config?.demo ? "Demo workspace" : "Workspace"}</strong></div>
    </aside>
    <div className="workspace">
      <header className="topbar">
        <div className="breadcrumbs"><button className="icon-button mobile-toggle" aria-label="Open navigation" onClick={() => setNavOpen(true)}><Menu size={22} /></button><span>Workspace</span><ChevronRight size={14} /><strong>{agency ? "My submissions" : label(current)}</strong></div>
        <div className="top-actions">
          {canSearch && <button className="header-search" aria-label="Find a record" onClick={() => setSearch("")}><Search size={17} /><span>Find a record</span></button>}
          <ThemeToggle theme={theme} onToggle={toggleTheme} />
          <div className="account"><button className="account-button" onClick={() => setAccountOpen(!accountOpen)} aria-expanded={accountOpen}><span className="avatar">{initials(user.name)}</span><span className="account-name"><strong>{user.name}</strong><small>{user.role}</small></span><ChevronDown size={15} /></button>
            {accountOpen && <div className="account-menu"><small>{user.email}</small><button className="secondary" onClick={logout}><LogOut size={16} /> Sign out</button></div>}</div>
        </div>
      </header>
      <main className="main-content">
        {agency ? <Auxiliary page="agency" access={access} revision={revision} /> : current === "overview" || current === "reports" ?
          <Dashboard page={current} access={access} revision={revision} onOpen={open} onNavigate={navigate} /> :
          current === "matching" ? <Matching access={access} /> : modules[current] ? <Records key={current} kind={current} access={access} revision={revision} onOpen={open} /> :
          <Auxiliary key={current} page={current} access={access} revision={revision} onSaved={saved} />}
      </main>
    </div>
    {dialog && <RecordDialog key={dialog.kind + (dialog.record?.id || "new")} {...dialog} access={access} onClose={() => setDialog(null)} onOpen={open} onSaved={saved} />}
    {search !== null && <SearchDialog value={search} onChange={setSearch} access={access} onClose={() => setSearch(null)} onOpen={(...args) => { setSearch(null); open(...args); }} />}
    {toast && <div role="status" className="toast">{toast}</div>}
  </div>;
}

function SearchDialog({ value, onChange, onClose, onOpen, access }) {
  const [results, setResults] = useState([]);
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    if (value.trim().length < 2) { setResults([]); setError(""); return; }
    const timer = setTimeout(async () => {
      try {
        const groups = await Promise.all(["requisitions", "candidates"].filter(kind => access.view.includes(kind))
          .map(async kind => [kind, await api("/records/" + kind + "?" + query({ q: value, limit: 6 }))]));
        if (active) { setResults(groups.flatMap(([kind, result]) => result.items.map(row => ({ kind, row })))); setError(""); }
      } catch (error) { if (active) setError(error.message); }
    }, 240);
    return () => { active = false; clearTimeout(timer); };
  }, [value, access]);
  return <div className="overlay" onClick={onClose}><section className="search-dialog" role="dialog" aria-modal="true" aria-label="Find a record" onClick={event => event.stopPropagation()} onKeyDown={event => { if (event.key === "Escape") onClose(); }}>
    <div className="search-dialog-input"><Search size={20} /><input autoFocus value={value} onChange={event => onChange(event.target.value)} placeholder="Search requisitions or candidates" aria-label="Search records" maxLength={150} /><button className="icon-button" aria-label="Close search" onClick={onClose}><X size={19} /></button></div>
    <div className="search-results">{error || (results.length === 0 ? value.length < 2 ? "Enter at least two characters." : "No matching records." : results.map(({ kind, row }) => <button key={row.id} onClick={() => onOpen(kind, row)}><span>{row.title}<small>{row.reference}</small></span><ChevronRight size={16} /></button>))}</div>
  </section></div>;
}

createRoot(document.getElementById("root")).render(<App />);

