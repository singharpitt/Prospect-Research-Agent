/** Outreach: who to call or write to next, and what happened. */

import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { Link, NavLink, useParams, useSearchParams } from "react-router-dom";

import { CallForm, ContactHistory, EmailForm } from "../components/outreach";
import { Failed, Field, Loading, Pager, Tabs, errorText } from "../components/ui";
import {
  api, type Channel, type EmailTemplate, type OutreachList, type OutreachTarget, type OutreachView,
} from "../lib/api";
import { day, onDay } from "../lib/format";
import { outcomeWord, plural } from "../lib/words";

const LIMIT = 50;
const VIEWS: Record<Channel, [OutreachView, string][]> = {
  call: [["due", "Due"], ["new", "Not called"], ["later", "Later"], ["interested", "Interested"], ["done", "Done"]],
  email: [["due", "Follow up"], ["new", "Not written to"], ["later", "Waiting"], ["done", "Done"]],
};

export default function Outreach() {
  const { tab } = useParams();
  return (
    <>
      <div className="head">
        <h1>Outreach</h1>
        <nav className="nav" aria-label="Outreach">
          <NavLink to="/outreach" end>Calls</NavLink>
          <NavLink to="/outreach/emails">Emails</NavLink>
          <NavLink to="/outreach/templates">Templates</NavLink>
        </nav>
      </div>
      {tab === "templates" ? <Templates /> : <Work key={tab ?? "calls"} channel={tab === "emails" ? "email" : "call"} />}
    </>
  );
}

function Work({ channel }: { channel: Channel }) {
  const [params, setParams] = useSearchParams();
  const get = (key: string) => params.get(key) ?? "";
  const [said, setSaid] = useState<string | null>(null);
  const offset = Number(get("offset")) || 0;
  const view = VIEWS[channel].find(([v]) => v === get("view"))?.[0] ?? "new";
  const [picked, setPicked] = useState<string | null>(null);

  const set = (changes: Record<string, string>) => setParams((old) => {
    const next = new URLSearchParams(old);
    if (!("offset" in changes)) next.delete("offset");
    for (const [k, v] of Object.entries(changes)) {
      if (v) next.set(k, v);
      else next.delete(k);
    }
    return next;
  }, { replace: true });

  const [text, setText] = useState(get("q"));
  useEffect(() => {
    if (text.trim() === get("q")) return;
    const timer = setTimeout(() => set({ q: text.trim() }), 250);
    return () => clearTimeout(timer);
  });

  const query = new URLSearchParams({
    channel, today: day(), view, limit: String(LIMIT), offset: String(offset),
  });
  for (const key of ["q", "city"]) if (get(key)) query.set(key, get(key));
  const list = useQuery({
    queryKey: ["outreach", query.toString()],
    queryFn: () => api.get<OutreachList>(`/api/outreach?${query}`),
    placeholderData: keepPreviousData,
  });
  const items = list.data?.items ?? [];
  const current = items.find((t) => t.organization_id === picked) ?? items[0];

  return (
    <>
      <Tabs<OutreachView> label="State" value={view} onPick={(v) => { setPicked(null); set({ view: v }); }}
        items={VIEWS[channel].map(([id, label]) => ({ id, label, count: list.data?.counts[id] }))} />
      {said ? <div className="tell" role="status" style={{ marginTop: 12 }}>{said}</div> : null}
      <div className="split" style={{ marginTop: 16 }}>
        <div className="side">
          <div className="row" style={{ gap: 10, marginBottom: 12 }}>
            <Field id="o-q" label="Search" w="150px">
              <input id="o-q" type="search" value={text} placeholder="Name or phone"
                onChange={(e) => setText(e.target.value)} />
            </Field>
            <Field id="o-city" label="City" w="120px">
              <select id="o-city" value={get("city")} onChange={(e) => set({ city: e.target.value })}>
                <option value="">Any</option>
                {list.data?.cities.map((c) => <option key={c}>{c}</option>)}
              </select>
            </Field>
          </div>
          {list.isError ? <Failed error={list.error} what="The list" /> : list.isLoading ? <Loading what="companies" /> : null}
          <div className="queue">
            {items.map((t) => (
              <button key={t.organization_id} className="list-btn" aria-pressed={t === current}
                onClick={() => { setPicked(t.organization_id); setSaid(null); }}>
                <strong>{t.company}</strong>
                <span className="small">{[t.contacts[0]?.name, t.city, last(t, channel)].filter(Boolean).join(", ")}</span>
              </button>
            ))}
          </div>
          {list.data ? <Pager total={list.data.total} limit={LIMIT} offset={offset} what="companies"
            onMove={(o) => { setPicked(null); set({ offset: o ? String(o) : "" }); }} /> : null}
        </div>
        <div className="main">
          {current ? <One key={current.organization_id} target={current} channel={channel} onSaved={setSaid} />
            : list.data ? <Empty channel={channel} view={view} filtered={Boolean(get("q") || get("city"))} /> : null}
        </div>
      </div>
    </>
  );
}

function last(t: OutreachTarget, channel: Channel): string {
  const event = t.events.find((e) => e.channel === channel);
  if (!event) return "";
  return event.follow_up_on ? `${outcomeWord(event.outcome).toLowerCase()}, next ${onDay(event.follow_up_on)}` : outcomeWord(event.outcome).toLowerCase();
}

function Empty({ channel, view, filtered }: { channel: Channel; view: OutreachView; filtered: boolean }) {
  return (
    <div className="panel stack">
      <p className="big">
        {filtered ? "No company here matches."
          : view === "due" ? "Nothing is due today."
          : view === "new" ? `No company is waiting for a first ${channel === "call" ? "call" : "email"}.`
          : "No company is here yet."}
      </p>
      {!filtered && view === "new" ? <div><Link className="btn" to="/companies/import">Import a list</Link></div> : null}
    </div>
  );
}

function One({ target: t, channel, onSaved }: {
  target: OutreachTarget; channel: Channel; onSaved: (said: string) => void;
}) {
  return (
    <article className="panel stack">
      <div>
        <h2><Link to={`/companies/${t.organization_id}`}>{t.company}</Link></h2>
        <p className="big any" style={{ marginTop: 6 }}>{[t.product, t.city].filter(Boolean).join(", ") || "No details known"}</p>
      </div>
      {t.contacts.length ? (
        <div className="facts">
          {t.contacts.map((c) => (
            <div key={c.name}><strong>{c.name}</strong><div>{c.role ?? "Role not known"}</div></div>
          ))}
        </div>
      ) : <p>No person is named. Ask for the owner.</p>}
      {t.found_in ? <p className="note" style={{ margin: 0 }}>From: {t.found_in}</p> : null}
      {channel === "call" ? <CallForm target={t} onSaved={onSaved} /> : <EmailForm target={t} onSaved={onSaved} />}
      <div>
        <h3>History</h3>
        <ContactHistory events={t.events} />
      </div>
    </article>
  );
}

const BLANK: Omit<EmailTemplate, "id"> = { name: "", subject: "", body: "Hello {name},\n\n", signature: "" };

function Templates() {
  const [picked, setPicked] = useState<string | null>(null);
  const list = useQuery({
    queryKey: ["email-templates"], queryFn: () => api.get<EmailTemplate[]>("/api/email-templates"),
  });
  if (list.isLoading) return <Loading what="templates" />;
  if (list.isError) return <Failed error={list.error} what="Templates" />;
  const all = list.data!;
  const current = picked === "new" ? undefined : all.find((t) => t.id === picked) ?? all[0];
  return (
    <div className="split">
      <div className="side">
        <button className="btn wide" style={{ marginBottom: 8 }} onClick={() => setPicked("new")}>New template</button>
        {all.map((t) => (
          <button key={t.id} className="list-btn" aria-pressed={t.id === current?.id} onClick={() => setPicked(t.id)}>
            <strong>{t.name}</strong><span>{t.subject}</span>
          </button>
        ))}
      </div>
      <div className="main"><TemplateForm key={current?.id ?? "new"} template={current} onSaved={setPicked} /></div>
    </div>
  );
}

function TemplateForm({ template, onSaved }: { template?: EmailTemplate; onSaved: (id: string | null) => void }) {
  const qc = useQueryClient();
  const [d, setD] = useState<Omit<EmailTemplate, "id">>(template ?? BLANK);
  const refresh = () => qc.invalidateQueries({ queryKey: ["email-templates"] });
  const save = useMutation({
    mutationFn: () => {
      const { name, subject, body, signature } = d;
      const content = { name, subject, body, signature };
      return template
        ? api.patch<EmailTemplate>(`/api/email-templates/${template.id}`, content)
        : api.post<EmailTemplate>("/api/email-templates", content);
    },
    onSuccess: async (saved) => { await refresh(); onSaved(saved.id); },
  });
  const remove = useMutation({
    mutationFn: () => api.del(`/api/email-templates/${template!.id}`),
    onSuccess: async () => { onSaved(null); await refresh(); },
  });
  const put = (key: keyof typeof d) => (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => {
    save.reset();
    setD({ ...d, [key]: e.target.value });
  };
  const failure = save.error ?? remove.error;
  return (
    <form className="panel stack" onSubmit={(e) => { e.preventDefault(); save.mutate(); }}>
      <Field id="t-name" label="Template name, only you see it"><input id="t-name" value={d.name} onChange={put("name")} required maxLength={128} /></Field>
      <Field id="t-subject" label="Subject"><input id="t-subject" value={d.subject} onChange={put("subject")} required maxLength={512} /></Field>
      <Field id="t-body" label="Message"><textarea id="t-body" rows={12} value={d.body} onChange={put("body")} required /></Field>
      <p className="note" style={{ margin: 0 }}>
        {"{name}, {company}, {product} and {city} are filled in for each company."}
      </p>
      <Field id="t-sign" label="Signature"><textarea id="t-sign" rows={4} value={d.signature} onChange={put("signature")} /></Field>
      <p className="note" style={{ margin: 0 }}>The signature is added on this computer. The AI service never gets it.</p>
      {failure ? <div className="alert" role="alert">Not saved. {errorText(failure)}</div> : null}
      {save.isSuccess ? <div className="tell" role="status">Saved.</div> : null}
      <div className="acts">
        <button className="btn" disabled={save.isPending}>{save.isPending ? "Saving…" : "Save template"}</button>
        {template ? (
          <button type="button" className="text-btn" disabled={remove.isPending}
            onClick={() => { if (window.confirm(`Delete the template “${template.name}”? Emails you already logged stay.`)) remove.mutate(); }}>
            Delete template
          </button>
        ) : null}
      </div>
    </form>
  );
}

/** For Home: how many calls and follow-ups are due today. */
export function DueToday() {
  const ask = (channel: Channel) => {
    const query = new URLSearchParams({ channel, today: day(), view: "due", limit: "1" });
    return { queryKey: ["outreach", "home", channel, day()], queryFn: () => api.get<OutreachList>(`/api/outreach?${query}`) };
  };
  const calls = useQuery(ask("call"));
  const emails = useQuery(ask("email"));
  if (!calls.data || !emails.data) return null;
  const c = calls.data.counts, e = emails.data.counts;
  return (
    <>
      <Link className="look" to={`/outreach?view=${c.due ? "due" : "new"}`}>
        {c.due ? `${plural(c.due, "call")} due today` : `${plural(c.new, "company", "companies")} you have not called`}
      </Link>
      {e.due ? <Link className="look" to="/outreach/emails?view=due">{plural(e.due, "email")} to follow up</Link> : null}
    </>
  );
}
