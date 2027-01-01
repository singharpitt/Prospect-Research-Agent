import { useEffect, useState } from "react";
import { Navigate, NavLink, Route, Routes, useLocation, useParams } from "react-router-dom";

import { useAuth } from "./lib/auth";
import AutoSearches from "./pages/AutoSearches";
import Briefs from "./pages/Briefs";
import Companies from "./pages/Companies";
import Company from "./pages/Company";
import Home from "./pages/Home";
import Import from "./pages/Import";
import Login from "./pages/Login";
import Outreach from "./pages/Outreach";
import People from "./pages/People";
import Quote from "./pages/Quote";
import Review from "./pages/Review";
import Scoring from "./pages/Scoring";
import System from "./pages/System";

const NAV: [to: string, label: string][] = [
  ["/", "Home"], ["/outreach", "Outreach"], ["/review", "Review"], ["/people", "People"], ["/companies", "Companies"],
  ["/briefs", "Briefs"], ["/scoring", "Scoring"], ["/system", "System"],
];

type Theme = "system" | "light" | "dark";

/**
 * Theme has three states, not two. "System" stamps no attribute and lets the
 * prefers-color-scheme rules apply; an explicit choice wins in both
 * directions. Storage access is guarded because a private window can throw.
 */
function useTheme(): [Theme, (next: Theme) => void] {
  const [theme, setTheme] = useState<Theme>(() => {
    try {
      const stored = localStorage.getItem("pra.theme");
      return stored === "light" || stored === "dark" ? stored : "system";
    } catch {
      return "system";
    }
  });
  useEffect(() => {
    const root = document.documentElement;
    if (theme === "system") root.removeAttribute("data-theme");
    else root.setAttribute("data-theme", theme);
    try {
      localStorage.setItem("pra.theme", theme);
    } catch {
      /* the preference simply does not persist */
    }
  }, [theme]);
  return [theme, setTheme];
}

/** Old addresses keep working: bookmarks and the CSV both carry them. */
function Moved({ to }: { to: string }) {
  const { id } = useParams();
  const { search } = useLocation();
  return <Navigate to={(id ? `${to}/${id}` : to) + search} replace />;
}

export default function App() {
  const [theme, setTheme] = useTheme();
  const { pathname } = useLocation();
  const { loading, loginEnabled, authenticated, logout } = useAuth();
  const section = NAV.find(([to]) => to !== "/" && pathname.startsWith(to))?.[1] ?? "Home";

  useEffect(() => {
    document.title = `${section} · Prospect Research`;
    window.scrollTo(0, 0);
    // On a phone the menu is one scrolling line; keep the current page in it.
    document.querySelector(".nav a.active")?.scrollIntoView({ block: "nearest", inline: "center" });
  }, [section, authenticated, loading]);

  if (loading) return <p className="app state" role="status">Loading…</p>;
  if (loginEnabled && !authenticated) return <Login />;

  return (
    <div className="app">
      <a className="skip" href="#main">Skip to content</a>
      <header className="top">
        <NavLink to="/" className="brand">Prospect Research</NavLink>
        <nav className="nav" aria-label="Main">
          {NAV.map(([to, label]) => (
            <NavLink key={to} to={to} end={to === "/"}>{label}</NavLink>
          ))}
        </nav>
        <div className="tools">
          <label>
            <span className="sr">Color theme</span>
            <select value={theme} onChange={(e) => setTheme(e.target.value as Theme)}>
              <option value="system">Auto theme</option>
              <option value="light">Light theme</option>
              <option value="dark">Dark theme</option>
            </select>
          </label>
          {loginEnabled ? (
            <button className="text-btn" style={{ padding: 0 }} onClick={() => void logout()}>
              Sign out
            </button>
          ) : null}
        </div>
      </header>
      <main id="main">
        <Routes>
          <Route path="/" element={<Home />} />
          <Route path="/review" element={<Review />} />
          <Route path="/review/:id" element={<Review />} />
          <Route path="/people" element={<People />} />
          <Route path="/companies" element={<Companies />} />
          <Route path="/outreach" element={<Outreach />} />
          <Route path="/outreach/:tab" element={<Outreach />} />
          <Route path="/companies/import" element={<Import />} />
          <Route path="/companies/:id" element={<Company />} />
          <Route path="/briefs" element={<Briefs />} />
          <Route path="/briefs/automatic" element={<AutoSearches />} />
          <Route path="/quote/:id" element={<Quote />} />
          <Route path="/briefs/:id" element={<Briefs />} />
          <Route path="/scoring" element={<Scoring />} />
          <Route path="/system" element={<System />} />
          <Route path="/system/:tab" element={<System />} />
          <Route path="/prospects" element={<Moved to="/people" />} />
          <Route path="/prospects/:id" element={<Moved to="/review" />} />
          <Route path="/organizations" element={<Moved to="/companies" />} />
          <Route path="/organizations/:id" element={<Moved to="/companies" />} />
          <Route path="/contact-queue" element={<Navigate to="/review?group=more_work" replace />} />
          <Route path="/icp" element={<Moved to="/scoring" />} />
          <Route path="/sources" element={<Navigate to="/system/sources" replace />} />
          <Route path="/crawl" element={<Navigate to="/system/crawling" replace />} />
          <Route path="/quality" element={<Navigate to="/system/duplicates" replace />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </main>
    </div>
  );
}
