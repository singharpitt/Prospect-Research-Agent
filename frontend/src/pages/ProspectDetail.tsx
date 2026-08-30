/**
 * One prospect, and the chain of reasoning behind it.
 *
 * The page answers two questions the product exists to answer:
 *   — why do we believe this person works here and holds this role?
 *   — why do we believe this contact reaches them?
 *
 * Acceptance criteria are shown as pass/fail with their own wording rather
 * than summarised into a score, because "not accepted" is only actionable if
 * you can see *which* part failed.
 */

import { Link, useParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";

import { api, type ProspectDetail as Detail, type ProspectEvidence } from "../lib/api";
import { absolute, ago, flag, num, percent, safeHref, safeMailto, safeTel } from "../lib/format";
import {
  Empty, ErrorBox, Loading, Pill, Section, VerificationPill,
} from "../components/primitives";

const STATUS_TONE: Record<string, "ok" | "warn" | "bad" | "info" | "neutral"> = {
  accepted: "ok", missing_contact: "warn", insufficient_evidence: "info",
  rejected: "bad", suppressed: "neutral", pending: "neutral",
};

function EvidenceList({ rows, empty }: { rows: ProspectEvidence[]; empty: string }) {
  if (!rows.length) return <Empty>{empty}</Empty>;
  return (
    <>
      {rows.map((e) => (
        <div key={e.id} className="evidence">
          <div className="head">
            <span className="attr">{e.attribute}</span>
            <VerificationPill state={e.verification_state} />
          </div>
          <div className="val">
            {e.value ?? (e.value_json ? JSON.stringify(e.value_json).slice(0, 240) : "—")}
          </div>
          <div className="prov">
            <span>
              source <strong>{e.source ?? "unattributed"}</strong>
              {e.source_trust !== null ? ` (trust ${e.source_trust.toFixed(2)})` : ""}
            </span>
            <span>confidence {percent(e.confidence)}</span>
            <span>{e.collector}@{e.collector_version}</span>
            <span title={absolute(e.observed_at)}>{ago(e.observed_at)}</span>
            {e.observation_count > 1 ? <span>seen {e.observation_count}×</span> : null}
          </div>
          {e.source_url ? (
            <div style={{ marginTop: 3 }}>
              <a href={safeHref(e.source_url)} target="_blank" rel="noreferrer noopener"
                 style={{ fontSize: "var(--fs-small)" }}>
                {e.source_url.slice(0, 72)} ↗
              </a>
            </div>
          ) : null}
        </div>
      ))}
    </>
  );
}

export default function ProspectDetail() {
  const { id } = useParams<{ id: string }>();

  const { data, isPending, isError, error } = useQuery({
    queryKey: ["prospect", id],
    queryFn: () => api.get<Detail>(`/api/prospects/${id}`),
    enabled: Boolean(id),
  });

  if (isPending) return <Loading what="prospect" />;
  if (isError) return <div className="pad"><ErrorBox error={error} /></div>;

  const p = data;
  const criteria = Object.entries(p.acceptance_reasons?.criteria ?? {});
  const failures = p.acceptance_reasons?.blocking_failures ?? [];

  return (
    <div className="detail">
      <div className="left">
        <div className="crumb"><Link to="/prospects">Prospects</Link> /</div>
        <h2 style={{ margin: "0 0 4px", fontSize: 22, letterSpacing: "-0.02em" }}>
          {p.full_name}
        </h2>
        <div style={{ color: "var(--text-muted)", marginBottom: 12 }}>
          {p.title ?? "role unknown"} ·{" "}
          <Link to={`/organizations/${p.organization_id}`}>{p.company_name}</Link>
          {p.country_code ? <> · {flag(p.country_code)} {p.country_code}</> : null}
        </div>

        <div style={{ display: "flex", gap: 8, alignItems: "center", marginBottom: 18, flexWrap: "wrap" }}>
          <Pill tone={STATUS_TONE[p.status] ?? "neutral"}>{p.status.replace(/_/g, " ")}</Pill>
          <span style={{ color: "var(--text-muted)" }}>
            confidence <strong>{percent(p.confidence)}</strong>
          </span>
          <span style={{ color: "var(--text-muted)" }}>
            fit <strong>{percent(p.buyer_relevance)}</strong>
          </span>
          <span style={{ color: "var(--text-muted)" }}>{p.buyer_tier.replace("_", " ")}</span>
        </div>

        {failures.length ? (
          <div className="banner warn">
            <strong>Not shippable yet.</strong> Blocked on{" "}
            {failures.map((f) => f.replace(/\./g, " · ")).join(", ")}.
          </div>
        ) : null}

        <Section title="How to reach them">
          {!p.emails.length && !p.phone && !p.booking_url ? (
            <Empty>
              No contact path found. This is a gap enrichment can close, not a
              judgement about the person.
            </Empty>
          ) : (
            <>
              {p.emails.length ? (
                <table className="data" style={{ marginBottom: 10 }}>
                  <thead>
                    <tr>
                      <th>Address</th>
                      <th style={{ width: 130 }}>State</th>
                      <th style={{ width: 150 }}>How obtained</th>
                      <th style={{ width: 100 }} className="num">Confidence</th>
                    </tr>
                  </thead>
                  <tbody>
                    {p.emails.map((e) => (
                      <tr key={e.address}>
                        <td className="mono">
                          <a href={safeMailto(e.address)}>{e.address}</a>
                        </td>
                        <td>{e.status}</td>
                        <td>
                          {e.acquisition === "pattern_inferred" ? (
                            <span style={{ color: "var(--warn)" }}
                                  title={`Generated from the pattern ${e.pattern_used ?? ""} — never seen directly`}>
                              inferred{e.pattern_used ? ` · ${e.pattern_used}` : ""}
                            </span>
                          ) : (
                            <span style={{ color: "var(--ok)" }}>{e.acquisition}</span>
                          )}
                        </td>
                        <td className="num">{percent(e.confidence)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              ) : null}
              <dl className="kv">
                {p.phone ? (<><dt>Phone</dt><dd><a href={safeTel(p.phone)} className="mono">{p.phone}</a></dd></>) : null}
                {p.booking_url ? (
                  <><dt>Scheduling link</dt>
                    <dd>
                      <a href={safeHref(p.booking_url)} target="_blank" rel="noreferrer noopener">
                        {p.booking_url}
                      </a>
                      <div style={{ color: "var(--text-faint)", fontSize: "var(--fs-small)" }}>
                        published by this person — a narrower channel than email,
                        but one they chose
                      </div>
                    </dd></>
                ) : null}
                {p.linkedin_url ? (
                  <><dt>LinkedIn</dt>
                    <dd><a href={safeHref(p.linkedin_url)} target="_blank" rel="noreferrer noopener">{p.linkedin_url}</a></dd></>
                ) : null}
                {p.company_email ? (<><dt>Company mailbox</dt><dd className="mono">{p.company_email}</dd></>) : null}
                {p.company_address ? (<><dt>Address</dt><dd>{p.company_address}</dd></>) : null}
              </dl>
            </>
          )}
        </Section>

        <Section title="Organization">
          <dl className="kv">
            <dt>Company</dt>
            <dd><Link to={`/organizations/${p.organization_id}`}>{p.company_name}</Link></dd>
            <dt>Domain</dt>
            <dd>{p.domain ? <a href={safeHref(`https://${p.domain}`)} target="_blank" rel="noreferrer noopener" className="mono">{p.domain} ↗</a> : "—"}</dd>
            <dt>Industry</dt><dd>{p.industry ?? "—"}</dd>
            <dt>Size</dt><dd>{p.size_band ?? "unknown"}{p.employee_count ? ` · ${num(p.employee_count)} employees` : ""}</dd>
            <dt>ICP score</dt><dd>{p.icp_score ?? "—"}</dd>
            <dt>Discovered via</dt><dd className="mono">{p.origin_source_key ?? "—"}</dd>
          </dl>
        </Section>

        <Section title="Why we believe this person works here">
          <EvidenceList
            rows={p.person_evidence}
            empty="No person-level evidence. Without it the relationship cannot be defended."
          />
        </Section>

        <Section title="Why this organization is in scope">
          <EvidenceList rows={p.organization_evidence} empty="No organization evidence recorded." />
        </Section>
      </div>

      <div className="right">
        <Section title="Acceptance">
          <div className="reason-tree">
            {criteria.map(([key, c]) => (
              <div className="row" key={key}>
                <span className="k">
                  <span style={{ color: c.passed ? "var(--ok)" : c.blocking ? "var(--bad)" : "var(--warn)", marginRight: 6 }}>
                    {c.passed ? "✓" : "✗"}
                  </span>
                  {key.replace(/\./g, " · ")}
                </span>
                <span className="v" style={{ color: "var(--text-muted)", textAlign: "right", maxWidth: 230 }}>
                  {c.detail}
                </span>
              </div>
            ))}
          </div>
        </Section>

        <Section title="Confidence">
          {/* Four axes, not one number: "unsure they work here" and "unsure
              this address reaches them" call for different follow-up. */}
          <div className="reason-tree">
            {[
              ["organization", p.organization_confidence, "Is this a real, qualified company?"],
              ["identity", p.identity_confidence, "Is this a real person, associated with it?"],
              ["role", p.role_confidence, "Do they hold a role with buying authority?"],
              ["contact", p.contact_confidence, "Can we actually reach them?"],
            ].map(([label, value, help]) => (
              <div className="row" key={String(label)} title={String(help)}>
                <span className="k">{String(label)}</span>
                <span className="v" style={{ display: "flex", gap: 8, alignItems: "center" }}>
                  <span className="score tier-b" style={{ width: 60 }}>
                    <span className="bar">
                      <i style={{ width: `${Math.max(2, Number(value) * 100)}%` }} />
                    </span>
                  </span>
                  {percent(Number(value))}
                </span>
              </div>
            ))}
            <div className="row" style={{ fontWeight: 600, borderTop: "1px solid var(--border)" }}>
              <span className="k">overall</span>
              <span className="v">{percent(p.confidence)}</span>
            </div>
          </div>
        </Section>

        <Section title="Freshness">
          <dl className="kv" style={{ gridTemplateColumns: "120px 1fr" }}>
            <dt>Last checked</dt><dd title={absolute(p.last_evaluated_at)}>{ago(p.last_evaluated_at)}</dd>
            <dt>First accepted</dt><dd title={absolute(p.first_accepted_at)}>{ago(p.first_accepted_at)}</dd>
            <dt>Next review</dt><dd title={absolute(p.refresh_due_at)}>{ago(p.refresh_due_at)}</dd>
            <dt>Evidence rows</dt><dd>{num(p.evidence_count)}</dd>
          </dl>
        </Section>
      </div>
    </div>
  );
}
