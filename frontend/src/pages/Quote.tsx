/** A quote for one company. The browser's own "Save as PDF" makes the file. */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useParams } from "react-router-dom";

import { Failed, Field, Loading, errorText } from "../components/ui";
import { api, type Deal, type EmailTemplate, type OutreachTarget, type Quote as QuoteData } from "../lib/api";
import { day } from "../lib/format";
import { BY_COUNTRY, MONEY, money, useDeals } from "./Pipeline";

export default function Quote() {
  const { id = "" } = useParams();
  const deals = useDeals();
  const target = useQuery({
    queryKey: ["outreach-one", id], queryFn: () => api.get<OutreachTarget>(`/api/organizations/${id}/outreach`),
  });
  const templates = useQuery({
    queryKey: ["email-templates"], queryFn: () => api.get<EmailTemplate[]>("/api/email-templates"),
  });
  const failure = deals.error ?? target.error ?? templates.error;
  if (failure) return <Failed error={failure} what="The quote" />;
  if (!deals.data || !target.data || !templates.data) return <Loading what="the quote" />;
  const t = target.data;
  const deal = deals.data.find((d) => d.organization_id === id);
  const earlier = deals.data.find((d) => d.quote)?.quote;
  const start: QuoteData = deal?.quote ?? {
    made_on: day(), valid_until: day(15), time_needed: "", note: "",
    // An email signature, without the "Regards," line above the name.
    sender: earlier?.sender ?? (templates.data.find((x) => x.signature)?.signature ?? "").replace(/^[^\n]*,\s*\n/, ""),
    receiver: [t.contacts[0]?.name, t.company, t.city].filter(Boolean).join("\n"),
    items: [{ what: "", amount: "" }],
    currency: deal?.currency ?? BY_COUNTRY[t.country ?? ""] ?? "INR",
  };
  return <QuoteForm id={id} company={t.company} start={start} />;
}

const long = (iso: string) => {
  const [y, m, d] = iso.split("-").map(Number);
  return new Date(y!, m! - 1, d).toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric" });
};

function QuoteForm({ id, company, start }: { id: string; company: string; start: QuoteData }) {
  const qc = useQueryClient();
  const [q, setQ] = useState(start);
  const put = (changes: Partial<QuoteData>) => { save.reset(); setQ({ ...q, ...changes }); };
  const item = (i: number, changes: Partial<QuoteData["items"][number]>) =>
    put({ items: q.items.map((x, n) => (n === i ? { ...x, ...changes } : x)) });
  const save = useMutation({
    mutationFn: () => api.put<Deal>(`/api/organizations/${id}/quote`, {
      made_on: q.made_on, sender: q.sender, receiver: q.receiver, currency: q.currency,
      time_needed: q.time_needed, note: q.note, valid_until: q.valid_until || null, items: q.items,
    }),
    onSuccess: async (deal) => {
      setQ(deal.quote!);
      await qc.invalidateQueries({ queryKey: ["deals"] });
      const title = document.title;
      // The file name the browser suggests.
      document.title = `${deal.quote!.number} ${company}`;
      // After the new number is on the page.
      setTimeout(() => { window.print(); document.title = title; }, 100);
    },
  });
  const total = q.items.reduce((n, i) => n + (Number(i.amount) || 0), 0);
  return (
    <div className="split">
      <form className="side panel stack no-print" onSubmit={(e) => { e.preventDefault(); save.mutate(); }}>
        <Link to="/outreach/deals">Back to deals</Link>
        <h1 style={{ fontSize: 34, margin: 0 }}>Quote for {company}</h1>
        {q.items.map((x, i) => (
          <div className="row" key={i} style={{ gap: 8 }}>
            <Field id={`q-what-${i}`} label={`Work ${i + 1}`} w="100%">
              <input id={`q-what-${i}`} required maxLength={300} value={x.what} placeholder="Stock sheet with low stock alert"
                onChange={(e) => item(i, { what: e.target.value })} />
            </Field>
            <Field id={`q-amount-${i}`} label="Price" w="120px">
              <input id={`q-amount-${i}`} type="number" min="0" max="9999999999" step="0.01" required value={x.amount}
                onChange={(e) => item(i, { amount: e.target.value })} />
            </Field>
            {q.items.length > 1 ? <button type="button" className="text-btn" onClick={() => put({ items: q.items.filter((_, n) => n !== i) })}>Remove</button> : null}
          </div>
        ))}
        <div><button type="button" className="btn line sm" disabled={q.items.length >= 30}
          onClick={() => put({ items: [...q.items, { what: "", amount: "" }] })}>Add work</button></div>
        <div className="row">
          <Field id="q-cur" label="Currency" w="110px">
            <select id="q-cur" value={q.currency} onChange={(e) => put({ currency: e.target.value })}>{MONEY.map((m) => <option key={m}>{m}</option>)}</select>
          </Field>
          <Field id="q-time" label="Time needed" w="150px">
            <input id="q-time" value={q.time_needed} maxLength={200} placeholder="2 weeks" onChange={(e) => put({ time_needed: e.target.value })} />
          </Field>
          <Field id="q-made" label="Date" w="150px"><input id="q-made" type="date" required value={q.made_on} onChange={(e) => put({ made_on: e.target.value })} /></Field>
          <Field id="q-valid" label="Valid until" w="150px"><input id="q-valid" type="date" value={q.valid_until ?? ""} onChange={(e) => put({ valid_until: e.target.value || null })} /></Field>
        </div>
        <Field id="q-to" label="To"><textarea id="q-to" rows={3} required maxLength={1000} value={q.receiver} onChange={(e) => put({ receiver: e.target.value })} /></Field>
        <Field id="q-from" label="From"><textarea id="q-from" rows={4} required maxLength={1000} value={q.sender} onChange={(e) => put({ sender: e.target.value })} /></Field>
        <Field id="q-note" label="Payment and notes, optional">
          <textarea id="q-note" rows={3} maxLength={2000} value={q.note} placeholder="Half before the work starts, half after it is finished." onChange={(e) => put({ note: e.target.value })} />
        </Field>
        {save.error ? <div className="alert" role="alert">Not saved. {errorText(save.error)}</div> : null}
        <button className="btn" disabled={save.isPending}>{save.isPending ? "Saving…" : "Save and make PDF"}</button>
        <p className="note" style={{ margin: 0 }}>In the print window choose “Save as PDF”. The deal moves to “Quote sent”.</p>
      </form>
      <article className="main sheet">
        <header>
          <h2>Quote</h2>
          <div>{q.number ? <strong>{q.number}</strong> : null}<div>{long(q.made_on || day())}</div></div>
        </header>
        <div className="parties">
          <div><strong>From</strong><p>{q.sender}</p></div>
          <div><strong>To</strong><p>{q.receiver}</p></div>
        </div>
        <table>
          <thead><tr><th scope="col">Work</th><th scope="col">Price</th></tr></thead>
          <tbody>
            {q.items.map((x, i) => <tr key={i}><td>{x.what || "…"}</td><td>{money(Number(x.amount) || 0, q.currency)}</td></tr>)}
          </tbody>
          <tfoot><tr><th scope="row">Total</th><td>{money(total, q.currency)}</td></tr></tfoot>
        </table>
        {q.time_needed ? <p><strong>Time needed:</strong> {q.time_needed}</p> : null}
        {q.valid_until ? <p><strong>Valid until:</strong> {long(q.valid_until)}</p> : null}
        {q.note ? <p style={{ whiteSpace: "pre-wrap" }}>{q.note}</p> : null}
      </article>
    </div>
  );
}
