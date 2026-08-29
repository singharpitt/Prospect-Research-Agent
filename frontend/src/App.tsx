import { NavLink, Route, Routes, useLocation } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";

import { api, type DashboardStats } from "./lib/api";
import { num } from "./lib/format";
import Dashboard from "./pages/Dashboard";
import Prospects from "./pages/Prospects";
import OrganizationDetail from "./pages/OrganizationDetail";
import Sources from "./pages/Sources";
import CrawlHealth from "./pages/CrawlHealth";
import DataQuality from "./pages/DataQuality";

const TITLES: Record<string, string> = {
  "/": "Overview",
  "/prospects": "Prospects",
  "/sources": "Sources",
  "/crawl": "Crawl health",
  "/quality": "Data quality",
};

export default function App() {
  const location = useLocation();
  const [navOpen, setNavOpen] = useState(false);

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
    (location.pathname.startsWith("/organizations") ? "Organization" : "");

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
          <NavLink to="/prospects">
            Prospects
            <span className="count">{num(stats.data?.organizations_qualified)}</span>
          </NavLink>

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
            style={{ display: "none" }}
          >
            ☰
          </button>
          <h1>{title}</h1>
          <div className="spacer" />
          <div className="meta">
            {queueDepth > 0 ? `${num(queueDepth)} jobs in flight · ` : ""}
            {problems > 0 ? `${num(problems)} needing attention` : "no alerts"}
          </div>
        </header>

        <div className="content">
          <Routes>
            <Route path="/" element={<Dashboard />} />
            <Route path="/prospects" element={<Prospects />} />
            <Route path="/organizations/:id" element={<OrganizationDetail />} />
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
