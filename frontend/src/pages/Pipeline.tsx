/** Deals and results: what came out of the calls and emails. */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";

import { Failed, Field, Loading, Tabs, errorText } from "../components/ui";
import { api, type Deal, type DealStage, type OutreachResults, type ResultRow } from "../lib/api";
import { ago } from "../lib/format";
import { plural } from "../lib/words";

const STAGES: [DealStage, string][] = [
  ["interested", "Interested"], ["meeting", "Meeting"], ["quote", "Quote sent"], ["won", "Won"], ["lost", "Lost"],
];
export const MONEY = ["INR", "GBP", "EUR", "USD"];
/** Catalogue countries that use the euro. api/outreach.py keeps the same list. */
const EURO = ["AT", "BE", "DE", "ES", "FI", "FR", "GR", "IE", "IT", "NL", "PT"];
export const currencyFor = (country: string | null | undefined) =>
  !country || country === "IN" ? "INR" : country === "GB" ? "GBP" : EURO.includes(country) ? "EUR" : "USD";

export const money = (amount: number, currency: string) =>
  new Intl.NumberFormat(currency === "INR" ? "en-IN" : "en-GB", {
    style: "currency", currency, maximumFractionDigits: amount % 1 ? 2 : 0,
  }).format(amount);

/** One sum per currency; adding rupees to pounds would mean nothing. */
function sums(deals: Deal[]): string {
  const by = new Map<string, number>();
  for (const d of deals) if (d.amount) by.set(d.currency, (by.get(d.currency) ?? 0) + d.amount);
  return [...by].map(([c, n]) => money(n, c)).join(" and ");
}

export function useDeals() {
  return useQuery({ queryKey: ["deals"], queryFn: () => api.get<Deal[]>("/api/deals") });
}

export function Deals() {
  const deals = useDeals();
  const [stage, setStage] = useState<DealStage>("interested");
  const [picked, setPicked] = useState<string | null>(null);
  if (deals.isLoading) return <Loading what="deals" />;
  if (deals.isError) return <Failed error={deals.error} what="Deals" />;
  const all = deals.data!;
  const shown = all.filter((d) => d.stage === stage);
  const current = shown.find((d) => d.organization_id === picked) ?? shown[0];
  const open = sums(all.filter((d) => d.stage === "quote"));
  const won = sums(all.filter((d) => d.stage === "won"));
  return (
    <>
      {open || won ? (
        <p className="big" style={{ marginBottom: 16 }}>
          {[won && `Won: ${won}.`, open && `Waiting on quotes: ${open}.`].filter(Boolean).join(" ")}
        </p>
      ) : null}
      <Tabs<DealStage> label="Stage" value={stage} onPick={(s) => { setStage(s); setPicked(null); }}
        items={STAGES.map(([id, label]) => ({ id, label, count: all.filter((d) => d.stage === id).length }))} />
      <div className="split" style={{ marginTop: 16 }}>
        {current ? (
          <>
            <div className="side">
              {shown.map((d) => (
                <button key={d.organization_id} className="list-btn" aria-pressed={d === current}
                  onClick={() => setPicked(d.organization_id)}>
                  <strong>{d.company}</strong>
                  <span className="small">{[d.person, d.amount ? money(d.amount, d.currency) : null, ago(d.since)].filter(Boolean).join(", ")}</span>
                </button>
              ))}
            </div>
            <div className="main">
              <article className="panel stack">
                <h2><Link to={`/companies/${current.organization_id}`}>{current.company}</Link></h2>
                <DealForm key={current.organization_id} organizationId={current.organization_id}
                  deal={current} country={current.country} />
              </article>
            </div>
          </>
        ) : (
          <div className="main panel">
            <p className="big">
              {stage === "interested"
                ? "No company is interested yet. Save a call or an email answer as “Interested” and it appears here."
                : "No deal is at this stage."}
            </p>
          </div>
        )}
      </div>
    </>
  );
}

/** The deal of one company, on its own page. */
export function CompanyDeal({ organizationId, country }: { organizationId: string; country: string | null }) {
  const deals = useDeals();
  if (deals.isLoading) return <Loading what="the deal" />;
  if (deals.isError) return <Failed error={deals.error} what="The deal" />;
  const deal = deals.data!.find((d) => d.organization_id === organizationId);
  return (
    <div className="stack">
      <h3>Deal</h3>
      <DealForm key={`${deal?.stage}${deal?.since}`} organizationId={organizationId} deal={deal} country={country} />
    </div>
  );
}

function DealForm({ organizationId, deal, country }: {
  organizationId: string; deal?: Deal; country: string | null;
}) {
  const qc = useQueryClient();
  const [stage, setStage] = useState<DealStage | null>(deal?.stage ?? null);
  const [amount, setAmount] = useState(deal?.amount?.toString() ?? "");
  const [currency, setCurrency] = useState(deal?.currency ?? currencyFor(country));
  const [note, setNote] = useState(deal?.note ?? "");
  const refresh = () => Promise.all([["deals"], ["outreach"]].map((queryKey) => qc.invalidateQueries({ queryKey })));
  const save = useMutation({
    mutationFn: () => api.put<Deal>(`/api/organizations/${organizationId}/deal`, {
      stage, amount: amount === "" ? null : Number(amount), currency, note: note || null,
    }),
    onSuccess: refresh,
  });
  const remove = useMutation({
    mutationFn: () => api.del(`/api/organizations/${organizationId}/deal`), onSuccess: refresh,
  });
  const failure = save.error ?? remove.error;
  return (
    <form className="stack" onSubmit={(e) => { e.preventDefault(); save.mutate(); }}>
      <div>
        <div className="label">Stage</div>
        <div className="toggles">
          {STAGES.map(([id, label]) => (
            <button key={id} type="button" className="toggle" aria-pressed={id === stage} onClick={() => setStage(id)}>{label}</button>
          ))}
        </div>
      </div>
      <div className="row">
        <Field id="d-amount" label="Amount, optional" w="160px">
          <input id="d-amount" type="number" min="0" max="9999999999" step="0.01" value={amount} onChange={(e) => setAmount(e.target.value)} />
        </Field>
        <Field id="d-currency" label="Currency" w="110px">
          <select id="d-currency" value={currency} onChange={(e) => setCurrency(e.target.value)}>
            {MONEY.map((m) => <option key={m}>{m}</option>)}
          </select>
        </Field>
      </div>
      <Field id="d-note" label="Note, optional">
        <textarea id="d-note" rows={3} value={note} maxLength={4000} onChange={(e) => setNote(e.target.value)} />
      </Field>
      {failure ? <div className="alert" role="alert">Not saved. {errorText(failure)}</div> : null}
      {save.isSuccess ? <div className="tell" role="status">Saved.</div> : null}
      <div className="acts">
        <button className="btn" disabled={!stage || save.isPending}>{save.isPending ? "Saving…" : "Save deal"}</button>
        <Link className="btn line" to={`/quote/${organizationId}`}>{deal?.quote ? "Open quote" : "Make a quote"}</Link>
        {deal?.saved ? (
          <button type="button" className="text-btn" disabled={remove.isPending}
            onClick={() => { if (window.confirm("Remove this deal? Calls and emails stay.")) remove.mutate(); }}>
            Remove deal
          </button>
        ) : null}
      </div>
    </form>
  );
}

const TABLES: [keyof OutreachResults, string, string][] = [
  ["list", "By list", "List"], ["template", "By template", "Template"],
  ["channel", "Calls and messages", "How"], ["city", "By city", "City"],
];
const CHANNEL: Record<string, string> = { call: "Calls", email: "Emails", whatsapp: "WhatsApp" };

const share = (part: number, whole: number) => (part ? `${part} (${Math.round((100 * part) / whole)}%)` : "0");

export function Results() {
  const results = useQuery({
    queryKey: ["outreach", "results"], queryFn: () => api.get<OutreachResults>("/api/outreach/results"),
  });
  if (results.isLoading) return <Loading what="results" />;
  if (results.isError) return <Failed error={results.error} what="Results" />;
  const data = results.data!;
  const total = data.total[0];
  if (!total) {
    return (
      <div className="panel stack">
        <p className="big">Nobody is contacted yet. Results appear after your first saved call or message.</p>
        <div><Link className="btn" to="/outreach">Open today's list</Link></div>
      </div>
    );
  }
  const name = (group: keyof OutreachResults, r: ResultRow) =>
    group === "channel" ? CHANNEL[r.name] ?? r.name
      : r.name || (group === "city" ? "City not known" : "No template noted");
  return (
    <div className="stack">
      <p className="big">
        {plural(total.contacted, "company", "companies")} contacted, {total.answered} answered, {total.interested} interested, {total.won} won.
      </p>
      {total.contacted < 30 ? <p className="note" style={{ margin: 0 }}>Too few to compare yet. Trust a percentage only when its row has about 30 companies.</p> : null}
      {TABLES.filter(([group]) => data[group].length).map(([group, title, head]) => (
        <section className="panel" key={group}>
          <h2 style={{ marginBottom: 8 }}>{title}</h2>
          <div className="scroll">
            <table className="mid-table cards">
              <thead><tr>{[head, "Contacted", "Answered", "Interested", "Won"].map((t) => <th key={t} scope="col">{t}</th>)}</tr></thead>
              <tbody>
                {data[group].slice(0, 20).map((r) => (
                  <tr key={r.name}>
                    <th scope="row" className="strong">{name(group, r)}</th>
                    <td data-l="Contacted">{r.contacted}</td>
                    <td data-l="Answered">{share(r.answered, r.contacted)}</td>
                    <td data-l="Interested">{share(r.interested, r.contacted)}</td>
                    <td data-l="Won">{share(r.won, r.contacted)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      ))}
      <p className="note" style={{ margin: 0 }}>A company in two lists counts in both rows. An answer counts for the last template you sent before it.</p>
    </div>
  );
}
