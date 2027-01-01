/** Home: how many buyers can be written to, and what stops the rest. */

import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";

import { Failed, Field, Loading } from "../components/ui";
import {
  api, type BlockerGroup, type BlockerSummary, type DashboardStats,
  type ProspectListResponse, type SourceOut,
} from "../lib/api";
import { BLOCKERS, COUNTRIES, GROUPS, plural } from "../lib/words";
import { DueToday } from "./Outreach";

export default function Home() {
  const [picked, setPicked] = useState<BlockerGroup>("more_work");
  const summary = useQuery({
    queryKey: ["blockers"], queryFn: () => api.get<BlockerSummary>("/api/blockers"),
    refetchInterval: 30_000,
  });
  const stats = useQuery({
    queryKey: ["stats"], queryFn: () => api.get<DashboardStats>("/api/stats"),
    refetchInterval: 30_000,
  });
  const sources = useQuery({
    queryKey: ["sources"], queryFn: () => api.get<SourceOut[]>("/api/sources"),
  });

  if (summary.isLoading) return <Loading what="your buyers" />;
  if (summary.isError) return <Failed error={summary.error} what="Your buyers" />;
  const { groups, total, undecided, decisions } = summary.data!;

  if (total === 0) {
    return (
      <div className="home">
        <h1>No buyers found yet.</h1>
        <p className="lead">Paste a few company websites into a brief and run it.</p>
        <FindBox />
        <Link className="btn line" to="/companies/import">Import a list</Link>
      </div>
    );
  }

  return (
    <div className="home">
      <h1>
        {plural(total, "buyer")} found. You can write to {groups.ready.toLocaleString("en-US")} of
        them today.
      </h1>
      <FindBox />
      <p className="lead">Pick a block to see what would free those people. Wider means more people.</p>
      <div className="blocks">
        {GROUPS.map((g) => (
          <button
            key={g} className={`block ${BLOCKERS[g].css}`} aria-pressed={g === picked}
            style={{ "--n": Math.max(1, groups[g]) } as React.CSSProperties}
            onClick={() => setPicked(g)}
          >
            <span className="n">{groups[g].toLocaleString("en-US")}</span>
            <span>
              <span className="t">{BLOCKERS[g].title}</span>
              <span className="m">{g === picked ? "Showing below" : BLOCKERS[g].mark}</span>
            </span>
          </button>
        ))}
      </div>
      <Under group={picked} left={undecided[picked]} />
      <div className="duo">
        <Payoff sources={sources.data} error={sources.error} />
        <NeedsLook stats={stats.data} error={stats.error} researching={decisions.research} />
      </div>
    </div>
  );
}

/** Starts a brief with the search filled in. Nothing is searched yet. */
function FindBox() {
  const navigate = useNavigate();
  const [industry, setIndustry] = useState("");
  const [where, setWhere] = useState("IN");
  const [city, setCity] = useState("");
  return (
    <form className="panel row" style={{ margin: "20px 0" }} onSubmit={(e) => {
      e.preventDefault();
      const query = new URLSearchParams({ industry: industry.trim(), country: where, city: city.trim() });
      navigate(`/briefs/new?${query}`);
    }}>
      <Field id="h-industry" label="Find companies that make or do" w="260px">
        <input id="h-industry" value={industry} required minLength={2} maxLength={120} placeholder="carpets"
          onChange={(e) => setIndustry(e.target.value)} />
      </Field>
      <Field id="h-country" label="Country" w="180px">
        <select id="h-country" value={where} onChange={(e) => setWhere(e.target.value)}>
          {COUNTRIES.map((c) => <option key={c.code} value={c.code}>{c.name}</option>)}
        </select>
      </Field>
      <Field id="h-city" label="City, optional" w="160px">
        <input id="h-city" value={city} maxLength={120} onChange={(e) => setCity(e.target.value)} />
      </Field>
      <button className="btn">Find companies</button>
    </form>
  );
}

function Under({ group, left }: { group: BlockerGroup; left: number }) {
  const people = useQuery({
    queryKey: ["prospects", "home", group],
    queryFn: () => api.get<ProspectListResponse>(
      `/api/prospects?blocker=${group}&review=active&sort=icp_score&limit=4`),
  });
  const words = BLOCKERS[group];
  return (
    <section className="panel under" aria-live="polite">
      <div>
        <h2>{words.head}</h2>
        <p className="why">{words.why}</p>
        {left > 0 ? (
          <Link className="btn" to={`/review?group=${group}`}>
            Review {left === 1 ? "this person" : `these ${left.toLocaleString("en-US")} people`}
          </Link>
        ) : (
          <Link className="btn" to={`/people?group=${group}`}>See them in the list</Link>
        )}
      </div>
      <div>
        {people.isError ? <Failed error={people.error} what="These people" />
          : people.isLoading ? <Loading what="people" />
          : people.data!.items.length === 0 ? <p className="big">Nobody is in this group.</p>
          : people.data!.items.map((p) => (
            <div className="person-line" key={p.id}>
              <div>
                <Link to={`/review/${p.id}`} className="strong big">{p.full_name}</Link>
                <div>{[p.title, p.company_name].filter(Boolean).join(", ")}</div>
              </div>
              <div>{p.blocker_why}</div>
            </div>
          ))}
      </div>
    </section>
  );
}

function Payoff({ sources, error }: { sources?: SourceOut[]; error: unknown }) {
  const rows = (sources ?? [])
    .filter((s) => s.organizations_created > 0 && !s.key.startsWith("import:"))
    .map((s) => ({
      key: s.key, name: s.name,
      rate: Math.round((100 * s.prospects_accepted) / s.organizations_created),
    }))
    .sort((a, b) => b.rate - a.rate)
    .slice(0, 6);
  const top = Math.max(1, ...rows.map((r) => r.rate));
  return (
    <section>
      <h2>Accepted people per 100 companies</h2>
      {error ? <Failed error={error} what="Sources" />
        : rows.length === 0 ? <p>No source has found a company yet.</p>
        : rows.map((r) => (
          <div className="src" key={r.key}>
            <span>{r.name}</span>
            <div><i style={{ width: `max(2px, ${(r.rate / top) * 85}%)` }} /><strong>{r.rate}</strong></div>
          </div>
        ))}
    </section>
  );
}

function NeedsLook({ stats, error, researching }: {
  stats?: DashboardStats; error: unknown; researching: number;
}) {
  if (error) return <section><h2>Needs a look</h2><Failed error={error} what="System state" /></section>;
  if (!stats) return <section><h2>Needs a look</h2><Loading what="system state" /></section>;
  const dead = stats.queue.reduce((n, q) => n + q.dead, 0);
  const working = stats.queue.reduce((n, q) => n + q.pending + q.running, 0);
  const matches = stats.organizations_qualified + stats.organizations_active;
  const lines: [string, string][] = [];
  if (dead) lines.push([`/system/jobs`, `${plural(dead, "job")} stopped after repeated failure`]);
  if (stats.hosts_banned) lines.push(["/system/crawling", `${plural(stats.hosts_banned, "website")} blocked the crawler`]);
  if (stats.merge_reviews_pending) lines.push(["/system/duplicates", `${plural(stats.merge_reviews_pending, "possible duplicate")} to settle`]);
  if (working) lines.push(["/system/jobs", `${plural(working, "job")} running or waiting`]);
  if (researching) lines.push(["/review?show=research", `${plural(researching, "person", "people")} being researched`]);
  lines.push(["/companies", `${matches.toLocaleString("en-US")} of ${plural(stats.organizations_total, "company", "companies")} ${matches === 1 ? "is" : "are"} a good match`]);
  return (
    <section>
      <h2>Needs a look</h2>
      <DueToday />
      <Link className="look" to="/briefs/automatic">Automatic search</Link>
      {lines.map(([to, text]) => <Link className="look" key={text} to={to}>{text}</Link>)}
    </section>
  );
}
