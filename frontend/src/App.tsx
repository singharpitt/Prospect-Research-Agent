import { NavLink, Route, Routes, useLocation } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";

import { api, type DashboardStats } from "./lib/api";
import { num } from "./lib/format";
import { useAuth } from "./lib/auth";
import Overview from "./pages/Overview";
import Briefs from "./pages/Briefs";
import Icp from "./pages/Icp";
import Login from "./pages/Login";
import Prospects from "./pages/Prospects";
import Organizations from "./pages/Organizations";
import ProspectDetail from "./pages/ProspectDetail";
import OrganizationDetail from "./pages/OrganizationDetail";
import Sources from "./pages/Sources";
import CrawlHealth from "./pages/CrawlHealth";
import DataQuality from "./pages/DataQuality";
import ContactQueue from "./pages/ContactQueue";

const TITLES: Record<string, string> = {
  "/": "Overview",
  "/briefs": "Briefs",
  "/prospects": "Prospects",
  "/organizations": "Companies",
  "/contact-queue": "Contact queue",
  "/icp": "ICP profiles",
  "/sources": "Sources",
  "/crawl": "Crawl health",
  "/quality": "Data quality",
};

type Density = "comfortable" | "compact";
type Theme = "system" | "light" | "dark";

/**
 * Theme has three states, not two. "System" follows the OS and stamps no
 * attribute, letting the prefers-color-scheme rules apply; an explicit choice
 * stamps data-theme and wins in both directions. Without the third state a
 * user whose OS is dark cannot express "light here, please" without their
 * choice silently reverting.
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
      /* preference simply does not persist */
    }
  }, [theme]);

  return [theme, setTheme];
}

/**
 * Density is a per-viewer preference, so it lives in localStorage rather than
 * on the server. Every access is guarded: a private window or a browser with
 * site data blocked throws on read, and the interface must still render.
 */
function useDensity(): [Density, (next: Density) => void] {
  const [density, setDensity] = useState<Density>(() => {
    try {
      const stored = localStorage.getItem("pra.density");
      return stored === "compact" ? "compact" : "comfortable";
    } catch {
      return "comfortable";
    }
  });

  useEffect(() => {
    document.documentElement.setAttribute("data-density", density);
    try {
      localStorage.setItem("pra.density", density);
    } catch {
      /* preference simply does not persist; not worth surfacing */
    }
  }, [density]);

  return [density, setDensity];
}

export default function App() {
  const location = useLocation();
  const [navOpen, setNavOpen] = useState(false);
  const [density, setDensity] = useDensity();
  const [theme, setTheme] = useTheme();
  const { loading: authLoading, loginEnabled, authenticated, logout } = useAuth();

  // Close the mobile drawer on navigation; leaving it open over the new page
  // is the classic small-screen annoyance.
  useEffect(() => setNavOpen(false), [location.pathname]);

  const stats = useQuery({
    queryKey: ["stats"],
    queryFn: () => api.get<DashboardStats>("/api/stats"),
    refetchInterval: 15_000,
  });

  const queueDepth =
    stats.data?.queue.reduce((sum, q) => sum + q.pending + q.running, 0) ?? 0;
  const problems =
    (stats.data?.hosts_banned ?? 0) + (stats.data?.merge_reviews_pending ?? 0);

  const title =
    TITLES[location.pathname] ??
    (location.pathname.startsWith("/organizations")
      ? "Company"
      : location.pathname.startsWith("/prospects")
        ? "Prospect"
        : "");

  if (authLoading) return <div className="app-boot">Loading…</div>;
  if (loginEnabled && !authenticated) return <Login />;

  return (
    <div className="app">
      <aside className={`sidebar${navOpen ? " open" : ""}`}>
        <div className="brand">
          <span
            className={`dot${stats.isError ? " stale" : ""}`}
            title={stats.isError ? "API unreachable" : "API healthy"}
          />
          Prospect Research
        </div>
        <nav className="nav">
          <div className="nav-label">Data</div>
          <NavLink to="/" end>
            Overview
          </NavLink>
          <NavLink to="/briefs">Briefs</NavLink>
          <NavLink to="/prospects">
            Prospects
            <span className="count">{num(stats.data?.prospects_accepted ?? 0)}</span>
          </NavLink>
          <NavLink to="/organizations">
            Companies
            <span className="count">{num(stats.data?.organizations_qualified)}</span>
          </NavLink>

          <NavLink to="/contact-queue">
            Contact queue
            <span className="count">
              {num((stats.data?.buyers_total ?? 0) - (stats.data?.usable_contacts ?? 0))}
            </span>
          </NavLink>

          <div className="nav-label">Configure</div>
          <NavLink to="/icp">ICP profiles</NavLink>

          <div className="nav-label">Operations</div>
          <NavLink to="/sources">Sources</NavLink>
          <NavLink to="/crawl">
            Crawl health
            {stats.data?.hosts_banned ? (
              <span className="count">{stats.data.hosts_banned} banned</span>
            ) : null}
          </NavLink>
          <NavLink to="/quality">
            Data quality
            {stats.data?.merge_reviews_pending ? (
              <span className="count">{stats.data.merge_reviews_pending}</span>
            ) : null}
          </NavLink>
        </nav>
      </aside>

      <main className="main">
        <header className="topbar">
          <button
            className="nav-toggle"
            onClick={() => setNavOpen((v) => !v)}
            aria-label="Toggle navigation"
          >
            ☰
          </button>
          <h1>{title}</h1>
          <div className="spacer" />
          <div className="meta">
            {queueDepth > 0 ? `${num(queueDepth)} jobs in flight · ` : ""}
            {problems > 0 ? `${num(problems)} needing attention` : "no alerts"}
          </div>
          <div className="density">
            <div className="seg" role="group" aria-label="Row density">
              <button
                aria-pressed={density === "comfortable"}
                onClick={() => setDensity("comfortable")}
                title="Larger rows, easier to read"
              >
                Comfortable
              </button>
              <button
                aria-pressed={density === "compact"}
                onClick={() => setDensity("compact")}
                title="Smaller rows, more of them on screen"
              >
                Compact
              </button>
            </div>

            <div className="seg" role="group" aria-label="Colour theme">
              <button
                aria-pressed={theme === "light"}
                onClick={() => setTheme("light")}
                title="Always light"
              >
                Light
              </button>
              <button
                aria-pressed={theme === "dark"}
                onClick={() => setTheme("dark")}
                title="Always dark"
              >
                Dark
              </button>
              <button
                aria-pressed={theme === "system"}
                onClick={() => setTheme("system")}
                title="Follow the operating system setting"
              >
                Auto
              </button>
            </div>

            {loginEnabled ? (
              <button className="btn logout" onClick={() => void logout()} title="Sign out">
                Sign out
              </button>
            ) : null}
          </div>
        </header>

        <div className="content">
          <Routes>
            <Route path="/" element={<Overview />} />
            <Route path="/briefs" element={<Briefs />} />
            <Route path="/icp" element={<Icp />} />
            <Route path="/prospects" element={<Prospects />} />
            <Route path="/organizations" element={<Organizations />} />
            <Route path="/prospects/:id" element={<ProspectDetail />} />
            <Route path="/organizations/:id" element={<OrganizationDetail />} />
            <Route path="/contact-queue" element={<ContactQueue />} />
            <Route path="/sources" element={<Sources />} />
            <Route path="/crawl" element={<CrawlHealth />} />
            <Route path="/quality" element={<DataQuality />} />
            <Route
              path="*"
              element={<div className="empty">Nothing here.</div>}
            />
          </Routes>
        </div>
      </main>
    </div>
  );
}
