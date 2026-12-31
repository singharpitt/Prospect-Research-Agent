/** Review: one person at a time, and a decision about each. */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";

import { ContactPanel } from "../components/outreach";
import { Bar, Chip, Failed, Loading, errorText } from "../components/ui";
import {
  api, ApiError, type BlockerGroup, type Decision, type ProspectDetail,
  type ProspectEvidence, type ProspectListResponse, type ProspectSummary,
  type Review as ReviewRow,
} from "../lib/api";
import { ago, safeHref, safeMailto, safeTel } from "../lib/format";
import {
  acquisitionWord, attributeWord, BLOCKERS, emailStatusWord, GROUPS, sentence, tierWord,
  triedWord,
} from "../lib/words";

const SHOW: Record<string, string> = {
  undecided: "Not decided", keep: "Kept", research: "Being researched", not_fit: "Not a fit",
};
const PAGE = 100;

export default function Review() {
  const { id } = useParams();
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const [said, setSaid] = useState<string | null>(null);

  const group = GROUPS.find((g) => g === params.get("group"));
  const show = params.get("show") ?? "undecided";
  const query = new URLSearchParams({ review: show, sort: "icp_score", limit: String(PAGE) });
  if (group) query.set("blocker", group);

  const list = useQuery({
    queryKey: ["prospects", "review", query.toString()],
    queryFn: () => api.get<ProspectListResponse>(`/api/prospects?${query}`),
    // Someone sent for research comes back on their own.
    refetchInterval: 30_000,
  });
  const rows = list.data?.items ?? [];
  const current = id ?? rows[0]?.id;

  const go = (next: string | undefined) =>
    navigate({ pathname: next ? `/review/${next}` : "/review", search: params.toString() }, { replace: true });

  const filter = (key: string, value: string) => {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value);
    else next.delete(key);
    if (id) navigate({ pathname: "/review", search: next.toString() });
    else setParams(next);
  };

  const refresh = () => Promise.all(
    ["prospects", "blockers", "prospect", "organizations", "organization"].map((k) =>
      qc.invalidateQueries({ queryKey: [k] })),
  );

  const decide = useMutation({
    mutationFn: ({ person, decision }: { person: ProspectDetail; decision: Decision }) =>
      api.post<ReviewRow>(`/api/people/${person.person_id}/review`, { decision }),
    onSuccess: async (_row, { person, decision }) => {
      const at = rows.findIndex((r) => r.id === person.id);
      // The next person down, or the one above when this was the last.
      const next = at < 0 ? undefined : (rows[at + 1] ?? rows[at - 1])?.id;
      setSaid(`${person.full_name}: ${{
        keep: "kept", research: "sent for more research", not_fit: "marked not a fit",
      }[decision]}.`);
      if (at >= 0 && show !== decision) go(next);
      await refresh();
    },
  });
  const undo = useMutation({
    mutationFn: () => api.post<ReviewRow>("/api/reviews/undo"),
    onSuccess: async (row) => {
      setSaid(`Undone for ${row.full_name}.`);
      if (row.prospect_id) go(row.prospect_id);
      await refresh();
    },
  });
  const busy = decide.isPending || undo.isPending;
  const failure = decide.error ?? undo.error;

  return (
    <div className="split">
      <div className="side">
        <h1>
          {list.data
            ? list.data.total === 0
              ? show === "undecided" ? "All reviewed" : "Nobody here"
              : `${list.data.total.toLocaleString("en-US")} ${show === "undecided" ? "to review" : SHOW[show]?.toLowerCase()}`
            : "Review"}
        </h1>
        <div className="row" style={{ marginBottom: 12, gap: 10 }}>
          <div className="field" style={{ "--w": "130px" } as React.CSSProperties}>
            <label htmlFor="r-group">What blocks them</label>
            <select id="r-group" value={group ?? ""} onChange={(e) => filter("group", e.target.value)}>
              <option value="">Anything</option>
              {GROUPS.map((g) => <option key={g} value={g}>{BLOCKERS[g].title}</option>)}
            </select>
          </div>
          <div className="field" style={{ "--w": "130px" } as React.CSSProperties}>
            <label htmlFor="r-show">Your decision</label>
            <select id="r-show" value={show}
              onChange={(e) => filter("show", e.target.value === "undecided" ? "" : e.target.value)}>
              {Object.entries(SHOW).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select>
          </div>
        </div>
        {list.isError ? <Failed error={list.error} what="The list" /> : null}
        {list.isLoading ? <Loading what="people" /> : null}
        <Queue rows={rows} current={current} onPick={go} />
        {rows.length ? (
          <p className="note">
            The number is company fit. The color is what blocks them.
            {list.data!.total > PAGE ? ` The best ${PAGE} are shown first.` : ""}
          </p>
        ) : null}
      </div>
      <div className="main stack">
        {said ? <div className="tell" role="status">{said}</div> : null}
        {failure ? (
          <div className="alert" role="alert">
            {failure instanceof ApiError && failure.status === 404 && undo.error
              ? "There is no decision left to undo." : `Not saved. ${errorText(failure)}`}
          </div>
        ) : null}
        {current ? (
          <Person key={current} id={current} busy={busy}
            onDecide={(person, decision) => {
              undo.reset();
              decide.mutate({ person, decision });
            }}
            onUndo={() => {
              decide.reset();
              undo.mutate();
            }} />
        ) : list.data ? (
          <div className="panel stack">
            <p className="big">
              {show === "undecided"
                ? "Nobody is waiting for a decision here. Pick another group, or find new people with a brief."
                : "Nobody has this decision."}
            </p>
            <div className="acts">
              <Link className="btn" to="/briefs">Open briefs</Link>
              <button className="text-btn" disabled={busy} onClick={() => undo.mutate()}>Undo last</button>
            </div>
          </div>
        ) : null}
      </div>
    </div>
  );
}

function Queue({ rows, current, onPick }: {
  rows: ProspectSummary[]; current?: string; onPick: (id: string) => void;
}) {
  const active = useRef<HTMLButtonElement>(null);
  useEffect(() => active.current?.scrollIntoView({ block: "nearest" }), [current]);
  return (
    <div className="queue">
      {rows.map((p) => (
        <button key={p.id} ref={p.id === current ? active : undefined} className="pick"
          aria-pressed={p.id === current} onClick={() => onPick(p.id)}>
          <span className={`f ${p.blocker ? BLOCKERS[p.blocker].css : ""}`}>
            {p.icp_score === null ? "–" : Math.round(p.icp_score)}
          </span>
          <span className="w"><b>{p.full_name}</b><span className="small">{p.company_name}</span></span>
        </button>
      ))}
    </div>
  );
}

function Person({ id, busy, onDecide, onUndo }: {
  id: string; busy: boolean;
  onDecide: (person: ProspectDetail, decision: Decision) => void;
  onUndo: () => void;
}) {
  const detail = useQuery({
    queryKey: ["prospect", id], queryFn: () => api.get<ProspectDetail>(`/api/prospects/${id}`),
  });
  if (detail.isLoading) return <Loading what="this person" />;
  if (detail.isError) return <Failed error={detail.error} what="This person" />;
  const p = detail.data!;
  const words = p.blocker ? BLOCKERS[p.blocker as BlockerGroup] : null;
  const quote = bestQuote(p.person_evidence);
  const source = safeHref(quote?.source_url);
  const axes: [string, number][] = [
    ["Suitable company", p.organization_confidence],
    ["Real person, works there", p.identity_confidence],
    ["Can approve a purchase", p.role_confidence],
    ["We can reach them", p.contact_confidence],
  ];

  return (
    <article className="card">
      <div className={`band ${words?.css ?? "g-ready"}`}>
        <div className="strong big">
          {words?.title ?? "On your do-not-contact list"}
          {p.review ? `. Your decision: ${SHOW[p.review].toLowerCase()}` : ""}
        </div>
        <h2 className="who">{p.full_name}</h2>
        <div style={{ fontSize: 20 }}>
          {p.title ? `${p.title} at ` : ""}
          <Link to={`/companies/${p.organization_id}`}>{p.company_name}</Link>
          {p.city ? `, ${p.city}` : ""}
        </div>
        {p.blocker_why ? (
          <div className="big" style={{ marginTop: 14, maxWidth: 640 }}>
            {p.blocker_why}. {p.blocker !== "ready" ? `${p.blocker_next}.` : ""}
          </div>
        ) : null}
      </div>
      <div className="in">
        <div className="ways">
          <Reach person={p} />
          <div>
            <strong>Company mailbox</strong>
            <div><Mail address={p.company_email} none="Not found" /></div>
          </div>
          <div>
            <strong>Phone</strong>
            <div>
              <Phone number={p.phone} />
              {p.phone ? ", their own" : null}
              {!p.phone && p.company_phone ? <><Phone number={p.company_phone} />, company line</> : null}
              {!p.phone && !p.company_phone ? "Not found" : null}
            </div>
          </div>
          <Links person={p} />
        </div>

        <div className="ways">
          <div>
            <h3 style={{ marginBottom: 8 }}>Why we believe it</h3>
            {quote ? (
              <>
                <blockquote>“{quote.context_snippet!.slice(0, 320)}{quote.context_snippet!.length > 320 ? "…" : ""}”</blockquote>
                <p style={{ marginTop: 10 }}>
                  Read from {source
                    ? <a href={source} target="_blank" rel="noreferrer noopener">{source.replace(/^https?:\/\/(www\.)?/, "")}</a>
                    : "the company's website"}
                  {quote.observed_at ? `, ${ago(quote.observed_at)}` : ""}
                </p>
              </>
            ) : <p>No quote was kept for this person.</p>}
            <p style={{ marginTop: 10 }}>
              <strong>Already tried:</strong>{" "}
              {p.tried.length ? p.tried.map((t) => triedWord(t)).join(", ") : "nothing beyond the first read"}
            </p>
          </div>
          <div style={{ flex: "1 1 260px" }}>
            <h3 style={{ marginBottom: 8 }}>{Math.round(p.confidence * 100)}% sure overall</h3>
            {axes.map(([label, value]) => (
              <div className="axis" key={label}>
                <div><span>{label}</span><strong>{Math.round(value * 100)}%</strong></div>
                <Bar value={value * 100} />
              </div>
            ))}
          </div>
        </div>

        <div className="acts">
          <button className="btn" disabled={busy || p.review === "keep"} onClick={() => onDecide(p, "keep")}>
            {p.review === "keep" ? "Kept" : "Keep"}
          </button>
          {p.blocker !== "ready" ? (
            <button className="btn line" disabled={busy || p.review === "research"} onClick={() => onDecide(p, "research")}>
              {p.review === "research" ? "Being researched" : "Research more"}
            </button>
          ) : null}
          <button className="btn line" disabled={busy || p.review === "not_fit"} onClick={() => onDecide(p, "not_fit")}>
            Not a fit
          </button>
          <button className="text-btn" disabled={busy} onClick={onUndo}>Undo last</button>
        </div>

        <ContactPanel key={p.id} organizationId={p.organization_id} person={p.full_name} />
        <Everything person={p} />
      </div>
    </article>
  );
}

function bestQuote(evidence: ProspectEvidence[]): ProspectEvidence | undefined {
  const quoted = evidence.filter((e) => e.context_snippet?.trim());
  return (
    quoted.find((e) => e.attribute === "person.title") ??
    quoted.find((e) => e.attribute === "person.employment")
  );
}

function Mail({ address, none }: { address: string | null; none: string }) {
  if (!address) return <>{none}</>;
  const href = safeMailto(address);
  return href ? <a href={href}>{address}</a> : <>{address}</>;
}

function Phone({ number }: { number: string | null }) {
  if (!number) return null;
  const href = safeTel(number);
  return href ? <a href={href}>{number}</a> : <>{number}</>;
}

function Reach({ person: p }: { person: ProspectDetail }) {
  const booking = safeHref(p.booking_url);
  return (
    <div>
      <div style={{ fontSize: 22, fontWeight: 700 }}>
        {p.email_address ? <Mail address={p.email_address} none="" />
          : booking ? <a href={booking} target="_blank" rel="noreferrer noopener">Their booking page</a>
          : p.blocker === "no_email" ? "Email not possible" : "No personal address"}
      </div>
      <div>
        {p.email_address
          ? [acquisitionWord(p.email_acquisition), emailStatusWord(p.email_status)].filter(Boolean).join("; ")
          : booking ? "They published it themselves"
          : p.blocker === "nothing_published" ? "All free searches finished" : ""}
      </div>
    </div>
  );
}

function Links({ person: p }: { person: ProspectDetail }) {
  const links = ([
    ["LinkedIn", p.linkedin_url], ["Personal site", p.personal_site],
    ["Profile page", p.professional_url],
  ] as const).filter(([, url]) => safeHref(url));
  if (!links.length) return null;
  return (
    <div>
      <strong>Elsewhere</strong>
      {links.map(([label, url]) => (
        <div key={label}><a href={safeHref(url)} target="_blank" rel="noreferrer noopener">{label}</a></div>
      ))}
    </div>
  );
}

/** The full record, folded away: for the times one quote is not enough. */
function Everything({ person: p }: { person: ProspectDetail }) {
  const checks = Object.entries(p.acceptance_reasons?.criteria ?? {});
  return (
    <details>
      <summary>Everything we hold on {p.full_name}</summary>
      <div className="stack" style={{ paddingTop: 12 }}>
        <div className="facts">
          <div><strong>Buying power</strong><div>{tierWord(p.buyer_tier)}</div></div>
          <div><strong>Company size</strong><div>{p.size_band && p.size_band !== "unknown" ? `${p.size_band} people` : "Not known"}</div></div>
          <div><strong>Industry</strong><div>{p.industry ?? "Not known"}</div></div>
          <div><strong>Last judged</strong><div>{ago(p.last_evaluated_at)}</div></div>
        </div>
        {p.emails.length ? (
          <div>
            <h3>Addresses</h3>
            {p.emails.map((e) => (
              <div className="fact" key={e.address}>
                <strong>{e.address}</strong>
                <div className="small muted">
                  {[acquisitionWord(e.acquisition), emailStatusWord(e.status)].filter(Boolean).join("; ")}
                </div>
              </div>
            ))}
          </div>
        ) : null}
        {checks.length ? (
          <div>
            <h3>Checks</h3>
            {checks.map(([name, c]) => (
              <div className="fact" key={name}>
                <strong>{c.passed ? "Passed" : c.blocking ? "Failed" : "Not met"}: {sentence(name)}</strong>
                <div className="small muted">{c.detail}</div>
              </div>
            ))}
          </div>
        ) : null}
        <div>
          <h3>Evidence</h3>
          {p.person_evidence.map((e) => {
            const href = safeHref(e.source_url);
            return (
              <div className="fact" key={e.id}>
                <strong>{attributeWord(e.attribute)}</strong>
                <div>{e.value}</div>
                <div className="small muted">
                  {Math.round(e.confidence * 100)}% certain, {ago(e.observed_at)}
                  {href ? <>, <a href={href} target="_blank" rel="noreferrer noopener">source</a></> : null}
                </div>
              </div>
            );
          })}
        </div>
        <div><Chip group={p.blocker} /></div>
      </div>
    </details>
  );
}
