/** People: search, filter, export. Every filter lives in the address bar. */

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";

import { Chip, Failed, Field, Loading, Pager, Tabs } from "../components/ui";
import { api, type BlockerGroup, type ProspectListResponse, type ProspectSummary } from "../lib/api";
import { acquisitionWord, BLOCKERS, country, GROUPS, tierWord } from "../lib/words";

const LIMIT = 100;
/** Filters the list and the export share, by their API names. */
const SHARED = ["q", "buyer_tier", "missing", "contactability", "email_status", "stale"];

export default function People() {
  const [params, setParams] = useSearchParams();
  const get = (key: string) => params.get(key) ?? "";
  const group = GROUPS.find((g) => g === get("group"));
  const offset = Number(get("offset")) || 0;

  const set = (key: string, value: string) => setParams((old) => {
    const next = new URLSearchParams(old);
    if (value) next.set(key, value);
    else next.delete(key);
    if (key !== "offset") next.delete("offset");
    return next;
  }, { replace: key !== "offset" });

  // Typing is applied after a pause, so each letter is not a request.
  const [text, setText] = useState(get("q"));
  useEffect(() => {
    if (text === get("q")) return;
    const timer = setTimeout(() => set("q", text.trim()), 250);
    return () => clearTimeout(timer);
  });

  const shared = new URLSearchParams();
  for (const key of SHARED) if (get(key)) shared.set(key, get(key));
  if (group) shared.set("blocker", group);
  shared.set("review", get("show") || "active");

  const query = new URLSearchParams(shared);
  const sort = get("sort") || "confidence";
  query.set("sort", sort);
  query.set("order", sort === "name" || sort === "company" ? "asc" : "desc");
  query.set("limit", String(LIMIT));
  query.set("offset", String(offset));

  const list = useQuery({
    queryKey: ["prospects", query.toString()],
    queryFn: () => api.get<ProspectListResponse>(`/api/prospects?${query}`),
    placeholderData: keepPreviousData,
  });
  const counts = list.data?.blockers;
  const everyone = counts ? GROUPS.reduce((n, g) => n + counts[g], 0) : undefined;
  const more = ["contactability", "email_status", "stale", "show"].some((k) => get(k));

  return (
    <>
      <div className="head">
        <h1>Everyone found so far</h1>
        <a className="btn" href={`/api/export/prospects.csv?status=all&${shared}`} download>
          Export this list as CSV
        </a>
      </div>
      <Tabs<BlockerGroup | "all">
        label="What blocks them" value={group ?? "all"}
        onPick={(g) => set("group", g === "all" ? "" : g)}
        items={[
          { id: "all", label: "Everyone", count: everyone },
          ...GROUPS.map((g) => ({
            id: g, label: BLOCKERS[g].title, css: BLOCKERS[g].css, count: counts?.[g],
          })),
        ]}
      />
      <div className="panel">
        <div className="row" style={{ gap: 12 }}>
          <Field id="q" label="Search" w="280px">
            <input id="q" type="search" value={text} onChange={(e) => setText(e.target.value)}
              placeholder="Person, company, city or address" />
          </Field>
          <Field id="tier" label="Buying power" w="180px">
            <select id="tier" value={get("buyer_tier")} onChange={(e) => set("buyer_tier", e.target.value)}>
              <option value="">Any</option>
              {[1, 2, 3, 4].map((n) => <option key={n} value={`tier_${n}`}>{tierWord(`tier_${n}`)}</option>)}
            </select>
          </Field>
          <Field id="missing" label="Missing" w="180px">
            <select id="missing" value={get("missing")} onChange={(e) => set("missing", e.target.value)}>
              <option value="">Anything</option>
              <option value="person_email">Personal address</option>
              <option value="company_email">Company mailbox</option>
              <option value="phone">Phone</option>
              <option value="professional_url">Profile page</option>
              <option value="country">Country</option>
              <option value="city">City</option>
              <option value="industry">Industry</option>
              <option value="size">Company size</option>
            </select>
          </Field>
          <Field id="sort" label="Sort by" w="180px">
            <select id="sort" value={sort} onChange={(e) => set("sort", e.target.value)}>
              <option value="confidence">Most certain</option>
              <option value="icp_score">Best company fit</option>
              <option value="relevance">Most relevant role</option>
              <option value="last_evaluated_at">Judged most recently</option>
              <option value="name">Name</option>
              <option value="company">Company</option>
            </select>
          </Field>
        </div>
        <details open={more || undefined}>
          <summary>More filters</summary>
          <div className="row" style={{ gap: 12, padding: "4px 0 10px" }}>
            <Field id="show" label="Your decision" w="180px">
              <select id="show" value={get("show")} onChange={(e) => set("show", e.target.value)}>
                <option value="">All but “not a fit”</option>
                <option value="undecided">Not decided</option>
                <option value="keep">Kept</option>
                <option value="research">Being researched</option>
                <option value="not_fit">Not a fit</option>
              </select>
            </Field>
            <Field id="way" label="Way to reach them" w="180px">
              <select id="way" value={get("contactability")} onChange={(e) => set("contactability", e.target.value)}>
                <option value="">Any</option>
                <option value="person_email">Their own address</option>
                <option value="person_contact">Their own page or line</option>
                <option value="company_only">Only through the company</option>
                <option value="none">None</option>
              </select>
            </Field>
            <Field id="check" label="Address check" w="180px">
              <select id="check" value={get("email_status")} onChange={(e) => set("email_status", e.target.value)}>
                <option value="">Any</option>
                <option value="deliverable">Accepted by the mail server</option>
                <option value="accept_all">Company accepts everything</option>
                <option value="unknown">Not checked</option>
                <option value="undeliverable">Refused</option>
              </select>
            </Field>
            <label className="check">
              <input type="checkbox" checked={get("stale") === "true"}
                onChange={(e) => set("stale", e.target.checked ? "true" : "")} />
              Not judged for 180 days
            </label>
          </div>
        </details>

        {list.isError ? <Failed error={list.error} what="The list" />
          : list.isLoading ? <Loading what="people" />
          : list.data!.items.length === 0 ? (
            <p className="state">Nobody matches. Clear the search or pick another group.</p>
          ) : (
            <>
              <div className="scroll">
                <table className="wide-table cards">
                  <thead>
                    <tr>
                      {[["Person", 20], ["Company", 17], ["What blocks them", 19], ["Personal address", 27], ["Fit", 7], ["Sure", 10]].map(
                        ([t, w]) => <th key={t} scope="col" style={{ width: `${w}%` }}>{t}</th>)}
                    </tr>
                  </thead>
                  <tbody>{list.data!.items.map((p) => <Row key={p.id} p={p} />)}</tbody>
                </table>
              </div>
              <Pager total={list.data!.total} limit={LIMIT} offset={offset} what="people"
                onMove={(o) => { set("offset", o ? String(o) : ""); window.scrollTo(0, 0); }} />
            </>
          )}
      </div>
    </>
  );
}

function Row({ p }: { p: ProspectSummary }) {
  return (
    <tr>
      <th scope="row">
        <Link to={`/review/${p.id}`} className="strong">{p.full_name}</Link>
        <div className="small">{p.title}</div>
      </th>
      <td>
        <Link to={`/companies/${p.organization_id}`}>{p.company_name}</Link>
        <div className="small">{p.city ?? country(p.country_code)}</div>
      </td>
      <td><Chip group={p.blocker} /></td>
      <td>
        {p.email_address ?? (p.booking_url ? "Booking page" : p.blocker === "no_email" ? "Email not possible" : "No personal address")}
        <div className="small">
          {p.email_address ? acquisitionWord(p.email_acquisition)
            : p.booking_url ? "Published by them"
            : p.blocker === "nothing_published" ? "All free searches finished"
            : p.company_email ? "Only the company mailbox is known" : ""}
        </div>
      </td>
      <td data-l="Fit">{p.icp_score === null ? "–" : Math.round(p.icp_score)}</td>
      <td data-l="Sure">{Math.round(p.confidence * 100)}%</td>
    </tr>
  );
}
