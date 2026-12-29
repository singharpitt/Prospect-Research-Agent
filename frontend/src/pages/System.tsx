/** System: sources, crawling, duplicates, jobs, coverage, do not contact. */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";

import { Bar, Failed, Field, Loading, Tabs, errorText } from "../components/ui";
import {
  api, type CoverageReport, type DashboardStats, type HostHealthOut, type JobList,
  type MergeReviewOut, type SourceOut, type Suppression,
} from "../lib/api";
import { ago, bytes } from "../lib/format";
import { fieldNameWord, jobWord, kindWord, plural, sentence } from "../lib/words";

type TabId = "sources" | "crawling" | "duplicates" | "jobs" | "coverage" | "do-not-contact";
const IDS: TabId[] = ["sources", "crawling", "duplicates", "jobs", "coverage", "do-not-contact"];

export default function System() {
  const { tab: raw } = useParams();
  const navigate = useNavigate();
  const tab = IDS.find((t) => t === raw) ?? "sources";
  const stats = useQuery({
    queryKey: ["stats"], queryFn: () => api.get<DashboardStats>("/api/stats"), refetchInterval: 15_000,
  });
  const sources = useQuery({ queryKey: ["sources"], queryFn: () => api.get<SourceOut[]>("/api/sources") });
  const blocked = useQuery({ queryKey: ["suppressions"], queryFn: () => api.get<Suppression[]>("/api/suppressions") });

  const s = stats.data;
  const dead = s?.queue.reduce((n, q) => n + q.dead, 0);
  const head: Record<TabId, string> = {
    sources: "Which sources pay off",
    crawling: !s ? "Crawling" : s.hosts_banned ? `${plural(s.hosts_banned, "website")} blocked the crawler` : "No website is blocking us",
    duplicates: !s ? "Duplicates" : s.merge_reviews_pending ? `${plural(s.merge_reviews_pending, "possible duplicate")} to settle` : "No duplicates waiting",
    jobs: dead === undefined ? "Jobs" : dead ? `${plural(dead, "job")} stopped after repeated failure` : "No job has stopped",
    coverage: "How complete the data is",
    "do-not-contact": "People and companies to leave alone",
  };

  return (
    <>
      <h1 style={{ marginBottom: 22 }}>{head[tab]}</h1>
      <Tabs<TabId> label="System area" value={tab} onPick={(t) => navigate(`/system/${t}`)}
        items={[
          { id: "sources", label: "Sources", count: sources.data?.length },
          { id: "crawling", label: "Crawling", count: s?.hosts_banned },
          { id: "duplicates", label: "Duplicates", count: s?.merge_reviews_pending },
          { id: "jobs", label: "Jobs", count: dead },
          { id: "coverage", label: "Coverage" },
          { id: "do-not-contact", label: "Do not contact", count: blocked.data?.length },
        ]} />
      <div className="panel">
        {tab === "sources" ? <Sources query={sources} /> : null}
        {tab === "crawling" ? <Crawling cooling={s?.hosts_in_cooldown} /> : null}
        {tab === "duplicates" ? <Duplicates /> : null}
        {tab === "jobs" ? <Jobs stats={s} /> : null}
        {tab === "coverage" ? <Coverage stats={s} /> : null}
        {tab === "do-not-contact" ? <DoNotContact query={blocked} /> : null}
      </div>
    </>
  );
}

/** One write, then refresh what it changed. */
function useAct<V>(fn: (v: V) => Promise<unknown>, keys: string[]) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: fn,
    onSettled: () => Promise.all([...keys, "stats"].map((k) => qc.invalidateQueries({ queryKey: [k] }))),
  });
}
const Problem = ({ error }: { error: unknown }) =>
  error ? <div className="alert" role="alert" style={{ marginBottom: 14 }}>{errorText(error)}</div> : null;

function Sources({ query }: { query: { data?: SourceOut[]; error: unknown; isLoading: boolean } }) {
  const [queued, setQueued] = useState<Record<string, true>>({});
  const run = useAct(async (key: string) => {
    await api.post(`/api/sources/${encodeURIComponent(key)}/run`);
    setQueued((q) => ({ ...q, [key]: true }));
  }, ["sources"]);
  const flip = useAct((v: { key: string; on: boolean }) =>
    api.post(`/api/sources/${encodeURIComponent(v.key)}/enabled?enabled=${v.on}`), ["sources"]);

  if (query.error) return <Failed error={query.error} what="Sources" />;
  if (query.isLoading) return <Loading what="sources" />;
  return (
    <>
      <Problem error={run.error ?? flip.error} />
      <div className="scroll">
        <table className="cards" style={{ minWidth: 980, tableLayout: "fixed" }}>
          <thead><tr>
            {[["Source", 27], ["Companies", 11], ["Good match", 11], ["Buyers", 9], ["Addresses", 10], ["Accepted", 10], ["Control", 22]].map(
              ([t, w]) => <th key={t} scope="col" style={{ width: `${w}%` }}>{t}</th>)}
          </tr></thead>
          <tbody>
            {query.data!.map((x) => (
              <tr key={x.key}>
                <th scope="row">
                  <strong>{x.name}</strong>
                  <div className="small">
                    {x.enabled ? `${kindWord(x.kind)}, trust ${x.trust_score.toFixed(2)}` : "Turned off"}
                    {x.last_run_at ? `, last run ${ago(x.last_run_at)}` : ""}
                  </div>
                </th>
                <td data-l="Companies">{x.organizations_created}</td>
                <td data-l="Good match">{x.organizations_qualified}</td>
                <td data-l="Buyers">{x.buyers_found}</td>
                <td data-l="Addresses">{x.contacts_found}</td>
                <td data-l="Accepted"><strong>{x.prospects_accepted}</strong></td>
                <td>
                  {x.runnable ? (
                    <div className="acts" style={{ gap: 6 }}>
                      <button className="btn sm" disabled={!x.enabled || queued[x.key] || run.isPending} onClick={() => run.mutate(x.key)}>
                        {queued[x.key] ? "Queued" : "Run"}
                      </button>
                      <button className="btn line sm" disabled={flip.isPending} onClick={() => flip.mutate({ key: x.key, on: !x.enabled })}>
                        {x.enabled ? "Turn off" : "Turn on"}
                      </button>
                    </div>
                  ) : <span className="small">Works by itself while a company is read</span>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}

function Crawling({ cooling }: { cooling?: number }) {
  const hosts = useQuery({ queryKey: ["hosts"], queryFn: () => api.get<HostHealthOut[]>("/api/hosts?limit=200") });
  const unban = useAct((h: string) => api.post(`/api/hosts/${encodeURIComponent(h)}/unban`), ["hosts"]);
  if (hosts.isError) return <Failed error={hosts.error} what="Websites" />;
  if (hosts.isLoading) return <Loading what="websites" />;
  const rows = hosts.data!;
  const now = Date.now();
  return (
    <>
      <p className="big" style={{ maxWidth: 680, marginBottom: 14 }}>
        {plural(rows.length, "website")} listed, worst first. {cooling ? `${cooling} cooling down.` : "None cooling down."}{" "}
        Unblock a site only when you know why it refused. Trying again too soon can make the block permanent.
      </p>
      <Problem error={unban.error} />
      <div className="scroll">
        <table className="wide-table cards">
          <thead><tr>
            {[["Website", 32], ["Requests", 11], ["Refusals", 11], ["Wait between requests", 16], ["State", 16], ["Control", 14]].map(
              ([t, w]) => <th key={t} scope="col" style={{ width: `${w}%` }}>{t}</th>)}
          </tr></thead>
          <tbody>
            {rows.map((h) => {
              const cool = h.cooldown_until && new Date(h.cooldown_until).getTime() > now;
              return (
                <tr key={h.hostname}>
                  <th scope="row" className="strong">{h.hostname}</th>
                  <td data-l="Requests">{h.total_requests.toLocaleString("en-US")}</td>
                  <td data-l="Refusals">{h.total_blocks}</td>
                  <td data-l="Wait">{(h.min_interval_ms / 1000).toLocaleString("en-US", { maximumFractionDigits: 1 })} seconds</td>
                  <td>
                    {h.is_banned ? <><span className="chip stop">Blocked</span><div className="small">{h.ban_reason}</div></>
                      : cool ? `Resting, back ${ago(h.cooldown_until)}` : "Working"}
                  </td>
                  <td>
                    {h.is_banned ? (
                      <button className="btn line sm" disabled={unban.isPending} onClick={() => {
                        if (window.confirm(`Let the crawler visit ${h.hostname} again?`)) unban.mutate(h.hostname);
                      }}>Unblock</button>
                    ) : null}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </>
  );
}

function Duplicates() {
  const pairs = useQuery({ queryKey: ["merge-reviews"], queryFn: () => api.get<MergeReviewOut[]>("/api/merge-reviews") });
  const settle = useAct((v: { id: string; body: object }) => api.post(`/api/merge-reviews/${v.id}`, v.body),
    ["merge-reviews", "organizations", "prospects", "blockers"]);
  if (pairs.isError) return <Failed error={pairs.error} what="Duplicates" />;
  if (pairs.isLoading) return <Loading what="duplicates" />;
  if (pairs.data!.length === 0) {
    return <p className="big">When two records look like the same company but the proof is thin, the pair waits here for you.</p>;
  }
  const merge = (p: MergeReviewOut, keep: string, into: string | null, gone: string | null) => {
    if (window.confirm(`Merge “${gone}” into “${into}”? Its people, websites and evidence move across. Splitting them again by hand is slow.`)) {
      settle.mutate({ id: p.id, body: { action: "merge", keep_id: keep } });
    }
  };
  return (
    <>
      <Problem error={settle.error} />
      <div className="stack" style={{ gap: 40 }}>
        {pairs.data!.map((p) => (
          <section key={p.id}>
            <h2 style={{ marginBottom: 16 }}>Are these the same company?</h2>
            <div className="pair">
              {([[p.survivor_id, p.survivor_name, p.candidate_name], [p.candidate_id, p.candidate_name, p.survivor_name]] as const).map(([id, name, other]) => (
                <div key={id}>
                  <Link className="strong" style={{ fontSize: 20 }} to={`/companies/${id}`}>{name}</Link>
                  <div style={{ marginTop: 14 }}>
                    <button className="btn sm" disabled={settle.isPending} onClick={() => merge(p, id, name, other)}>
                      Merge, keep this name
                    </button>
                  </div>
                </div>
              ))}
            </div>
            <p className="big" style={{ marginBottom: 14 }}>
              {Math.round(p.score * 100)}% alike
              {p.rules_matched?.rules && Object.keys(p.rules_matched.rules).length ? `: ${Object.keys(p.rules_matched.rules).map((r) => sentence(r).toLowerCase()).join(", ")}` : ""}.
              {p.rules_matched?.vetoes?.length ? ` Not merged because of: ${p.rules_matched.vetoes.map((v) => sentence(v).toLowerCase()).join(", ")}.` : ""}
            </p>
            <button className="btn line" disabled={settle.isPending} onClick={() => settle.mutate({ id: p.id, body: { action: "separate" } })}>
              Keep separate
            </button>
          </section>
        ))}
      </div>
    </>
  );
}

function Jobs({ stats }: { stats?: DashboardStats }) {
  const jobs = useQuery({ queryKey: ["jobs"], queryFn: () => api.get<JobList>("/api/jobs?limit=500"), refetchInterval: 15_000 });
  // Written out rather than assembled: the contract test reads these paths.
  const act = useAct((v: { do: "retry" | "dismiss"; id: string } | { do: "clear" }) =>
    v.do === "clear" ? api.post("/api/jobs/dismiss-stopped")
      : v.do === "retry" ? api.post(`/api/jobs/${v.id}/retry`)
      : api.post(`/api/jobs/${v.id}/dismiss`), ["jobs"]);
  if (jobs.isError) return <Failed error={jobs.error} what="Jobs" />;
  if (jobs.isLoading) return <Loading what="jobs" />;
  const { items, total } = jobs.data!;

  // The same fault can stop forty jobs; it is one thing to look at, not forty.
  const faults = new Map<string, typeof items>();
  for (const j of items) {
    const key = `${j.job_type}\n${reason(j.last_error)}`;
    faults.set(key, [...(faults.get(key) ?? []), j]);
  }

  return (
    <div className="stack">
      <Problem error={act.error} />
      {total ? (
        <section>
          <div className="head" style={{ marginBottom: 8 }}>
            <h2>Why they stopped</h2>
            <button className="btn line sm" disabled={act.isPending} onClick={() => {
              if (window.confirm(`Clear ${plural(total, "stopped job")}? They stay on record as cancelled and will not run.`)) act.mutate({ do: "clear" });
            }}>Clear all {total}</button>
          </div>
          {[...faults.values()].map((group) => {
            const newest = group[0];
            return (
              <div className="fact" key={newest.id}>
                <div className="head" style={{ margin: 0, alignItems: "center" }}>
                  <div style={{ flex: "1 1 420px", minWidth: 0 }}>
                    <strong className="big">{jobWord(newest.job_type)}{group.length > 1 ? `, ${group.length} times` : ""}</strong>
                    <div>{reason(newest.last_error)}</div>
                    <div className="small muted">
                      Last {ago(newest.finished_at ?? newest.created_at)}{newest.subject ? `, ${newest.subject}` : ""}
                    </div>
                  </div>
                  <div className="acts" style={{ gap: 6 }}>
                    <button className="btn sm" disabled={act.isPending} onClick={() => act.mutate({ do: "retry", id: newest.id })}>
                      {group.length > 1 ? "Retry the last" : "Retry"}
                    </button>
                    <button className="btn line sm" disabled={act.isPending} onClick={() => act.mutate({ do: "dismiss", id: newest.id })}>
                      {group.length > 1 ? "Clear the last" : "Clear"}
                    </button>
                  </div>
                </div>
                {newest.last_error && newest.last_error.length > reason(newest.last_error).length ? (
                  <details><summary className="small">Full error</summary>
                    <pre className="small any" style={{ whiteSpace: "pre-wrap", margin: 0 }}>{newest.last_error}</pre>
                  </details>
                ) : null}
              </div>
            );
          })}
        </section>
      ) : <p className="big">Every job finished or is still being tried.</p>}
      <section>
        <h2 style={{ marginBottom: 8 }}>All jobs</h2>
        <div className="scroll">
          <table className="cards">
            <thead><tr>{["Job", "Waiting", "Running", "Stopped", "Finished", "Cancelled"].map((t) => <th key={t} scope="col">{t}</th>)}</tr></thead>
            <tbody>
              {[...(stats?.queue ?? [])].sort((a, b) => b.dead - a.dead || b.succeeded - a.succeeded).map((q) => (
                <tr key={q.job_type}>
                  <th scope="row">{jobWord(q.job_type)}</th>
                  <td data-l="Waiting">{q.pending}</td><td data-l="Running">{q.running}</td>
                  <td data-l="Stopped"><strong>{q.dead}</strong></td>
                  <td data-l="Finished">{q.succeeded}</td><td data-l="Cancelled">{q.cancelled}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}

/** The first line of an error: the exception and its message, no traceback. */
function reason(error: string | null): string {
  if (!error) return "No reason was recorded";
  const line = error.split("\n").find((l) => l.trim()) ?? error;
  return line.length > 180 ? `${line.slice(0, 180)}…` : line;
}

function Coverage({ stats }: { stats?: DashboardStats }) {
  const report = useQuery({ queryKey: ["coverage"], queryFn: () => api.get<CoverageReport>("/api/coverage") });
  if (report.isError) return <Failed error={report.error} what="Coverage" />;
  if (report.isLoading) return <Loading what="coverage" />;
  const fields = [...report.data!.fields].sort((a, b) => b.coverage_pct - a.coverage_pct);
  return (
    <>
      <p className="big" style={{ marginBottom: 14 }}>
        How much we know about {plural(report.data!.total_buyers, "buyer")}.
        {stats ? ` ${plural(stats.raw_documents, "page")} stored (${bytes(stats.raw_bytes)}), ${plural(stats.evidence_rows, "fact")} recorded.` : ""}
      </p>
      <div className="scroll">
        <table className="mid-table cards">
          <thead><tr>{["Detail", "Known", "", "Seen", "Worked out", "Old"].map((t, i) => <th key={i} scope="col">{t || <span className="sr">Share</span>}</th>)}</tr></thead>
          <tbody>
            {fields.map((f) => (
              <tr key={f.field}>
                <th scope="row" className="strong">{fieldNameWord(f.field)}</th>
                <td data-l="Known">{Math.round(f.coverage_pct)}%</td>
                <td style={{ width: "28%" }}><Bar value={f.coverage_pct} /></td>
                <td data-l="Seen">{f.observed}</td>
                <td data-l="Worked out">{f.inferred}</td>
                <td data-l="Old">{f.stale}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}

const TYPES = { email: "Email address", domain: "Whole company website", person: "Person's name" } as const;

function DoNotContact({ query }: { query: { data?: Suppression[]; error: unknown; isLoading: boolean } }) {
  const [type, setType] = useState<keyof typeof TYPES>("email");
  const [value, setValue] = useState("");
  const [why, setWhy] = useState("");
  const keys = ["suppressions", "prospects", "blockers"];
  const add = useAct(async () => {
    await api.post("/api/suppressions", { entry_type: type, value, reason: why || null });
    setValue("");
    setWhy("");
  }, keys);
  const remove = useAct((s: Suppression) =>
    api.del(`/api/suppressions?entry_type=${s.entry_type}&value=${encodeURIComponent(s.value_normalized)}`), keys);

  return (
    <div className="stack">
      <p className="big" style={{ maxWidth: 680 }}>
        Add anyone who asked not to be contacted. They leave every list and export when they are next judged. This is not the same as “not a fit”.
      </p>
      <form className="row" onSubmit={(e) => { e.preventDefault(); add.mutate(undefined); }}>
        <Field id="s-type" label="What" w="180px">
          <select id="s-type" value={type} onChange={(e) => setType(e.target.value as keyof typeof TYPES)}>
            {Object.entries(TYPES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
        </Field>
        <Field id="s-value" label={TYPES[type]} w="260px">
          <input id="s-value" required value={value} onChange={(e) => setValue(e.target.value)} />
        </Field>
        <Field id="s-why" label="Reason, optional" w="220px">
          <input id="s-why" value={why} onChange={(e) => setWhy(e.target.value)} />
        </Field>
        <button className="btn" disabled={add.isPending || !value.trim()}>Add</button>
      </form>
      <Problem error={add.error ?? remove.error} />
      {query.error ? <Failed error={query.error} what="The list" /> : query.isLoading ? <Loading what="the list" />
        : query.data!.length === 0 ? <p>Nobody is on the list.</p>
        : query.data!.map((s) => (
          <div className="fact head" key={s.id} style={{ margin: 0, alignItems: "center" }}>
            <div style={{ minWidth: 0 }}>
              <strong>{s.value_normalized}</strong>
              <div className="small muted">{[TYPES[s.entry_type as keyof typeof TYPES] ?? "Company", s.reason, `added ${ago(s.created_at)}`].filter(Boolean).join(", ")}</div>
            </div>
            <button className="text-btn" disabled={remove.isPending} onClick={() => {
              if (window.confirm(`Allow contact with ${s.value_normalized} again?`)) remove.mutate(s);
            }}>Remove</button>
          </div>
        ))}
    </div>
  );
}
