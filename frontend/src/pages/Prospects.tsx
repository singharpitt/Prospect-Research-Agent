/**
 * The prospect table — the product's principal view.
 *
 * One row per **person**, not per company. The organization is context on the
 * prospect, which is the right direction: a company is an input, a qualified
 * decision maker with a way to reach them is the output.
 *
 * The funnel strip above the table exists because "where are prospects being
 * lost?" is the question this product is really answering, and it is invisible
 * from a list of accepted rows alone.
 */

import { useMemo } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { keepPreviousData, useQuery } from "@tanstack/react-query";

import { api, type ProspectListResponse, type ProspectSummary } from "../lib/api";
import { absolute, ago, flag, num, percent, safeHref, safeMailto, safeTel } from "../lib/format";
import { Empty, ErrorBox, Loading, Pill, Score } from "../components/primitives";

const PAGE_SIZE = 100;

const STATUS_TONE: Record<string, "ok" | "warn" | "bad" | "info" | "neutral"> = {
  accepted: "ok",
  missing_contact: "warn",
  insufficient_evidence: "info",
  rejected: "bad",
  suppressed: "neutral",
  pending: "neutral",
};

const STATUS_HELP: Record<string, string> = {
  accepted: "Qualified person, reachable, with evidence behind every claim",
  missing_contact: "The right person — we just cannot reach them yet",
  insufficient_evidence: "Plausible, but not yet defensible",
  rejected: "Wrong person or wrong organization",
  suppressed: "On the do-not-contact list",
  pending: "Not yet evaluated",
};


/** How the address was obtained — never conflated with whether it validates. */
const ACQUISITION_LABEL: Record<string, string> = {
  observed: "observed",
  pattern_inferred: "inferred",
  structured: "structured",
  provided: "provided",
};

/** What validation established. DNS and MX are not a delivery guarantee, and
 *  nothing here may read as one: no SMTP probe is performed anywhere. */
const VALIDATION: Record<string, { label: string; cls: string; title: string }> = {
  deliverable: {
    label: "validated",
    cls: "cv-ok",
    title: "Domain resolves and accepts mail. The mailbox itself was not probed.",
  },
  accept_all: {
    label: "unverified",
    cls: "cv-warn",
    title: "The domain accepts every address, so acceptance proves nothing about this one.",
  },
  role_account: {
    label: "unverified",
    cls: "cv-warn",
    title: "A shared mailbox, not a person.",
  },
  undeliverable: { label: "rejected", cls: "cv-bad", title: "The domain cannot receive mail." },
  unknown: { label: "unverified", cls: "cv-warn", title: "Not yet validated." },
};

/** Person columns first, company context second, contact third.
 *
 * The order is the order the question is asked: who is this, why are they a
 * buyer, where do they work, and how do we reach them. Person and company
 * contact points never share a column.
 */
/** An absent field, shown as absent rather than as an em dash that could be
 *  mistaken for a value. Missing is a state worth seeing. */
function Missing() {
  return <span className="missing" title="Not known">unknown</span>;
}

const COLUMNS = [
  { key: "name", label: "Person", sortable: true },
  { key: "title", label: "Role" },
  { key: "tier", label: "Tier", width: 62 },
  { key: "company", label: "Company", sortable: true },
  { key: "domain", label: "Domain", width: 150 },
  { key: "country", label: "Country", width: 82 },
  { key: "city", label: "City", width: 110 },
  { key: "industry", label: "Industry", width: 120 },
  { key: "size", label: "Size", width: 88 },
  { key: "person_email", label: "Person email", width: 210 },
  { key: "company_email", label: "Company email", width: 190 },
  { key: "phone", label: "Phone", width: 160 },
  { key: "professional_url", label: "Public profile", width: 170 },
  { key: "icp_score", label: "ICP", sortable: true, numeric: true, width: 86 },
  { key: "confidence", label: "Confidence", sortable: true, numeric: true, width: 104 },
  { key: "contactability", label: "Contactability", width: 150 },
  { key: "status", label: "Status", width: 160 },
  { key: "last_evaluated_at", label: "Checked", sortable: true, width: 86 },
];

/** How directly this person can be reached. Never merged with `status`. */
const REACH: Record<string, { label: string; cls: string; title: string }> = {
  person_email: {
    label: "person email", cls: "reach-best",
    title: "An address belonging to this person.",
  },
  person_contact: {
    label: "person contact", cls: "reach-good",
    title: "A direct line, a booking link or their own site — reachable, no email.",
  },
  company_only: {
    label: "company only", cls: "reach-weak",
    title: "Reachable at the organization, not as an individual. This is not a personal contact.",
  },
  none: { label: "no contact", cls: "reach-none", title: "Nothing found yet." },
};

export default function Prospects() {
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();

  const q = params.get("q") ?? "";
  const status = params.get("status") ?? "accepted";
  const tier = params.get("buyer_tier") ?? "";
  const emailState = params.get("email_status") ?? "";
  const reach = params.get("contactability") ?? "";
  const missing = params.get("missing") ?? "";
  const stale = params.get("stale") ?? "";
  const sort = params.get("sort") ?? "confidence";
  const order = (params.get("order") ?? "desc") as "asc" | "desc";
  const page = Number(params.get("page") ?? "0");

  function update(next: Record<string, string | null>) {
    const merged = new URLSearchParams(params);
    for (const [key, value] of Object.entries(next)) {
      if (value === null || value === "") merged.delete(key);
      else merged.set(key, value);
    }
    if (!("page" in next)) merged.delete("page");
    setParams(merged, { replace: true });
  }

  const query = useMemo(() => {
    const search = new URLSearchParams();
    if (q) search.set("q", q);
    for (const s of status.split(",").filter(Boolean)) search.append("status", s);
    for (const t of tier.split(",").filter(Boolean)) search.append("buyer_tier", t);
    for (const e of emailState.split(",").filter(Boolean)) search.append("email_status", e);
    if (reach) search.append("contactability", reach);
    if (missing) search.append("missing", missing);
    if (stale) search.set("stale", stale);
    search.set("sort", sort);
    search.set("order", order);
    search.set("limit", String(PAGE_SIZE));
    search.set("offset", String(page * PAGE_SIZE));
    return search.toString();
  }, [q, status, tier, emailState, reach, missing, stale, sort, order, page]);

  const { data, isPending, isError, error, isFetching } = useQuery({
    queryKey: ["prospects", query],
    queryFn: () => api.get<ProspectListResponse>(`/api/prospects?${query}`),
    placeholderData: keepPreviousData,
  });

  function toggleSort(key: string) {
    if (sort === key) update({ order: order === "desc" ? "asc" : "desc" });
    else update({ sort: key, order: "desc" });
  }

  const funnel = data?.funnel ?? {};
  const total = data?.total ?? 0;
  const lastPage = Math.max(0, Math.ceil(total / PAGE_SIZE) - 1);

  return (
    <>
      {/* The funnel, not a set of vanity counters: each step is a place
          prospects are lost, and the last number is the product. */}
      <div className="stats">
        {[
          ["Organizations", funnel.organizations, null],
          ["Buyers found", funnel.buyers, null],
          ["Accepted", funnel.accepted, "accepted"],
          ["Missing contact", funnel.missing_contact, "missing_contact"],
          ["Needs evidence", funnel.insufficient_evidence, "insufficient_evidence"],
          ["Rejected", funnel.rejected, "rejected"],
        ].map(([label, value, filter]) => (
          <button
            key={String(label)}
            className="stat"
            style={{
              textAlign: "left", border: 0, borderRight: "1px solid var(--border)",
              height: "auto", cursor: filter ? "pointer" : "default",
              background: filter && status === filter ? "var(--bg-active)" : "transparent",
            }}
            onClick={() => filter && update({ status: String(filter) })}
            disabled={!filter}
          >
            <div className="k">{String(label)}</div>
            <div className="v">{num(Number(value ?? 0))}</div>
          </button>
        ))}
      </div>

      <div className="toolbar">
        <input
          type="search"
          placeholder="Search person, company, domain or email…"
          defaultValue={q}
          onChange={(e) => {
            const value = e.target.value;
            window.clearTimeout((window as any).__pSearch);
            (window as any).__pSearch = window.setTimeout(() => update({ q: value }), 250);
          }}
        />

        <div className="seg" role="group" aria-label="Buyer tier">
          {[
            { value: "", label: "All tiers" },
            { value: "tier_1", label: "T1" },
            { value: "tier_2", label: "T2" },
            { value: "tier_3", label: "T3" },
            { value: "tier_4", label: "T4" },
          ].map((option) => (
            <button
              key={option.label}
              aria-pressed={tier === option.value}
              onClick={() => update({ buyer_tier: option.value || null })}
            >
              {option.label}
            </button>
          ))}
        </div>

        <select
          value={emailState}
          onChange={(e) => update({ email_status: e.target.value || null })}
          aria-label="Email state"
        >
          <option value="">Any email state</option>
          <option value="deliverable">Deliverable</option>
          <option value="accept_all">Accept-all</option>
          <option value="role_account">Role mailbox</option>
          <option value="unknown">Unknown</option>
        </select>

        {/* Reachability and gaps are the two things an operator filters on:
            what can I act on now, and what still needs work. */}
        <select
          value={params.get("contactability") ?? ""}
          onChange={(e) => update({ contactability: e.target.value || null, page: null })}
          title="How directly this person can be reached"
        >
          <option value="">Any contactability</option>
          <option value="person_email">Direct person email</option>
          <option value="person_contact">Direct person contact</option>
          <option value="company_only">Company contact only</option>
          <option value="none">No contact</option>
        </select>

        <select
          value={params.get("missing") ?? ""}
          onChange={(e) => update({ missing: e.target.value || null, page: null })}
          title="Show only prospects where this field is still unknown"
        >
          <option value="">Any completeness</option>
          <option value="person_email">Missing person email</option>
          <option value="phone">Missing phone</option>
          <option value="professional_url">Missing public profile</option>
          <option value="country">Missing country</option>
          <option value="city">Missing city</option>
          <option value="industry">Missing industry</option>
          <option value="size">Missing size</option>
        </select>

        <label className="check" title="Not re-checked in the last 180 days">
          <input
            type="checkbox"
            checked={params.get("stale") === "true"}
            onChange={(e) => update({ stale: e.target.checked ? "true" : null, page: null })}
          />
          Stale
        </label>

        <button onClick={() => update({ status: null, buyer_tier: null, email_status: null, q: null, contactability: null, missing: null, stale: null })}>
          Clear
        </button>

        <a href={`/api/export/prospects.csv?status=${encodeURIComponent(status || "accepted")}`} download>
          <button className="primary">Export CSV</button>
        </a>

        <div style={{ flex: 1 }} />
        <span style={{ color: "var(--text-faint)", fontSize: "var(--fs-small)" }}>
          {isFetching ? "updating… · " : ""}
          {num(total)} {total === 1 ? "prospect" : "prospects"}
        </span>
      </div>

      {isError ? (
        <div className="pad"><ErrorBox error={error} /></div>
      ) : isPending ? (
        <Loading what="prospects" />
      ) : total === 0 ? (
        <Empty>
          No prospects in this view. Prospects are people — a company on its own
          is not one. Try the <strong>Missing contact</strong> or{" "}
          <strong>Needs evidence</strong> counters above to see where the
          pipeline is losing them.
        </Empty>
      ) : (
        <>
          <div className="table-wrap">
            <table className="data">
              <thead>
                <tr>
                  {COLUMNS.map((column) => (
                    <th
                      key={column.key}
                      className={[column.sortable ? "sortable" : "", column.numeric ? "num" : ""].join(" ")}
                      style={column.width ? { width: column.width } : undefined}
                      onClick={column.sortable ? () => toggleSort(column.key) : undefined}
                      aria-sort={
                        sort === column.key ? (order === "asc" ? "ascending" : "descending") : undefined
                      }
                    >
                      {column.label}
                      {sort === column.key ? (
                        <span className="arrow">{order === "desc" ? "↓" : "↑"}</span>
                      ) : null}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {data.items.map((p: ProspectSummary) => (
                  <tr key={p.id} className="clickable" onClick={() => navigate(`/prospects/${p.id}`)}>
                    <td title={p.full_name}><strong>{p.full_name}</strong></td>
                    <td title={p.title ?? ""} style={{ color: "var(--text-muted)" }}>
                      {p.title ?? "—"}
                    </td>
                    <td>{p.buyer_tier.replace("tier_", "T").replace("non_buyer", "—")}</td>
                    <td title={p.company_name}>{p.company_name}</td>
                    <td className="mono" style={{ color: "var(--text-muted)" }} title={p.domain ?? ""}>
                      {p.domain ?? "—"}
                    </td>
                    <td>{p.country_code ? <>{flag(p.country_code)} {p.country_code}</> : <Missing />}</td>
                    <td title={p.city ?? ""}>{p.city ?? <Missing />}</td>
                    <td title={p.industry ?? ""}>{p.industry ?? <Missing />}</td>
                    <td style={{ color: "var(--text-muted)" }}>
                      {!p.size_band || p.size_band === "unknown" ? <Missing /> : p.size_band}
                    </td>

                    {/* The person's own address, and only that. A role mailbox
                        attached to this person still shows here because it is
                        attached to them in the data, but it is styled and
                        labelled as the weaker thing it is. */}
                    <td className="mono" title={p.email_address ?? ""}>
                      {p.email_address ? (
                        <>
                          <a
                            href={safeMailto(p.email_address)}
                            onClick={(e) => e.stopPropagation()}
                            className={
                              p.email_status === "role_account" ? "addr-company" : "addr-person"
                            }
                          >
                            {p.email_address}
                          </a>
                          <span className="cq-row">
                            <span
                              className={`cq ${
                                p.email_acquisition === "pattern_inferred"
                                  ? "cq-inferred" : "cq-observed"
                              }`}
                              title={
                                p.email_acquisition === "pattern_inferred"
                                  ? "Generated from the organization's observed address pattern — never seen directly"
                                  : "Read from a page we fetched"
                              }
                            >
                              {ACQUISITION_LABEL[p.email_acquisition ?? ""] ?? "—"}
                            </span>
                            {(() => {
                              const v = VALIDATION[p.email_status ?? ""] ?? VALIDATION.unknown;
                              return (
                                <span className={`cv ${v.cls}`} title={v.title}>{v.label}</span>
                              );
                            })()}
                          </span>
                        </>
                      ) : (
                        <Missing />
                      )}
                    </td>

                    {/* The company's mailbox, in its own column so it can never
                        be mistaken for the one on the left. */}
                    <td className="mono" title={p.company_email ?? ""}>
                      {p.company_email ? (
                        <a
                          href={safeMailto(p.company_email)}
                          onClick={(e) => e.stopPropagation()}
                          className="addr-company"
                        >
                          {p.company_email}
                        </a>
                      ) : (
                        <Missing />
                      )}
                    </td>

                    <td className="mono">
                      {p.phone ? (
                        <>
                          <a href={safeTel(p.phone)} onClick={(e) => e.stopPropagation()}>{p.phone}</a>
                          <span className="ck ck-person">direct</span>
                        </>
                      ) : p.company_phone ? (
                        <>
                          <a
                            href={safeTel(p.company_phone)}
                            onClick={(e) => e.stopPropagation()}
                            className="addr-company"
                          >
                            {p.company_phone}
                          </a>
                          <span className="ck ck-company">switchboard</span>
                        </>
                      ) : (
                        <Missing />
                      )}
                    </td>

                    <td>
                      {p.personal_site || p.professional_url || p.booking_url ? (
                        <span className="surface-cell">
                          {p.personal_site ? (
                            <a
                              href={safeHref(p.personal_site)} target="_blank"
                              rel="noreferrer noopener" onClick={(e) => e.stopPropagation()}
                              title={p.personal_site}
                            >
                              own site ↗
                            </a>
                          ) : null}
                          {p.professional_url ? (
                            <a
                              href={safeHref(p.professional_url)} target="_blank"
                              rel="noreferrer noopener" onClick={(e) => e.stopPropagation()}
                              title={p.professional_url}
                            >
                              profile ↗
                            </a>
                          ) : null}
                          {p.booking_url ? (
                            <a
                              href={safeHref(p.booking_url)} target="_blank"
                              rel="noreferrer noopener" onClick={(e) => e.stopPropagation()}
                              title={p.booking_url}
                            >
                              book ↗
                            </a>
                          ) : null}
                        </span>
                      ) : (
                        <Missing />
                      )}
                    </td>

                    <td className="num">
                      <Score
                        value={p.icp_score}
                        tier={p.icp_score === null ? null
                          : p.icp_score >= 75 ? "a" : p.icp_score >= 50 ? "b" : p.icp_score >= 30 ? "c" : "d"}
                      />
                    </td>
                    <td className="num">{percent(p.confidence)}</td>
                    <td>
                      {(() => {
                        const r = REACH[p.contactability] ?? REACH.none;
                        return <span className={`reach ${r.cls}`} title={r.title}>{r.label}</span>;
                      })()}
                    </td>
                    <td>
                      <Pill tone={STATUS_TONE[p.status] ?? "neutral"} title={STATUS_HELP[p.status]}>
                        {p.status.replace(/_/g, " ")}
                      </Pill>
                    </td>
                    <td title={absolute(p.last_evaluated_at)}>{ago(p.last_evaluated_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          {lastPage > 0 ? (
            <div className="toolbar" style={{ borderTop: "1px solid var(--border)" }}>
              <button disabled={page <= 0} onClick={() => update({ page: String(page - 1) })}>
                ← Previous
              </button>
              <span style={{ fontSize: "var(--fs-small)", color: "var(--text-muted)" }}>
                Page {page + 1} of {lastPage + 1}
              </span>
              <button disabled={page >= lastPage} onClick={() => update({ page: String(page + 1) })}>
                Next →
              </button>
            </div>
          ) : null}
        </>
      )}
    </>
  );
}
