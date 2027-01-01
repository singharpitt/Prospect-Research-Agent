import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useParams } from "react-router-dom";

import { ContactPanel, SiteProblems } from "../components/outreach";
import { Bar, Chip, Failed, Loading, Pager } from "../components/ui";
import {
  api, type EvidenceOut, type OrganizationDetail, type Paginated, type ProspectListResponse,
} from "../lib/api";
import { ago, safeHref, safeMailto, safeTel } from "../lib/format";
import { acquisitionWord, attributeWord, country, orgStatusWord, plural, sentence } from "../lib/words";
import { due } from "./Companies";
import { CompanyDeal } from "./Pipeline";

const WEIGHTS: Record<string, string> = {
  country: "Country", hiring_signal: "Hiring signal", function_fit: "Role match",
  size: "Size", completeness: "Complete record",
};

export default function Company() {
  const { id } = useParams();
  const detail = useQuery({
    queryKey: ["organization", id],
    queryFn: () => api.get<OrganizationDetail>(`/api/organizations/${id}`),
  });
  const buyers = useQuery({
    queryKey: ["prospects", "company", id],
    queryFn: () => api.get<ProspectListResponse>(
      `/api/prospects?organization_id=${id}&sort=seniority&order=asc&limit=200`),
  });

  if (detail.isLoading) return <Loading what="this company" />;
  if (detail.isError) return <Failed error={detail.error} what="This company" />;
  const c = detail.data!;
  const site = c.primary_domain ? safeHref(`https://${c.primary_domain}`) : undefined;
  const city = c.locations.find((l) => l.city)?.city;
  const aliases = c.names.filter((n) => n.name !== c.canonical_name).map((n) => n.name);
  const mail = safeMailto(c.contact_email);
  const tel = safeTel(c.phone);
  const weights = Object.entries(c.icp_reasons?.weights ?? {}).sort((a, b) => b[1].of - a[1].of);
  const widest = Math.max(1, ...weights.map(([, w]) => w.of));

  return (
    <>
      <Link to="/companies" style={{ display: "inline-block", padding: "8px 0" }}>Back to companies</Link>
      <div className="head" style={{ marginTop: 4 }}>
        <div>
          <h1>{c.canonical_name}</h1>
          <div className="any" style={{ fontSize: 19, marginTop: 8 }}>
            {site ? <a href={site} target="_blank" rel="noreferrer noopener">{c.primary_domain}</a> : "No website confirmed"}
            {[city, country(c.country_code)].filter(Boolean).map((x) => `, ${x}`)}
          </div>
        </div>
        {c.icp_score !== null ? (
          <div className="score">{Math.round(c.icp_score)}<small> company fit</small></div>
        ) : null}
      </div>
      {c.status === "rejected" ? (
        <div className="alert" style={{ marginBottom: 20 }}>Rejected. {c.rejected_because ?? "It did not pass your scoring"}.</div>
      ) : null}

      <div className="company">
        <div className="stack">
          <section className="panel">
            <h2 style={{ marginBottom: 8 }}>Buyers</h2>
            {buyers.isError ? <Failed error={buyers.error} what="Buyers" />
              : buyers.isLoading ? <Loading what="buyers" />
              : buyers.data!.items.length === 0 ? <p>No buyer has been found at this company.</p>
              : (
                <div className="scroll">
                  <table className="mid-table cards">
                    <thead><tr>{["Name", "Role", "What blocks them", "Address"].map((t) => <th key={t} scope="col">{t}</th>)}</tr></thead>
                    <tbody>
                      {buyers.data!.items.map((b) => (
                        <tr key={b.id}>
                          <th scope="row"><Link className="strong" to={`/review/${b.id}`}>{b.full_name}</Link></th>
                          <td>{b.title}</td>
                          <td><Chip group={b.blocker} /></td>
                          <td>{b.email_address ? acquisitionWord(b.email_acquisition) : b.booking_url ? "Booking page" : "None"}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
          </section>

          <section className="panel">
            <h2 style={{ marginBottom: 14 }}>About</h2>
            {c.description ? <p style={{ marginBottom: 16 }}>{c.description}</p> : null}
            <div className="facts">
              <div><strong>Industry</strong><div>{c.industry ?? "Not known"}</div></div>
              <div><strong>Employees</strong><div>{c.employee_count?.toLocaleString("en-US") ?? "Not known"}</div></div>
              <div><strong>Phone</strong><div>{c.phone ? (tel ? <a href={tel}>{c.phone}</a> : c.phone) : "Not found"}</div></div>
              <div><strong>Mailbox</strong><div>{c.contact_email ? (mail ? <a href={mail}>{c.contact_email}</a> : c.contact_email) : "Not found"}</div></div>
              <div><strong>Address</strong><div>{c.headquarters_address ?? "Not found"}</div></div>
              {aliases.length ? <div><strong>Also known as</strong><div>{aliases.join(", ")}</div></div> : null}
              {c.legal_form ? <div><strong>Legal form</strong><div>{c.legal_form}</div></div> : null}
              {c.founded_year ? <div><strong>Founded</strong><div>{c.founded_year}</div></div> : null}
              <div><strong>State</strong><div>{orgStatusWord(c.status)}</div></div>
              <div><strong>Next check</strong><div>{c.refresh_due_at ? `${due(c.refresh_due_at)}, then every ${plural(c.refresh_interval_days, "day")}` : "Not planned"}</div></div>
            </div>
            {c.identifiers.length ? (
              <p style={{ marginTop: 16 }}><strong>Register numbers:</strong> {c.identifiers.map((i) => `${i.scheme} ${i.value}`).join(", ")}</p>
            ) : null}
            {c.technologies.length ? (
              <p style={{ marginTop: 16 }}><strong>Uses:</strong> {c.technologies.map((t) => t.technology).join(", ")}</p>
            ) : null}
          </section>

          <section className="panel">
            <h2 style={{ marginBottom: 8 }}>Websites</h2>
            {c.domains.length === 0 ? <p>No website is known.</p> : (
              <div className="scroll">
                <table className="cards">
                  <thead><tr>{["Address", "Status", "Response", "Certainty"].map((t) => <th key={t} scope="col">{t}</th>)}</tr></thead>
                  <tbody>
                    {c.domains.map((d) => (
                      <tr key={d.id}>
                        <th scope="row" className="strong">{d.hostname}{d.is_primary ? ", main" : ""}</th>
                        <td data-l="Status">{sentence(d.status)}</td>
                        <td data-l="Response">{d.http_status ?? "None"}</td>
                        <td data-l="Certainty">{Math.round(d.confidence * 100)}%</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            {c.primary_domain ? <div style={{ marginTop: 20 }}><SiteProblems organizationId={c.id} /></div> : null}
            <h2 style={{ margin: "28px 0 8px" }}>Signals</h2>
            {c.signals.length === 0 ? <p>No sign of hiring or change was seen.</p> : c.signals.map((s) => (
              <p key={s.id}>
                {s.value_text ?? sentence(s.signal_type)}. Seen {ago(s.observed_at)}
                {s.decays_at ? (s.is_active ? `, expires ${ago(s.decays_at)}` : ", now out of date") : ""}.
              </p>
            ))}
          </section>
        </div>

        <div className="stack">
          <section className="panel"><ContactPanel organizationId={c.id} /></section>
          <section className="panel"><CompanyDeal organizationId={c.id} country={c.country_code} /></section>
          <section className="panel">
            <h2 style={{ marginBottom: 14 }}>{c.icp_score === null ? "Not scored yet" : `Why ${Math.round(c.icp_score)}`}</h2>
            {weights.map(([key, w]) => (
              <div key={key} style={{ marginBottom: 12 }}>
                <div className="axis" style={{ margin: 0 }}>
                  <div><span>{WEIGHTS[key] ?? sentence(key)}</span><strong>{Math.round(w.points)} of {Math.round(w.of)}</strong></div>
                </div>
                {/* The track's own length is the weight, so a full bar on a
                    small weight does not look like a win on a large one. */}
                <div style={{ width: `${(w.of / widest) * 100}%` }}><Bar value={(w.points / Math.max(1, w.of)) * 100} /></div>
              </div>
            ))}
            {Object.entries(c.icp_reasons?.gates ?? {}).map(([gate, verdict]) => (
              <p key={gate} className="small"><strong>{sentence(gate)}:</strong> {verdict}</p>
            ))}
          </section>
          <Evidence id={c.id} />
        </div>
      </div>
    </>
  );
}

function Evidence({ id }: { id: string }) {
  const [view, setView] = useState<"now" | "all">("now");
  const [offset, setOffset] = useState(0);
  const limit = 20;
  const url = (current: boolean, from: number, size: number) =>
    `/api/organizations/${id}/evidence?current_only=${current}&limit=${size}&offset=${from}`;
  const rows = useQuery({
    queryKey: ["evidence", id, view, offset],
    queryFn: () => api.get<Paginated<EvidenceOut>>(url(view === "now", offset, limit)),
  });
  return (
    <section className="panel">
      <h2 style={{ marginBottom: 12 }}>Evidence</h2>
      <div className="toggles">
        {(["now", "all"] as const).map((v) => (
          <button key={v} className="toggle" aria-pressed={v === view}
            onClick={() => { setView(v); setOffset(0); }}>
            {v === "now" ? "Current" : "Full history"}
          </button>
        ))}
      </div>
      {rows.isError ? <Failed error={rows.error} what="Evidence" /> : rows.isLoading ? <Loading what="evidence" />
        : rows.data!.items.length === 0 ? <p style={{ marginTop: 14 }}>{view === "now" ? "No fact is settled as current. Full history shows everything seen." : "No evidence is stored."}</p>
        : rows.data!.items.map((e) => {
          const href = safeHref(e.source_url);
          return (
            <div className="fact" key={e.id}>
              <strong>{attributeWord(e.attribute)}{view === "all" && !e.is_current ? ", not current" : ""}</strong>
              <div className="big">{e.value_text ?? (e.value_json ? JSON.stringify(e.value_json).slice(0, 200) : "")}</div>
              <div className="small muted">
                {Math.round(e.confidence * 100)}% certain, seen {e.observation_count === 1 ? "once" : `${e.observation_count} times`}, {ago(e.last_seen_at)}
                {href ? <>, <a href={href} target="_blank" rel="noreferrer noopener">source</a></> : null}
              </div>
            </div>
          );
        })}
      {rows.data ? <Pager total={rows.data.total} limit={limit} offset={offset} onMove={setOffset} what="facts" /> : null}
    </section>
  );
}
