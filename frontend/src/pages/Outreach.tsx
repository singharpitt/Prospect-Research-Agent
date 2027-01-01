/** Outreach: who to call or write to next, and what happened. */

import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { Link, NavLink, useParams, useSearchParams } from "react-router-dom";

import { ContactForm, ContactHistory, ReplyForm, waysFor } from "../components/outreach";
import { Failed, Field, Loading, Pager, Tabs, errorText } from "../components/ui";
import {
  api, type Channel, type ContactList, type CountryCount, type EmailTemplate, type IndustryCount, type OutreachList, type OutreachTarget, type OutreachView, type TodayList, type Way,
} from "../lib/api";
import { day, onDay } from "../lib/format";
import { COUNTRIES, country, outcomeWord, plural } from "../lib/words";
import { Deals, Results } from "./Pipeline";

const LIMIT = 50;
const VIEWS: Record<Channel, [OutreachView, string][]> = {
  call: [["due", "Due"], ["new", "Not called"], ["later", "Later"], ["interested", "Interested"], ["done", "Done"]],
  email: [["due", "Follow up"], ["new", "Not written to"], ["later", "Waiting"], ["interested", "Interested"], ["done", "Done"]],
};

export default function Outreach() {
  const { tab } = useParams();
  return (
    <>
      <div className="head">
        <h1>Outreach</h1>
        <nav className="nav" aria-label="Outreach">
          <NavLink to="/outreach" end>Today</NavLink>
          <NavLink to="/outreach/calls">Calls</NavLink>
          <NavLink to="/outreach/emails">Emails</NavLink>
          <NavLink to="/outreach/deals">Deals</NavLink>
          <NavLink to="/outreach/results">Results</NavLink>
          <NavLink to="/outreach/templates">Templates</NavLink>
        </nav>
      </div>
      {tab === "templates" ? <Templates /> : tab === "deals" ? <Deals /> : tab === "results" ? <Results />
        : tab === "calls" || tab === "emails" ? <Work key={tab} channel={tab === "emails" ? "email" : "call"} />
        : <Today />}
    </>
  );
}

/** When the operator's day began, wherever they are. */
function dayStart(): string {
  const d = new Date();
  d.setHours(0, 0, 0, 0);
  return d.toISOString();
}

function ListPicker({ id, lists, value, onPick }: {
  id: string; lists?: ContactList[]; value: string; onPick: (id: string) => void;
}) {
  return (
    <Field id={id} label="List" w="100%">
      <select id={id} value={value} onChange={(e) => onPick(e.target.value)}>
        <option value="">All lists</option>
        {lists?.map((l) => <option key={l.id} value={l.id}>{l.name} ({l.count})</option>)}
      </select>
    </Field>
  );
}

function AreaPickers({ id, countries, industries, country: where, industry, onPick }: {
  id: string; countries?: CountryCount[]; industries?: IndustryCount[];
  country: string; industry: string; onPick: (key: "country" | "industry", value: string) => void;
}) {
  return (
    <>
      <Field id={`${id}-country`} label="Country" w="120px">
        <select id={`${id}-country`} value={where} onChange={(e) => onPick("country", e.target.value)}>
          <option value="">Any</option>
          {countries?.map((c) => <option key={c.code} value={c.code}>{country(c.code)} ({c.count})</option>)}
        </select>
      </Field>
      <Field id={`${id}-industry`} label="Industry" w="120px">
        <select id={`${id}-industry`} value={industry} onChange={(e) => onPick("industry", e.target.value)}>
          <option value="">Any</option>
          {industries?.map((i) => <option key={i.key} value={i.key}>{i.name} ({i.count})</option>)}
        </select>
      </Field>
    </>
  );
}

function Today() {
  const [params, setParams] = useSearchParams();
  const list = params.get("list") ?? "";
  const where = params.get("country") ?? "";
  const industry = params.get("industry") ?? "";
  const [picked, setPicked] = useState<string | null>(null);
  const [said, setSaid] = useState<string | null>(null);
  const query = new URLSearchParams({ today: day(), since: dayStart(), list, country: where, industry });
  const pick = (key: string, value: string) => {
    setPicked(null);
    setParams((old) => {
      const next = new URLSearchParams(old);
      if (value) next.set(key, value);
      else next.delete(key);
      return next;
    }, { replace: true });
  };
  const work = useQuery({
    queryKey: ["outreach", "today", query.toString()],
    queryFn: () => api.get<TodayList>(`/api/outreach/today?${query}`),
    placeholderData: keepPreviousData,
  });
  if (work.isLoading) return <Loading what="today's list" />;
  if (work.isError) return <Failed error={work.error} what="Today's list" />;
  const { due, fresh, begun, per_day, lists, countries, industries } = work.data!;
  const all = [...due, ...fresh];
  const current = all.find((i) => i.target.organization_id === picked) ?? all[0];
  const group = (title: string, items: typeof all, none: string) => (
    <section style={{ marginBottom: 20 }}>
      <h3 style={{ marginBottom: 10 }}>{title}</h3>
      {items.length ? items.map((i) => (
        <button key={i.target.organization_id} className="list-btn" aria-pressed={i === current}
          onClick={() => { setPicked(i.target.organization_id); setSaid(null); }}>
          <strong>{i.target.company}</strong>
          <span className="small">
            {[{ call: "Call", email: "Email", whatsapp: "WhatsApp" }[i.channel], i.target.contacts[0]?.name, last(i.target, i.channel) || i.target.city].filter(Boolean).join(", ")}
          </span>
        </button>
      )) : <p>{none}</p>}
    </section>
  );
  return (
    <div className="split">
      <div className="side">
        <div className="row" style={{ gap: 10, marginBottom: 18 }}>
          <ListPicker id="day-list" lists={lists} value={list} onPick={(v) => pick("list", v)} />
          <AreaPickers id="day" countries={countries} industries={industries}
            country={where} industry={industry} onPick={pick} />
        </div>
        <div className="queue">
          {group(`Follow up, ${due.length}`, due, "Nothing is due today.")}
          {group(`New, ${fresh.length}`, fresh, begun >= per_day ? "You finished today's new companies." : "No new company is left in this list.")}
        </div>
        <p className="note">{plural(begun, "new company", "new companies")} contacted today. The list stops at {per_day} a day.</p>
      </div>
      <div className="main">
        {said ? <div className="tell" role="status" style={{ marginBottom: 12 }}>{said}</div> : null}
        {current ? (
          <One key={current.target.organization_id} target={current.target} channel={current.channel}
            onSaved={(text) => { setPicked(null); setSaid(text); }} />
        ) : <div className="panel"><p className="big">Nothing left for today.</p></div>}
      </div>
    </div>
  );
}

const FILTERS = ["q", "list", "country", "industry", "city", "named", "limited"];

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
  for (const key of FILTERS) if (get(key)) query.set(key, get(key));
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
            <ListPicker id="o-list" lists={list.data?.lists} value={get("list")} onPick={(v) => { setPicked(null); set({ list: v }); }} />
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
            <AreaPickers id="o" countries={list.data?.countries} industries={list.data?.industries}
              country={get("country")} industry={get("industry")}
              onPick={(key, v) => { setPicked(null); set({ [key]: v }); }} />
          </div>
          <div className="acts" style={{ gap: "0 20px", marginBottom: 12 }}>
            {([["named", "Owner or manager known"], ["limited", "Limited company"]] as const).map(([key, label]) => (
              <label className="check" key={key}>
                <input type="checkbox" checked={Boolean(get(key))}
                  onChange={(e) => { setPicked(null); set({ [key]: e.target.checked ? "true" : "" }); }} />
                {label}
              </label>
            ))}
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
            : list.data ? <Empty channel={channel} view={view} filtered={FILTERS.some(get)} /> : null}
        </div>
      </div>
    </>
  );
}

function last(t: OutreachTarget, channel: Way): string {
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

function One({ target: t, channel: first, onSaved }: {
  target: OutreachTarget; channel: Way; onSaved: (said: string) => void;
}) {
  const [channel, setChannel] = useState(first);
  return (
    <article className="panel stack">
      <div>
        <h2><Link to={`/companies/${t.organization_id}`}>{t.company}</Link></h2>
        <p className="big any" style={{ marginTop: 6 }}>{[t.product, t.city, country(t.country)].filter(Boolean).join(", ") || "No details known"}</p>
      </div>
      {t.contacts.length ? (
        <div className="facts">
          {t.contacts.map((c) => (
            <div key={c.name}><strong>{c.name}</strong><div>{c.role ?? "Role not known"}</div></div>
          ))}
        </div>
      ) : <p>No person is named. Ask for the owner.</p>}
      {t.found_in ? <p className="note" style={{ margin: 0 }}>From: {t.found_in}</p> : null}
      {waysFor(t).length > 1 ? (
        <div className="toggles" role="group" aria-label="How to reach them">
          {waysFor(t).map(([c, label]) => (
            <button key={c} className="toggle" aria-pressed={c === channel} onClick={() => setChannel(c)}>{label}</button>
          ))}
        </div>
      ) : null}
      <ReplyForm target={t} onSaved={onSaved} />
      <ContactForm key={channel} way={channel} target={t} onSaved={onSaved} />
      <div>
        <h3>History</h3>
        <ContactHistory events={t.events} />
      </div>
    </article>
  );
}

const KINDS: Record<Way, string> = { email: "Email", whatsapp: "WhatsApp", call: "Call script" };
const TURNS = ["first message", "follow-up 1", "follow-up 2"];

const BLANK: Omit<EmailTemplate, "id"> = { name: "", subject: "", body: "Hello {name},\n\n", signature: "", country_code: null, channel: "email", step: 1 };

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
            <strong>{t.name}</strong>
            <span className="small">{[KINDS[t.channel], t.channel !== "call" && TURNS[t.step - 1], t.country_code ? country(t.country_code) : "any country"].filter(Boolean).join(", ")}</span>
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
      const { name, body, country_code, channel, step } = d;
      const mail = channel === "email";
      const content = {
        name, body, country_code, channel, step: channel === "call" ? 1 : step,
        subject: mail ? d.subject : "", signature: mail ? d.signature : "",
      };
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
      <div className="row">
        <Field id="t-channel" label="Used for" w="180px">
          <select id="t-channel" value={d.channel} onChange={(e) => { save.reset(); setD({ ...d, channel: e.target.value as Way }); }}>
            {Object.entries(KINDS).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
          </select>
        </Field>
        {d.channel === "call" ? null : (
          <Field id="t-step" label="When" w="180px">
            <select id="t-step" value={d.step} onChange={(e) => { save.reset(); setD({ ...d, step: Number(e.target.value) }); }}>
              {TURNS.map((label, i) => <option key={label} value={i + 1}>{label}</option>)}
            </select>
          </Field>
        )}
      </div>
      <Field id="t-country" label="Use first for companies in">
        <select id="t-country" value={d.country_code ?? ""}
          onChange={(e) => { save.reset(); setD({ ...d, country_code: e.target.value || null }); }}>
          <option value="">Any country</option>
          {COUNTRIES.map((c) => <option key={c.code} value={c.code}>{c.name}</option>)}
        </select>
      </Field>
      {d.channel === "email" ? <Field id="t-subject" label="Subject"><input id="t-subject" value={d.subject} onChange={put("subject")} required maxLength={512} /></Field> : null}
      <Field id="t-body" label="Message"><textarea id="t-body" rows={12} value={d.body} onChange={put("body")} required /></Field>
      <p className="note" style={{ margin: 0 }}>
        {"{name}, {company}, {product} and {city} are filled in for each company. {finding} is the website problem you pick, or nothing."}
      </p>
      {d.channel === "email" ? <>
      <Field id="t-sign" label="Signature"><textarea id="t-sign" rows={4} value={d.signature} onChange={put("signature")} /></Field>
      <p className="note" style={{ margin: 0 }}>The signature is added on this computer. The AI service never gets it.</p>
      </> : null}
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
      <Link className="look" to="/outreach">Open today's list</Link>
      {c.due ? <Link className="look" to="/outreach/calls?view=due">{plural(c.due, "call")} due today</Link> : null}
      {e.due ? <Link className="look" to="/outreach/emails?view=due">{plural(e.due, "email")} to follow up</Link> : null}
    </>
  );
}
