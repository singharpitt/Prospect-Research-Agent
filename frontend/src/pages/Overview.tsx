/**
 * Overview — the "understand it at a glance" page.
 *
 * Four things, in the order the operator asked for them: the funnel (where
 * prospects are won and lost), yield per source (which sources actually pay
 * off per request), recent activity (is the pipeline alive), and data-quality
 * coverage (what is known and what is missing).
 */

import { useQuery } from "@tanstack/react-query";

import {
  api,
  type CoverageReport,
  type DashboardStats,
  type SourceOut,
} from "../lib/api";
import { bytes, num, percent, ago } from "../lib/format";
import { ErrorBox, Loading, Section, Stat } from "../components/primitives";

/** One stage of a funnel: a labelled bar whose width is its share of the top. */
function FunnelRow({
  label,
  value,
  top,
  tone = "accent",
  note,
}: {
  label: string;
  value: number;
  top: number;
  tone?: "accent" | "ok";
  note?: string;
}) {
  const pct = top > 0 ? Math.max(1, Math.round((value / top) * 100)) : 0;
  return (
    <div className="funnel-row">
      <div className="funnel-head">
        <span className="funnel-label">{label}</span>
        <span className="funnel-val">
          {num(value)}
          <span className="funnel-pct">{top > 0 ? `${pct}%` : ""}</span>
        </span>
      </div>
      <div className="funnel-track">
        <i className={`funnel-fill ${tone}`} style={{ width: `${pct}%` }} />
      </div>
      {note ? <div className="funnel-note">{note}</div> : null}
    </div>
  );
}

function Funnel({ title, rows }: { title: string; rows: { label: string; value: number; tone?: "accent" | "ok"; note?: string }[] }) {
  const top = rows.length ? rows[0].value : 0;
  return (
    <div className="card funnel">
      <div className="card-title">{title}</div>
      {rows.map((r) => (
        <FunnelRow key={r.label} label={r.label} value={r.value} top={top} tone={r.tone} note={r.note} />
      ))}
    </div>
  );
}

export default function Overview() {
  const stats = useQuery({
    queryKey: ["stats"],
    queryFn: () => api.get<DashboardStats>("/api/stats"),
    refetchInterval: 15_000,
  });
  const coverage = useQuery({
    queryKey: ["coverage"],
    queryFn: () => api.get<CoverageReport>("/api/coverage"),
  });
  const sources = useQuery({
    queryKey: ["sources"],
    queryFn: () => api.get<SourceOut[]>("/api/sources"),
  });

  if (stats.isLoading) return <Loading what="overview" />;
  if (stats.isError) return <ErrorBox error={stats.error} />;
  const s = stats.data!;

  const companyFunnel = [
    { label: "Discovered", value: s.organizations_total },
    { label: "Domain verified", value: s.domains_verified },
    { label: "Qualified", value: s.organizations_qualified + s.organizations_active },
  ];
  const peopleFunnel = [
    { label: "Buyers found", value: s.buyers_total },
    { label: "Any contact", value: s.contact_candidates },
    { label: "Usable contact", value: s.usable_contacts },
    { label: "Accepted", value: s.prospects_accepted, tone: "ok" as const },
  ];

  const queueInFlight = s.queue.reduce((n, q) => n + q.pending + q.running, 0);
  const deadJobs = s.queue.reduce((n, q) => n + q.dead, 0);

  // Yield: sources that have produced at least one organization, best first.
  const rankedSources = (sources.data ?? [])
    .filter((src) => src.organizations_created > 0)
    .sort((a, b) => b.prospects_accepted - a.prospects_accepted);
  const maxAccepted = Math.max(1, ...rankedSources.map((x) => x.prospects_accepted));

  return (
    <div className="page">
      {/* --- Headline numbers ------------------------------------------- */}
      <div className="stat-row">
        <Stat label="Accepted prospects" value={num(s.prospects_accepted)}
          sub={`${percent(s.buyer_to_accepted_pct / 100)} of buyers`} />
        <Stat label="Useful prospects"
          value={num(coverage.data?.useful_prospects ?? s.prospects_total)}
          sub="named buyer + a contact route" />
        <Stat label="Qualified companies" value={num(s.organizations_qualified + s.organizations_active)}
          sub={`${num(s.organizations_total)} discovered`} />
        <Stat label="Buyers" value={num(s.buyers_total)}
          sub={`${num(s.usable_contacts)} reachable`} />
      </div>

      {/* --- The funnel -------------------------------------------------- */}
      <Section title="The funnel">
        <div className="grid-2">
          <Funnel title="Companies" rows={companyFunnel} />
          <Funnel title="People" rows={peopleFunnel} />
        </div>
      </Section>

      {/* --- Yield per source ------------------------------------------- */}
      <Section title="Yield by source">
        {sources.isLoading ? (
          <Loading what="sources" />
        ) : rankedSources.length === 0 ? (
          <div className="empty">No source has produced an organization yet.</div>
        ) : (
          <div className="card">
            <table className="yield-table">
              <thead>
                <tr>
                  <th>Source</th>
                  <th className="num">Orgs</th>
                  <th className="num">Buyers</th>
                  <th className="num">Accepted</th>
                  <th className="num">Acc/org</th>
                  <th>Accepted</th>
                </tr>
              </thead>
              <tbody>
                {rankedSources.map((src) => (
                  <tr key={src.key}>
                    <td>{src.name}</td>
                    <td className="num">{num(src.organizations_created)}</td>
                    <td className="num">{num(src.buyers_found)}</td>
                    <td className="num">{num(src.prospects_accepted)}</td>
                    <td className="num">
                      {src.accepted_per_organization != null
                        ? src.accepted_per_organization.toFixed(2)
                        : "—"}
                    </td>
                    <td>
                      <span className="yield-bar">
                        <i style={{ width: `${(src.prospects_accepted / maxAccepted) * 100}%` }} />
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Section>

      <div className="grid-2">
        {/* --- Recent activity ------------------------------------------ */}
        <Section title="Pipeline activity">
          <div className="card activity">
            <div className="activity-row">
              <span>Jobs in flight</span>
              <span className="num">{num(queueInFlight)}</span>
            </div>
            <div className={`activity-row${deadJobs ? " bad" : ""}`}>
              <span>Dead jobs</span>
              <span className="num">{num(deadJobs)}</span>
            </div>
            <div className={`activity-row${s.hosts_banned ? " warn" : ""}`}>
              <span>Hosts banned</span>
              <span className="num">{num(s.hosts_banned)}</span>
            </div>
            <div className={`activity-row${s.merge_reviews_pending ? " warn" : ""}`}>
              <span>Merge reviews pending</span>
              <span className="num">{num(s.merge_reviews_pending)}</span>
            </div>
            <div className="activity-row">
              <span>Pages stored</span>
              <span className="num">{num(s.raw_documents)} · {bytes(s.raw_bytes)}</span>
            </div>
            <div className="activity-sep" />
            {(sources.data ?? [])
              .filter((src) => src.last_run_at)
              .sort((a, b) => (b.last_run_at! > a.last_run_at! ? 1 : -1))
              .slice(0, 4)
              .map((src) => (
                <div className="activity-row subtle" key={src.key}>
                  <span>{src.name} last run</span>
                  <span className="num" title={src.last_run_at ?? ""}>{ago(src.last_run_at)}</span>
                </div>
              ))}
          </div>
        </Section>

        {/* --- Data quality --------------------------------------------- */}
        <Section title="Data coverage">
          {coverage.isLoading ? (
            <Loading what="coverage" />
          ) : coverage.isError ? (
            <ErrorBox error={coverage.error} />
          ) : (
            <div className="card">
              <div className="cov-sub">
                {num(coverage.data!.total_buyers)} buyers ·{" "}
                {percent(coverage.data!.direct_person_contact_pct / 100)} directly reachable
              </div>
              {coverage.data!.fields.map((f) => (
                <div className="cov-line" key={f.field}>
                  <span className="cov-field">{f.field}</span>
                  <span className="cov-track">
                    <i style={{ width: `${f.coverage_pct}%` }} />
                  </span>
                  <span className="cov-num">{f.coverage_pct.toFixed(0)}%</span>
                </div>
              ))}
            </div>
          )}
        </Section>
      </div>
    </div>
  );
}
