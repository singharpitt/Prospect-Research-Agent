import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";

import { Failed, Field, Loading, Pager, Tabs } from "../components/ui";
import { api, type DashboardStats, type OrganizationSummary, type Paginated } from "../lib/api";
import { ago, safeMailto } from "../lib/format";
import { BLOCKERS, country, GROUPS, orgStatusWord } from "../lib/words";

const LIMIT = 50;
const TABS = {
  match: { label: "Good match", statuses: ["qualified", "active"] },
  imported: { label: "Your list", statuses: [] as string[] },
  progress: { label: "In progress", statuses: ["discovered", "enriching"] },
  rejected: { label: "Rejected", statuses: ["rejected"] },
  all: { label: "All", statuses: [] as string[] },
};
type TabId = keyof typeof TABS;

export default function Companies() {
  const [params, setParams] = useSearchParams();
  const get = (key: string) => params.get(key) ?? "";
  const tab: TabId = get("tab") in TABS ? (get("tab") as TabId) : "match";
  const offset = Number(get("offset")) || 0;
  const sort = get("sort") || "icp_score";
  const { statuses } = TABS[tab];

  const set = (key: string, value: string) => setParams((old) => {
    const next = new URLSearchParams(old);
    if (value) next.set(key, value);
    else next.delete(key);
    if (key !== "offset") next.delete("offset");
    return next;
  }, { replace: key !== "offset" });

  const [text, setText] = useState(get("q"));
  useEffect(() => {
    if (text === get("q")) return;
    const timer = setTimeout(() => set("q", text.trim()), 250);
    return () => clearTimeout(timer);
  });

  const query = new URLSearchParams({
    sort, order: sort === "name" || sort === "refresh_due_at" ? "asc" : "desc",
    limit: String(LIMIT), offset: String(offset),
  });
  for (const s of statuses) query.append("status", s);
  if (tab === "imported") query.set("imported", "true");
  // Listed companies wait for nothing, so they are not in progress.
  if (tab === "progress") query.set("imported", "false");
  if (get("q")) query.set("q", get("q"));

  const list = useQuery({
    queryKey: ["organizations", query.toString()],
    queryFn: () => api.get<Paginated<OrganizationSummary>>(`/api/organizations?${query}`),
    placeholderData: keepPreviousData,
  });
  const stats = useQuery({
    queryKey: ["stats"], queryFn: () => api.get<DashboardStats>("/api/stats"),
  });
  const s = stats.data;
  const count: Record<TabId, number | undefined> = {
    match: s && s.organizations_qualified + s.organizations_active,
    imported: s?.organizations_imported,
    progress: s && s.organizations_discovered - s.organizations_imported_waiting,
    rejected: s?.organizations_rejected,
    all: s?.organizations_total,
  };
  const exportQuery = new URLSearchParams({ status: statuses.join(",") || "all" });
  if (get("q")) exportQuery.set("q", get("q"));
  if (query.has("imported")) exportQuery.set("imported", query.get("imported")!);

  return (
    <>
      <div className="head">
        <h1>{count.match === undefined ? "Companies" : `${count.match.toLocaleString("en-US")} companies fit your scoring`}</h1>
        <div className="acts">
          <Link className="btn" to="/companies/import">Import a list</Link>
          <a className="btn line" href={`/api/export/companies.csv?${exportQuery}`} download>Export companies as CSV</a>
        </div>
      </div>
      <Tabs<TabId> label="Company state" value={tab} onPick={(t) => set("tab", t === "match" ? "" : t)}
        items={(Object.keys(TABS) as TabId[]).map((id) => ({ id, label: TABS[id].label, count: count[id] }))} />
      <div className="panel">
        <div className="row" style={{ gap: 12, marginBottom: 12 }}>
          <Field id="cq" label="Search" w="320px">
            <input id="cq" type="search" value={text} placeholder="Company or website"
              onChange={(e) => setText(e.target.value)} />
          </Field>
          <Field id="csort" label="Sort by" w="200px">
            <select id="csort" value={sort} onChange={(e) => set("sort", e.target.value)}>
              <option value="icp_score">Best fit</option>
              <option value="name">Name</option>
              <option value="refresh_due_at">Next check</option>
              <option value="first_seen_at">Newest</option>
              <option value="employee_count">Largest</option>
            </select>
          </Field>
        </div>
        {list.isError ? <Failed error={list.error} what="Companies" />
          : list.isLoading ? <Loading what="companies" />
          : list.data!.items.length === 0 ? <p className="state">No company here{get("q") ? " matches that search" : ""}.</p>
          : (
            <>
              <div className="scroll">
                <table className="wide-table cards">
                  <thead>
                    <tr>
                      {[["Company", 24], ["Country", 13], ["Fit", 7],
                        [tab === "rejected" ? "Why it was rejected" : "Buyers by what blocks them", 22],
                        ["Company mailbox", 24], ["Next check", 10]].map(
                        ([t, w]) => <th key={t} scope="col" style={{ width: `${w}%` }}>{t}</th>)}
                    </tr>
                  </thead>
                  <tbody>{list.data!.items.map((c) => <Row key={c.id} c={c} all={tab === "all"} />)}</tbody>
                </table>
              </div>
              <Pager total={list.data!.total} limit={LIMIT} offset={offset} what="companies"
                onMove={(o) => { set("offset", o ? String(o) : ""); window.scrollTo(0, 0); }} />
            </>
          )}
      </div>
    </>
  );
}

export function BuyerMinis({ counts }: { counts: OrganizationSummary["buyers_by_blocker"] }) {
  const present = GROUPS.filter((g) => counts[g] > 0);
  if (!present.length) return <span className="small">No buyers yet</span>;
  return (
    <div className="minis">
      {present.map((g) => (
        <span key={g} className={`mini ${BLOCKERS[g].css}`} title={BLOCKERS[g].title}>
          {counts[g]}<span className="sr"> {BLOCKERS[g].title}</span>
        </span>
      ))}
    </div>
  );
}

function Row({ c, all }: { c: OrganizationSummary; all: boolean }) {
  const mail = safeMailto(c.contact_email);
  return (
    <tr>
      <th scope="row">
        <Link to={`/companies/${c.id}`} className="strong">{c.canonical_name}</Link>
        <div className="small">{c.primary_domain ?? "No website confirmed"}</div>
        {all && !c.primary_domain && c.status === "discovered" ? <div className="small muted">On your list</div> : all ? <div className="small muted">{orgStatusWord(c.status)}</div> : null}
      </th>
      <td data-l="Country">{country(c.country_code) || "Not known"}</td>
      <td data-l="Fit">{c.icp_score === null ? "–" : Math.round(c.icp_score)}</td>
      <td data-l={c.status === "rejected" ? "Why" : "Buyers"}>{c.status === "rejected" ? c.rejected_because ?? "Scored too low" : <BuyerMinis counts={c.buyers_by_blocker} />}</td>
      <td data-l="Mailbox">{c.contact_email ? (mail ? <a href={mail}>{c.contact_email}</a> : c.contact_email) : "None"}</td>
      <td data-l="Next check">{c.refresh_due_at ? due(c.refresh_due_at) : "Not planned"}</td>
    </tr>
  );
}

/** "3 days ago" for a check that has not happened reads as if it had. */
export function due(iso: string): string {
  return new Date(iso).getTime() <= Date.now() ? "Due now" : ago(iso);
}
