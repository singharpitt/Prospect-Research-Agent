/**
 * Overview.
 *
 * A strip of numbers rather than a grid of cards: the operator wants the whole
 * state of the system in one glance, and cards would spend most of the screen
 * on padding.
 */

import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";

import { api, type CoverageReport, type DashboardStats } from "../lib/api";
import { bytes, duration, num, percent } from "../lib/format";
import { ErrorBox, Loading, Section, Stat } from "../components/primitives";

export default function Dashboard() {
  const { data, isPending, isError, error } = useQuery({
    queryKey: ["stats"],
    queryFn: () => api.get<DashboardStats>("/api/stats"),
    refetchInterval: 15_000,
  });

  if (isPending) return <Loading what="overview" />;
  if (isError)
    return (
      <div className="pad">
        <ErrorBox error={error} />
      </div>
    );

  const qualificationRate =
    data.organizations_total > 0
      ? (data.organizations_qualified + data.organizations_active) /
        data.organizations_total
      : null;

  const dedupRate =
    data.raw_documents + data.deduplicated_fetches > 0
      ? data.deduplicated_fetches /
        (data.raw_documents + data.deduplicated_fetches)
      : null;

  const backlog = data.queue.reduce((sum, q) => sum + q.pending, 0);
  const dead = data.queue.reduce((sum, q) => sum + q.dead, 0);

  return (
    <>
      <div className="stats">
        <Stat
          label="Organizations"
          value={num(data.organizations_total)}
          sub={`${num(data.organizations_discovered)} awaiting enrichment`}
        />
        <Stat
          label="Qualified"
          value={num(data.organizations_qualified + data.organizations_active)}
          sub={
            qualificationRate !== null
              ? `${percent(qualificationRate, 1)} of discovered`
              : undefined
          }
        />
        <Stat
          label="Domains verified"
          value={num(data.domains_verified)}
          sub="resolved and serving content"
        />
        <Stat
          label="Buyers"
          value={num(data.buyers_total)}
          sub={`${num(data.emails_deliverable)} deliverable emails`}
        />
        <Stat
          label="Evidence"
          value={num(data.evidence_rows)}
          sub={`${num(data.raw_documents)} raw documents`}
        />
        <Stat
          label="Evidence stored"
          value={bytes(data.raw_bytes)}
          sub={
            dedupRate !== null
              ? `${percent(dedupRate)} of fetches deduplicated`
              : undefined
          }
        />
      </div>

      <div className="pad">
        {data.hosts_banned > 0 || dead > 0 || data.merge_reviews_pending > 0 ? (
          <div className="banner warn">
            <strong>Needs attention.</strong>{" "}
            {data.hosts_banned > 0 ? (
              <>
                <Link to="/crawl">{data.hosts_banned} host(s) banned</Link>.{" "}
              </>
            ) : null}
            {dead > 0 ? <>{dead} job(s) exhausted their retries. </> : null}
            {data.merge_reviews_pending > 0 ? (
              <Link to="/quality">
                {data.merge_reviews_pending} merge decision(s) awaiting review
              </Link>
            ) : null}
          </div>
        ) : null}

        <div
          style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 24 }}
        >
          <Section title="Pipeline">
            {data.queue.length === 0 ? (
              <div style={{ color: "var(--text-faint)", fontSize: 'var(--fs-small)' }}>
                Queue is empty. Start a run from{" "}
                <Link to="/sources">Sources</Link>.
              </div>
            ) : (
              <table className="data">
                <thead>
                  <tr>
                    <th>Job type</th>
                    <th className="num" style={{ width: 80 }}>
                      Pending
                    </th>
                    <th className="num" style={{ width: 80 }}>
                      Running
                    </th>
                    <th className="num" style={{ width: 70 }}>
                      Dead
                    </th>
                    <th className="num" style={{ width: 90 }}>
                      Oldest
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {data.queue.map((q) => (
                    <tr key={q.job_type}>
                      <td className="mono">{q.job_type}</td>
                      <td className="num">{num(q.pending)}</td>
                      <td className="num">{num(q.running)}</td>
                      <td
                        className="num"
                        style={{ color: q.dead > 0 ? "var(--bad)" : undefined }}
                      >
                        {q.dead || "—"}
                      </td>
                      <td className="num">
                        {duration(q.oldest_pending_age_seconds)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
            <div style={{ fontSize: 'var(--fs-small)', color: "var(--text-faint)", marginTop: 6 }}>
              {num(backlog)} job(s) queued.
            </div>
          </Section>

          <Section title="Prospect field coverage">
            {/* Completeness and contactability are different questions and are
                shown as such. A record can be rich and unreachable, or
                reachable and thin, and one number would hide both. */}
            <CoveragePanel />
          </Section>

          <Section title="Funnel">
            {/* The chain the product is actually judged on. Organizations are
                an input; the last row is the output, and the percentages
                between them are where the work is. */}
            {(() => {
              const stages: [string, number][] = [
                ["Qualified organizations", data.organizations_qualified],
                ["Buyers identified", data.buyers_total],
                ["Contact candidates", data.contact_candidates],
                ["Usable contacts", data.usable_contacts],
                ["Accepted prospects", data.prospects_accepted],
              ];
              const top = Math.max(1, ...stages.map(([, v]) => v));
              return (
                <table className="data funnel">
                  <tbody>
                    {stages.map(([label, value], i) => {
                      const prev = i > 0 ? stages[i - 1][1] : null;
                      const pct = prev && prev > 0 ? (value / prev) * 100 : null;
                      return (
                        <tr key={label} className={i === stages.length - 1 ? "is-output" : ""}>
                          <td>{label}</td>
                          <td className="num" style={{ width: 78 }}>
                            {num(value)}
                          </td>
                          <td className="num muted small" style={{ width: 66 }}>
                            {pct === null ? "" : `${pct.toFixed(0)}%`}
                          </td>
                          <td style={{ width: 110 }}>
                            <span className="score tier-b">
                              <span className="bar">
                                <i style={{ width: `${Math.min(100, (value / top) * 100)}%` }} />
                              </span>
                            </span>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              );
            })()}
            <div className="conversion-row">
              <Stat
                label="Buyer → contact"
                value={`${data.buyer_to_contact_pct}%`}
                sub="a buyer we can actually reach"
                alert={data.buyer_to_contact_pct < 20}
              />
              <Stat
                label="Buyer → accepted"
                value={`${data.buyer_to_accepted_pct}%`}
                sub="the end-to-end rate"
                alert={data.buyer_to_accepted_pct < 20}
              />
            </div>
          </Section>
        </div>
      </div>
    </>
  );
}


function CoveragePanel() {
  const coverage = useQuery({
    queryKey: ["coverage"],
    queryFn: () => api.get<CoverageReport>("/api/coverage"),
  });

  if (coverage.isLoading) return <div className="muted small">Measuring…</div>;
  const report = coverage.data;
  if (!report || report.total_buyers === 0) {
    return <div className="muted small">No buyers yet.</div>;
  }

  return (
    <>
      {/* The headline is the usable count. A buyer reachable through their
          employer's mailbox is a record we can sell, not a failure — the old
          layout flagged that state as an alert above 50%, which made 88 usable
          prospects read as the system being broken. */}
      <div className="coverage-split">
        <Stat
          label="Useful human prospects"
          value={String(report.useful_prospects)}
          sub={`${report.useful_prospect_pct}% of ${report.total_buyers} buyers · person, role, company, domain, evidence, a way to reach them`}
        />
      </div>

      <div className="coverage-split">
        <Stat
          label="Direct person contact"
          value={String(report.direct_contact_prospects)}
          sub={`${report.direct_person_contact_pct}% · reachable as an individual`}
        />
        <Stat
          label="Company contact"
          value={String(report.company_contact_prospects)}
          sub={`${report.company_contact_only_pct}% · named buyer, company mailbox or phone`}
        />
        <Stat
          label="No contact"
          value={String(report.no_contact_prospects)}
          sub={`${report.no_contact_pct}% · no route found`}
          alert={report.no_contact_pct > 25}
        />
      </div>

      <div className="coverage-grid">
        {report.fields.map((f) => (
          <div className="coverage-row" key={f.field}>
            <span className="cov-name" title={
              f.inferred > 0
                ? `${f.observed} observed, ${f.inferred} inferred`
                : `${f.observed} observed`
            }>
              {f.field.replace(/_/g, " ")}
            </span>
            <span className="cov-n">{f.populated}/{report.total_buyers}</span>
            <span className="cov-bar">
              <i
                className={
                  f.coverage_pct === 0 ? "is-empty" : f.coverage_pct < 25 ? "is-low" : ""
                }
                style={{ width: `${Math.max(f.coverage_pct, f.coverage_pct > 0 ? 2 : 0)}%` }}
              />
            </span>
            <span className="cov-pct">{f.coverage_pct}%</span>
          </div>
        ))}
      </div>
    </>
  );
}
