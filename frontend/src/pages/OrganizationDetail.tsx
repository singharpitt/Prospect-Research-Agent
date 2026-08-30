/**
 * The record detail view.
 *
 * Its job is to answer one question: **why does the platform believe this?**
 * Every value shown is paired with the source that asserted it, how confident
 * that observation was, and whether anything corroborates or contradicts it.
 * The evidence panel is the point of the page, not an appendix to it.
 */

import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";

import {
  api,
  type EvidenceOut,
  type OrganizationDetail as OrgDetail,
  type Paginated,
} from "../lib/api";
import { absolute, ago, flag, num, percent, safeHref, safeMailto, safeTel } from "../lib/format";
import {
  Empty,
  ErrorBox,
  Loading,
  Score,
  Section,
  StatusPill,
  VerificationPill,
} from "../components/primitives";

export default function OrganizationDetail() {
  const { id } = useParams<{ id: string }>();
  const [showSuperseded, setShowSuperseded] = useState(false);

  const org = useQuery({
    queryKey: ["organization", id],
    queryFn: () => api.get<OrgDetail>(`/api/organizations/${id}`),
    enabled: Boolean(id),
  });

  const evidence = useQuery({
    queryKey: ["evidence", id, showSuperseded],
    queryFn: () =>
      api.get<Paginated<EvidenceOut>>(
        `/api/organizations/${id}/evidence?limit=200&current_only=${!showSuperseded}`,
      ),
    enabled: Boolean(id),
  });

  if (org.isPending) return <Loading what="organization" />;
  if (org.isError)
    return (
      <div className="pad">
        <ErrorBox error={org.error} />
      </div>
    );

  const o = org.data;
  const gates = o.icp_reasons?.gates ?? {};
  const weights = o.icp_reasons?.weights ?? {};
  const failedGate = Object.entries(gates).find(([, v]) => v.startsWith("failed"));

  return (
    <div className="detail">
      <div className="left">
        <div className="crumb">
          <Link to="/prospects">Prospects</Link> /
        </div>
        <h2 style={{ margin: "0 0 4px", fontSize: 'calc(var(--fs-stat) - 2px)', letterSpacing: "-0.02em" }}>
          {o.canonical_name}
        </h2>
        <div
          style={{
            display: "flex",
            gap: 8,
            alignItems: "center",
            marginBottom: 16,
            flexWrap: "wrap",
          }}
        >
          <StatusPill status={o.status} />
          <Score value={o.icp_score} tier={o.icp_tier} />
          {o.primary_domain ? (
            <a
              className="mono"
              href={safeHref(`https://${o.primary_domain}`)}
              target="_blank"
              rel="noreferrer noopener"
            >
              {o.primary_domain} ↗
            </a>
          ) : (
            <span style={{ color: "var(--text-faint)" }}>no verified domain</span>
          )}
          {o.country_code ? (
            <span>
              {flag(o.country_code)} {o.country_code}
            </span>
          ) : null}
        </div>

        {o.merged_into_id ? (
          <div className="banner warn">
            This record was merged into{" "}
            <Link to={`/organizations/${o.merged_into_id}`}>another organization</Link>.
            It is retained so the merge stays auditable and reversible.
          </div>
        ) : null}

        {failedGate ? (
          <div className="banner bad">
            <strong>Rejected by ICP.</strong> {failedGate[0]}: {failedGate[1]}
          </div>
        ) : null}

        <Section title="Identity">
          <dl className="kv">
            <dt>Canonical name</dt>
            <dd>{o.canonical_name}</dd>
            {o.description ? (
              <>
                <dt>Description</dt>
                <dd>{o.description}</dd>
              </>
            ) : null}
            <dt>Industry</dt>
            <dd>{o.industry ?? "—"}</dd>
            <dt>Employees</dt>
            <dd>{num(o.employee_count)}</dd>
            <dt>First seen</dt>
            <dd title={absolute(o.first_seen_at)}>{ago(o.first_seen_at)}</dd>
            <dt>Last seen</dt>
            <dd title={absolute(o.last_seen_at)}>{ago(o.last_seen_at)}</dd>
            <dt>Next refresh</dt>
            <dd title={absolute(o.refresh_due_at)}>
              {ago(o.refresh_due_at)} · every {o.refresh_interval_days}d
            </dd>
          </dl>

          {o.names.length > 1 ? (
            <div style={{ marginTop: 10 }}>
              <div style={{ fontSize: 'var(--fs-small)', color: "var(--text-muted)", marginBottom: 4 }}>
                Also known as
              </div>
              {o.names
                .filter((n) => n.name !== o.canonical_name)
                .map((n) => (
                  <span key={n.name} style={{ marginRight: 8 }}>
                    {n.name}{" "}
                    <span style={{ color: "var(--text-faint)", fontSize: 'var(--fs-small)' }}>
                      ({n.name_type})
                    </span>
                  </span>
                ))}
            </div>
          ) : null}
        </Section>

        <Section title="How to reach them">
          {!o.phone && !o.contact_email && !o.headquarters_address ? (
            <Empty>
              No contact details found yet. They are extracted from the
              company's own contact and about pages.
            </Empty>
          ) : (
            <dl className="kv">
              {o.phone ? (
                <>
                  <dt>Phone</dt>
                  <dd>
                    <a href={safeTel(o.phone)} className="mono">
                      {o.phone}
                    </a>
                    {o.phone_country ? (
                      <span style={{ color: "var(--text-faint)", marginLeft: 8 }}>
                        {flag(o.phone_country)} {o.phone_country}
                      </span>
                    ) : null}
                  </dd>
                </>
              ) : null}
              {o.contact_email ? (
                <>
                  <dt>Company mailbox</dt>
                  <dd>
                    <a href={safeMailto(o.contact_email)} className="mono">
                      {o.contact_email}
                    </a>
                  </dd>
                </>
              ) : null}
              {o.headquarters_address ? (
                <>
                  <dt>Address</dt>
                  <dd>{o.headquarters_address}</dd>
                </>
              ) : null}
            </dl>
          )}
        </Section>

        <Section title={`Domains (${o.domains.length})`}>
          {o.domains.length === 0 ? (
            <Empty>No domains proposed yet.</Empty>
          ) : (
            <table className="data">
              <thead>
                <tr>
                  <th>Hostname</th>
                  <th style={{ width: 130 }}>Status</th>
                  <th style={{ width: 70 }} className="num">
                    HTTP
                  </th>
                  <th>Title</th>
                  <th style={{ width: 90 }} className="num">
                    Confidence
                  </th>
                </tr>
              </thead>
              <tbody>
                {o.domains.map((d) => (
                  <tr key={d.id}>
                    <td className="mono">
                      {d.is_primary ? <strong>{d.hostname}</strong> : d.hostname}
                      {d.is_primary ? (
                        <span
                          style={{ color: "var(--accent)", fontSize: 'var(--fs-small)', marginLeft: 6 }}
                        >
                          primary
                        </span>
                      ) : null}
                    </td>
                    <td>{d.status}</td>
                    <td className="num">{d.http_status ?? "—"}</td>
                    <td title={d.title ?? ""} style={{ color: "var(--text-muted)" }}>
                      {d.title ?? "—"}
                    </td>
                    <td className="num">{d.confidence.toFixed(2)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Section>

        <Section title={`Buyers (${o.people.length})`}>
          {o.people.length === 0 ? (
            <Empty>
              No buyers discovered yet. Buyer discovery runs after an
              organization qualifies.
            </Empty>
          ) : (
            <table className="data">
              <thead>
                <tr>
                  <th>Name</th>
                  <th>Title</th>
                  <th style={{ width: 80 }}>Tier</th>
                  <th>Email</th>
                  <th style={{ width: 120 }}>Email status</th>
                  <th style={{ width: 150 }}>Phone</th>
                  <th style={{ width: 60 }}>Links</th>
                </tr>
              </thead>
              <tbody>
                {o.people.map((p) => (
                  <tr key={p.id}>
                    <td>
                      <strong>{p.full_name}</strong>
                    </td>
                    <td title={p.title_raw ?? ""}>{p.title_raw ?? "—"}</td>
                    <td>{p.buyer_tier.replace("_", " ")}</td>
                    <td className="mono">
                      {p.emails[0] ? (
                        <a href={safeMailto(p.emails[0].address)}>{p.emails[0].address}</a>
                      ) : (
                        "—"
                      )}
                    </td>
                    <td>
                      {p.emails[0] ? (
                        <>
                          {p.emails[0].status}
                          {p.emails[0].origin === "pattern_inferred" ? (
                            <span
                              title="Generated from the company's observed address pattern, not seen directly"
                              style={{ color: "var(--warn)", marginLeft: 4 }}
                            >
                              inferred
                            </span>
                          ) : null}
                        </>
                      ) : (
                        "—"
                      )}
                    </td>
                    <td className="mono">
                      {p.phone ? (
                        <a href={safeTel(p.phone)}>{p.phone}</a>
                      ) : o.phone ? (
                        <a href={safeTel(o.phone)} title="Company switchboard, not a direct line">
                          {o.phone}
                        </a>
                      ) : (
                        "—"
                      )}
                    </td>
                    <td>
                      {p.linkedin_url ? (
                        <a href={safeHref(p.linkedin_url)} target="_blank" rel="noreferrer noopener">
                          in ↗
                        </a>
                      ) : (
                        "—"
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Section>

        <Section title={`Signals (${o.signals.length})`}>
          {o.signals.length === 0 ? (
            <Empty>No signals recorded.</Empty>
          ) : (
            o.signals.map((s) => (
              <div key={s.id} className={`evidence${s.is_active ? "" : " superseded"}`}>
                <div className="head">
                  <span className="attr">{s.signal_type}</span>
                  <span style={{ color: "var(--text-faint)", fontSize: 'var(--fs-small)' }}>
                    strength {s.strength.toFixed(2)}
                  </span>
                  {!s.is_active ? (
                    <span style={{ color: "var(--warn)", fontSize: 'var(--fs-small)' }}>expired</span>
                  ) : null}
                </div>
                <div style={{ fontSize: 'var(--fs-small)' }}>{s.value_text}</div>
                <div className="prov">
                  <span title={absolute(s.observed_at)}>
                    observed {ago(s.observed_at)}
                  </span>
                  {s.decays_at ? (
                    <span title={absolute(s.decays_at)}>expires {ago(s.decays_at)}</span>
                  ) : null}
                </div>
              </div>
            ))
          )}
        </Section>
      </div>

      <div className="right">
        <Section title="Why this score">
          {o.icp_score === null ? (
            <Empty>Not scored yet.</Empty>
          ) : (
            <div className="reason-tree">
              {Object.entries(gates).map(([name, verdict]) => (
                <div className="row" key={name}>
                  <span className="k">gate · {name}</span>
                  <span
                    className="v"
                    style={{
                      color: verdict.startsWith("failed")
                        ? "var(--bad)"
                        : "var(--text-muted)",
                    }}
                  >
                    {verdict}
                  </span>
                </div>
              ))}
              {Object.entries(weights).map(([name, detail]) => (
                <div className="row" key={name}>
                  <span className="k">{name.replace(/_/g, " ")}</span>
                  <span className="v">
                    {Number(detail.points).toFixed(1)} / {Number(detail.of).toFixed(0)}
                  </span>
                </div>
              ))}
              <div
                className="row"
                style={{ fontWeight: 600, borderTop: "1px solid var(--border)" }}
              >
                <span className="k">total</span>
                <span className="v">{o.icp_score.toFixed(2)}</span>
              </div>
            </div>
          )}
          {o.icp_evaluated_at ? (
            <div style={{ fontSize: 'var(--fs-small)', color: "var(--text-faint)", marginTop: 6 }}>
              Profile <code className="mono">{o.icp_profile_key}</code>, evaluated{" "}
              {ago(o.icp_evaluated_at)}
            </div>
          ) : null}
        </Section>

        <Section title="Evidence">
          <div style={{ display: "flex", gap: 6, marginBottom: 8 }}>
            <div className="seg">
              <button
                aria-pressed={!showSuperseded}
                onClick={() => setShowSuperseded(false)}
              >
                Current
              </button>
              <button
                aria-pressed={showSuperseded}
                onClick={() => setShowSuperseded(true)}
              >
                Full history
              </button>
            </div>
          </div>

          {evidence.isPending ? (
            <Loading what="evidence" />
          ) : evidence.isError ? (
            <ErrorBox error={evidence.error} />
          ) : evidence.data.items.length === 0 ? (
            <Empty>No evidence recorded.</Empty>
          ) : (
            <>
              <div style={{ fontSize: 'var(--fs-small)', color: "var(--text-faint)", marginBottom: 6 }}>
                {num(evidence.data.total)} observation
                {evidence.data.total === 1 ? "" : "s"}
              </div>
              {evidence.data.items.map((e) => (
                <div key={e.id} className={`evidence${e.is_current ? "" : " superseded"}`}>
                  <div className="head">
                    <span className="attr">{e.attribute}</span>
                    <VerificationPill state={e.verification_state} />
                    {!e.is_current ? (
                      <span style={{ fontSize: 'var(--fs-small)', color: "var(--text-faint)" }}>
                        superseded
                      </span>
                    ) : null}
                  </div>
                  <div className="val">
                    {e.value_text ??
                      (e.value_json ? JSON.stringify(e.value_json).slice(0, 300) : "—")}
                  </div>
                  <div className="prov">
                    <span>
                      source{" "}
                      <strong>{e.source_key ?? "unattributed"}</strong>
                      {e.source_trust !== null
                        ? ` (trust ${e.source_trust.toFixed(2)})`
                        : ""}
                    </span>
                    <span>confidence {percent(e.confidence)}</span>
                    <span>
                      {e.collector}@{e.collector_version}
                    </span>
                    <span title={absolute(e.observed_at)}>{ago(e.observed_at)}</span>
                    {e.observation_count > 1 ? (
                      <span>seen {e.observation_count}×</span>
                    ) : null}
                    {e.has_raw_document ? <span>raw document stored</span> : null}
                  </div>
                  {e.extraction_locator ? (
                    <div
                      className="mono"
                      style={{ fontSize: 'var(--fs-small)', color: "var(--text-faint)", marginTop: 3 }}
                    >
                      {e.extraction_locator}
                    </div>
                  ) : null}
                  {e.source_url ? (
                    <div style={{ marginTop: 3 }}>
                      <a
                        href={safeHref(e.source_url)}
                        target="_blank"
                        rel="noreferrer noopener"
                        style={{ fontSize: 'var(--fs-small)' }}
                      >
                        {e.source_url.slice(0, 70)} ↗
                      </a>
                    </div>
                  ) : null}
                </div>
              ))}
            </>
          )}
        </Section>
      </div>
    </div>
  );
}
