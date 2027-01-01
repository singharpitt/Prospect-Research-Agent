/** Calling and writing to one company: used by Outreach, Review and Company. */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";

import {
  api, type CallOutcome, type ContactEvent, type EmailDraft, type EmailTemplate,
  type OutreachTarget, type ReplyOutcome, type SiteCheck, type Way,
} from "../lib/api";
import { ago, day, onDay, safeHref, safeTel } from "../lib/format";
import { country, outcomeWord } from "../lib/words";
import { Failed, Field, Loading, errorText } from "./ui";

const OUTCOMES: CallOutcome[] = [
  "no_answer", "call_back", "interested", "not_interested", "wrong_number",
];
/** Days until the next call, filled in for the operator to change. */
const NEXT: Partial<Record<CallOutcome, number>> = { no_answer: 1, call_back: 2, interested: 3 };

function useRefresh() {
  const qc = useQueryClient();
  return () => Promise.all(["outreach", "outreach-one", "deals"].map((k) =>
    qc.invalidateQueries({ queryKey: [k] })));
}

function useTemplates() {
  return useQuery({
    queryKey: ["email-templates"], queryFn: () => api.get<EmailTemplate[]>("/api/email-templates"),
  });
}

/** Days until the next message. After the third, silence is an answer. */
const NEXT_MESSAGE = [4, 7];
const nextMessage = (sent: number) => (sent < NEXT_MESSAGE.length ? day(NEXT_MESSAGE[sent]) : "");

function Insistence({ sent }: { sent: number }) {
  if (!sent) return null;
  return (
    <div className="tell">
      {sent >= 3 ? `${sent} messages have no answer. Stop here, or call once.`
        : `${sent === 1 ? "1 message has" : `${sent} messages have`} no answer yet. This is follow-up ${sent}.`}
    </div>
  );
}

/** What to say, beside the number. Written in Templates. */
function CallScript({ target, who }: { target: OutreachTarget; who: string }) {
  const templates = useTemplates();
  const scripts = templates.data?.filter((t) => t.channel === "call") ?? [];
  const [picked, setPicked] = useState<string | null>(null);
  const current = scripts.find((t) => t.id === picked) ?? suited(scripts, target.country, 0);
  const text = useQuery({
    queryKey: ["script", current?.id, current?.body, target.organization_id, who], enabled: Boolean(current),
    queryFn: () => api.post<EmailDraft>("/api/outreach/draft", {
      organization_id: target.organization_id, template_id: current!.id, person_name: who || null,
    }),
  });
  if (!current) return null;
  return (
    <details open>
      <summary>What to say</summary>
      {scripts.length > 1 ? (
        <div className="toggles" style={{ marginBottom: 12 }}>
          {scripts.map((t) => (
            <button key={t.id} type="button" className="toggle" aria-pressed={t === current} onClick={() => setPicked(t.id)}>{t.name}</button>
          ))}
        </div>
      ) : null}
      {text.error ? <Failed error={text.error} what="The script" />
        : <p style={{ whiteSpace: "pre-wrap" }}>{text.data?.body ?? "Loading…"}</p>}
    </details>
  );
}

export function CallForm({ target, person, onSaved }: {
  target: OutreachTarget; person?: string; onSaved?: (said: string) => void;
}) {
  const refresh = useRefresh();
  const names = target.contacts.map((c) => c.name);
  const [who, setWho] = useState(person ?? names[0] ?? "");
  const [phone, setPhone] = useState(target.phones[0] ?? "");
  const [outcome, setOutcome] = useState<CallOutcome | null>(null);
  const [follow, setFollow] = useState("");
  const [note, setNote] = useState("");
  const save = useMutation({
    mutationFn: () => api.post<ContactEvent>("/api/outreach/calls", {
      organization_id: target.organization_id, outcome, phone: phone || null,
      person_name: who || null, note: note || null, follow_up_on: follow || null,
    }),
    onSuccess: async () => {
      onSaved?.(`${target.company}: ${outcomeWord(outcome).toLowerCase()}${follow ? `, call again ${onDay(follow)}` : ""}.`);
      setOutcome(null); setNote(""); setFollow("");
      await refresh();
    },
  });
  const tel = safeTel(phone);

  if (!target.phones.length) return <p>No phone number is known for this company.</p>;
  return (
    <div className="stack">
      {target.country === "GB" ? (
        <p className="note" style={{ margin: 0 }}>UK number. Check it on the TPS or CTPS do-not-call register before a first call.</p>
      ) : null}
      <div className="row">
        {target.phones.length > 1 ? (
          <Field id="call-phone" label="Number" w="200px">
            <select id="call-phone" value={phone} onChange={(e) => setPhone(e.target.value)}>
              {target.phones.map((p) => <option key={p}>{p}</option>)}
            </select>
          </Field>
        ) : null}
        {names.length > 1 ? (
          <Field id="call-who" label="Who you call" w="220px">
            <select id="call-who" value={who} onChange={(e) => setWho(e.target.value)}>
              {names.map((n) => <option key={n}>{n}</option>)}
            </select>
          </Field>
        ) : null}
        {tel ? <a className="btn" href={tel}>Call {phone}</a> : <strong className="big">{phone}</strong>}
      </div>
      <CallScript target={target} who={who} />
      <div>
        <div className="label">What happened?</div>
        <div className="toggles">
          {OUTCOMES.map((o) => (
            <button key={o} type="button" className="toggle" aria-pressed={o === outcome}
              onClick={() => {
                setOutcome(o);
                setFollow(NEXT[o] === undefined ? "" : day(NEXT[o]));
              }}>
              {outcomeWord(o)}
            </button>
          ))}
        </div>
      </div>
      {outcome ? (
        <>
          <div className="row">
            {NEXT[outcome] !== undefined ? (
              <Field id="call-next" label="Call again on" w="180px">
                <input id="call-next" type="date" value={follow} min={day()} onChange={(e) => setFollow(e.target.value)} />
              </Field>
            ) : null}
            <Field id="call-note" label="Note, optional" w="320px">
              <input id="call-note" value={note} maxLength={4000} onChange={(e) => setNote(e.target.value)} />
            </Field>
          </div>
          {save.error ? <div className="alert" role="alert">Not saved. {errorText(save.error)}</div> : null}
          <div className="acts">
            <button className="btn" disabled={save.isPending} onClick={() => save.mutate()}>
              {save.isPending ? "Saving…" : "Save call"}
            </button>
          </div>
        </>
      ) : null}
    </div>
  );
}

const MISSING: Record<string, string> = {
  name: "the person's name", product: "what the company makes", city: "the city",
  company: "the company name",
};

export function EmailForm({ target, person, onSaved }: {
  target: OutreachTarget; person?: string; onSaved?: (said: string) => void;
}) {
  const refresh = useRefresh();
  const templates = useTemplates();
  const sent = target.unanswered.email;
  const mails = templates.data?.filter((t) => t.channel === "email") ?? [];
  const writer = useQuery({
    queryKey: ["email-writer"], queryFn: () => api.get<{ connected: boolean }>("/api/email-writer"),
  });
  const own = target.contacts.find((c) => c.name === person)?.email?.toLowerCase();
  const [to, setTo] = useState(own ?? target.emails[0] ?? "");
  const [who, setWho] = useState(person ?? target.contacts[0]?.name ?? "");
  const [picked, setPicked] = useState("");
  const [draft, setDraft] = useState<EmailDraft | null>(null);
  const [opened, setOpened] = useState(false);
  const [follow, setFollow] = useState(nextMessage(sent));
  const [finding, setFinding] = useState("");
  const template = picked || suited(mails, target.country, sent)?.id || "";
  const chosen = mails.find((t) => t.id === template);
  const before = target.events.find((e) => e.channel === "email");

  const write = useMutation({
    mutationFn: (use_ai: boolean) => api.post<EmailDraft>("/api/outreach/draft", {
      organization_id: target.organization_id, template_id: template, person_name: who || null, use_ai, finding: finding || null,
    }),
    onSuccess: (d) => { setDraft(d); setOpened(false); },
  });
  const save = useMutation({
    mutationFn: () => api.post<ContactEvent>("/api/outreach/emails", {
      organization_id: target.organization_id, to, person_name: who || null,
      subject: draft!.subject, body: draft!.body, follow_up_on: follow || null,
      template_name: chosen?.name ?? null,
    }),
    onSuccess: async () => {
      setDraft(null);
      onSaved?.(`Email to ${target.company} saved as sent.`);
      await refresh();
    },
  });

  if (!target.emails.length) return <p>No email address is known for this company.</p>;
  if (templates.isLoading) return <Loading what="templates" />;
  if (templates.isError) return <Failed error={templates.error} what="Templates" />;
  if (!mails.length) {
    return <p>Write a template first. <Link to="/outreach/templates">Open templates</Link></p>;
  }
  const gmail = draft
    ? `https://mail.google.com/mail/?${new URLSearchParams({ view: "cm", fs: "1", to, su: draft.subject, body: draft.body })}`
    : "";

  return (
    <div className="stack">
      {before ? (
        <div className="tell">You wrote to this company {ago(before.created_at)}, at {before.address}.</div>
      ) : null}
      <Insistence sent={sent} />
      <CheckFirst target={target} email />
      {chosen?.country_code && target.country && chosen.country_code !== target.country ? (
        <div className="tell">This template is for {country(chosen.country_code)}. This company is in {country(target.country)}.</div>
      ) : null}
      <div className="row">
        <Field id="mail-to" label="To" w="240px">
          <select id="mail-to" value={to} onChange={(e) => setTo(e.target.value)}>
            {target.emails.map((a) => <option key={a}>{a}</option>)}
          </select>
        </Field>
        <Field id="mail-who" label="Name to use" w="200px">
          <select id="mail-who" value={who} onChange={(e) => { setWho(e.target.value); setDraft(null); }}>
            <option value="">Sir/Madam</option>
            {target.contacts.map((c) => <option key={c.name}>{c.name}</option>)}
          </select>
        </Field>
        <Field id="mail-template" label="Template" w="200px">
          <select id="mail-template" value={template} onChange={(e) => { setPicked(e.target.value); setDraft(null); }}>
            {mails.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
          </select>
        </Field>
      </div>
      {target.website ? (
        <SiteProblems organizationId={target.organization_id} picked={finding}
          onPick={(s) => { setFinding(s); setDraft(null); }} />
      ) : null}
      <div className="acts">
        <button className="btn" disabled={write.isPending} onClick={() => write.mutate(false)}>Use template</button>
        {writer.data?.connected ? (
          <button className="btn line" disabled={write.isPending} onClick={() => write.mutate(true)}>
            {write.isPending && write.variables ? "Writing…" : "Write with AI"}
          </button>
        ) : null}
      </div>
      {write.error ? <div className="alert" role="alert">{errorText(write.error)}</div> : null}
      {draft ? (
        <>
          {draft.missing.length ? (
            <div className="tell">
              Not known: {draft.missing.map((m) => MISSING[m] ?? m).join(", ")}. A general word is used. Read it before you send.
            </div>
          ) : null}
          {draft.written_by === "ai" ? <p className="note" style={{ margin: 0 }}>AI wrote this. Check every fact before you send.</p> : null}
          <Field id="mail-subject" label="Subject">
            <input id="mail-subject" value={draft.subject} maxLength={512}
              onChange={(e) => setDraft({ ...draft, subject: e.target.value })} />
          </Field>
          <Field id="mail-body" label="Message">
            <textarea id="mail-body" rows={12} value={draft.body}
              onChange={(e) => setDraft({ ...draft, body: e.target.value })} />
          </Field>
          <div className="acts">
            <a className="btn" href={gmail} target="_blank" rel="noreferrer noopener" onClick={() => setOpened(true)}>
              Open in Gmail
            </a>
            <span>Send it there, then come back and press “I sent it”.</span>
          </div>
          <div className="row">
            <Field id="mail-next" label="Remind me on" w="180px">
              <input id="mail-next" type="date" value={follow} min={day()} onChange={(e) => setFollow(e.target.value)} />
            </Field>
            <button className={opened ? "btn" : "btn line"} disabled={save.isPending || !draft.subject.trim() || !draft.body.trim()}
              onClick={() => save.mutate()}>
              {save.isPending ? "Saving…" : "I sent it"}
            </button>
          </div>
          {opened ? <p className="note" style={{ margin: 0 }}>If you changed the text in Gmail, change it here too, so the record is exact.</p> : null}
          {save.error ? <div className="alert" role="alert">Not saved. {errorText(save.error)}</div> : null}
        </>
      ) : null}
    </div>
  );
}

/** The message for this turn: for this country first, then for any country. */
function suited(all: EmailTemplate[], where: string | null, sent: number): EmailTemplate | undefined {
  const turn = all.filter((t) => t.step === Math.min(sent + 1, 3));
  const from = turn.length ? turn : all;
  return from.find((t) => where && t.country_code === where) ?? from.find((t) => !t.country_code) ?? from[0];
}

function CheckFirst({ target, email }: { target: OutreachTarget; email?: boolean }) {
  if (!target.check_first) return null;
  if (target.country !== "GB") {
    return email ? (
      <div className="tell">
        In {country(target.country)}, companies usually must agree before a marketing email. Call first and ask.
      </div>
    ) : null;
  }
  const search = new URLSearchParams({ q: target.company });
  return (
    <div className="tell">
      No page shows a limited company here, so the owner may be a sole trader. In the UK a sole trader
      must agree before you write to them. <a href={`https://find-and-update.company-information.service.gov.uk/search/companies?${search}`}
        target="_blank" rel="noreferrer noopener">Check Companies House</a>
    </div>
  );
}

/** Opens a WhatsApp chat with the text filled in. The operator presses send. */
export function WhatsAppForm({ target, person, onSaved }: {
  target: OutreachTarget; person?: string; onSaved?: (said: string) => void;
}) {
  const refresh = useRefresh();
  const templates = useTemplates();
  const all = templates.data?.filter((t) => t.channel === "whatsapp") ?? [];
  const sent = target.unanswered.whatsapp;
  const [phone, setPhone] = useState(target.mobiles[0] ?? "");
  const [who, setWho] = useState(person ?? target.contacts[0]?.name ?? "");
  const [picked, setPicked] = useState("");
  const [edited, setEdited] = useState<string | null>(null);
  const [opened, setOpened] = useState(false);
  const [follow, setFollow] = useState(nextMessage(sent));
  const chosen = all.find((t) => t.id === picked) ?? suited(all, target.country, sent);
  const draft = useQuery({
    queryKey: ["script", chosen?.id, chosen?.body, target.organization_id, who], enabled: Boolean(chosen),
    queryFn: () => api.post<EmailDraft>("/api/outreach/draft", {
      organization_id: target.organization_id, template_id: chosen!.id, person_name: who || null,
    }),
  });
  const text = edited ?? draft.data?.body ?? "";
  const save = useMutation({
    mutationFn: () => api.post<ContactEvent>("/api/outreach/whatsapp", {
      organization_id: target.organization_id, phone, person_name: who || null, body: text,
      template_name: chosen?.name ?? null, follow_up_on: follow || null,
    }),
    onSuccess: async () => {
      onSaved?.(`WhatsApp message to ${target.company} saved as sent.`);
      await refresh();
    },
  });
  if (!target.mobiles.length) return <p>No mobile number is known for this company.</p>;
  if (templates.isLoading) return <Loading what="messages" />;
  if (templates.isError) return <Failed error={templates.error} what="Messages" />;
  return (
    <div className="stack">
      <Insistence sent={sent} />
      <CheckFirst target={target} />
      <div className="row">
        <Field id="wa-to" label="Mobile" w="180px">
          <select id="wa-to" value={phone} onChange={(e) => setPhone(e.target.value)}>
            {target.mobiles.map((m) => <option key={m}>{m}</option>)}
          </select>
        </Field>
        <Field id="wa-who" label="Name to use" w="200px">
          <select id="wa-who" value={who} onChange={(e) => { setWho(e.target.value); setEdited(null); }}>
            <option value="">Sir/Madam</option>
            {target.contacts.map((c) => <option key={c.name}>{c.name}</option>)}
          </select>
        </Field>
        {all.length ? (
          <Field id="wa-template" label="Message" w="200px">
            <select id="wa-template" value={chosen?.id} onChange={(e) => { setPicked(e.target.value); setEdited(null); }}>
              {all.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
            </select>
          </Field>
        ) : null}
      </div>
      {draft.error ? <Failed error={draft.error} what="The message" /> : null}
      <Field id="wa-body" label="Text">
        <textarea id="wa-body" rows={7} value={text} maxLength={4000} onChange={(e) => setEdited(e.target.value)} />
      </Field>
      <div className="acts">
        {text.trim() ? (
          <a className="btn" target="_blank" rel="noreferrer noopener" onClick={() => setOpened(true)}
            href={`https://wa.me/${phone.replace(/\D/g, "")}?text=${encodeURIComponent(text)}`}>Open in WhatsApp</a>
        ) : null}
        <span>Press send there, then come back.</span>
      </div>
      <div className="row">
        <Field id="wa-next" label="Remind me on" w="180px">
          <input id="wa-next" type="date" value={follow} min={day()} onChange={(e) => setFollow(e.target.value)} />
        </Field>
        <button className={opened ? "btn" : "btn line"} disabled={save.isPending || !text.trim()} onClick={() => save.mutate()}>
          {save.isPending ? "Saving…" : "I sent it"}
        </button>
      </div>
      <p className="note" style={{ margin: 0 }}>WhatsApp can block a number that writes to many strangers. Keep it to a few a day, one by one.</p>
      {save.error ? <div className="alert" role="alert">Not saved. {errorText(save.error)}</div> : null}
    </div>
  );
}

const WAYS: [Way, string][] = [["call", "Call"], ["whatsapp", "WhatsApp"], ["email", "Email"]];

export function waysFor(t: OutreachTarget): [Way, string][] {
  const open = { call: t.phones.length, whatsapp: t.mobiles.length, email: t.emails.length };
  return WAYS.filter(([w]) => open[w]);
}

export function ContactForm({ way, ...rest }: {
  way: Way; target: OutreachTarget; person?: string; onSaved?: (said: string) => void;
}) {
  return way === "call" ? <CallForm {...rest} /> : way === "email" ? <EmailForm {...rest} /> : <WhatsAppForm {...rest} />;
}

/** Problems on the company's website. With `onPick`, one can go in the email. */
export function SiteProblems({ organizationId, picked, onPick }: {
  organizationId: string; picked?: string; onPick?: (sentence: string) => void;
}) {
  const qc = useQueryClient();
  const key = ["site-check", organizationId];
  const saved = useQuery({
    queryKey: key, staleTime: Infinity,
    queryFn: () => api.get<SiteCheck>(`/api/organizations/${organizationId}/site-check`),
  });
  const now = useMutation({
    mutationFn: () => api.post<SiteCheck>(`/api/organizations/${organizationId}/site-check`),
    onSuccess: (d) => {
      qc.setQueryData(key, d);
      if (picked && !d.findings.some((f) => f.sentence === picked)) onPick?.("");
    },
  });
  if (saved.isLoading) return null;
  if (saved.isError) return <Failed error={saved.error} what="The website check" />;
  const d = saved.data!;
  return (
    <div>
      <div className="label">Website problems</div>
      {d.findings.length ? d.findings.map((f) => {
        const href = safeHref(f.url);
        const text = <>{f.sentence} {href ? <a href={href} target="_blank" rel="noreferrer noopener">Look</a> : null}</>;
        return onPick ? (
          <label className="check" key={f.sentence}>
            <input type="checkbox" checked={picked === f.sentence}
              onChange={(e) => onPick(e.target.checked ? f.sentence : "")} />
            <span className="any">{text}</span>
          </label>
        ) : <p className="any" key={f.sentence}>{text}</p>;
      }) : <p>{d.read_at ? "No problem found on the home page." : "No home page is saved yet."}</p>}
      {now.error ? <div className="alert" role="alert">{errorText(now.error)}</div> : null}
      <div className="acts">
        <button type="button" className="btn line sm" disabled={now.isPending} onClick={() => now.mutate()}>
          {now.isPending ? "Reading the website, up to a minute…" : "Check website now"}
        </button>
        <span className="small">
          {d.live ? "Read just now." : d.read_at ? `From a copy saved ${ago(d.read_at)}. Check now before you mention a problem.` : ""}
        </span>
      </div>
    </div>
  );
}

const REPLIES: ReplyOutcome[] = ["replied", "interested", "not_interested", "bounced"];

/** What came back after an email. Shown once something was sent. */
export function ReplyForm({ target, onSaved }: { target: OutreachTarget; onSaved?: (said: string) => void }) {
  const refresh = useRefresh();
  const channel = target.events.find((e) => e.outcome === "sent")?.channel;
  const [outcome, setOutcome] = useState<ReplyOutcome | null>(null);
  const [follow, setFollow] = useState("");
  const [note, setNote] = useState("");
  const save = useMutation({
    mutationFn: () => api.post<ContactEvent>("/api/outreach/replies", {
      organization_id: target.organization_id, channel, outcome, note: note || null, follow_up_on: follow || null,
    }),
    onSuccess: async () => {
      onSaved?.(`${target.company}: ${outcomeWord(outcome).toLowerCase()}.`);
      setOutcome(null); setNote(""); setFollow("");
      await refresh();
    },
  });
  if (!channel) return null;
  return (
    <div className="stack">
      <div>
        <div className="label">Did they answer your {channel === "email" ? "email" : "WhatsApp message"}?</div>
        <div className="toggles">
          {REPLIES.map((o) => (
            <button key={o} type="button" className="toggle" aria-pressed={o === outcome}
              onClick={() => { setOutcome(o); setFollow(o === "interested" ? day(1) : ""); }}>
              {outcomeWord(o)}
            </button>
          ))}
        </div>
      </div>
      {outcome ? (
        <>
          <div className="row">
            {outcome === "replied" || outcome === "interested" ? (
              <Field id="reply-next" label="Remind me on" w="180px">
                <input id="reply-next" type="date" value={follow} min={day()} onChange={(e) => setFollow(e.target.value)} />
              </Field>
            ) : null}
            <Field id="reply-note" label="Note, optional" w="320px">
              <input id="reply-note" value={note} maxLength={4000} onChange={(e) => setNote(e.target.value)} />
            </Field>
          </div>
          {save.error ? <div className="alert" role="alert">Not saved. {errorText(save.error)}</div> : null}
          <div className="acts">
            <button className="btn" disabled={save.isPending} onClick={() => save.mutate()}>
              {save.isPending ? "Saving…" : "Save answer"}
            </button>
          </div>
        </>
      ) : null}
    </div>
  );
}

export function ContactHistory({ events }: { events: ContactEvent[] }) {
  const refresh = useRefresh();
  const undo = useMutation({
    mutationFn: (id: string) => api.post(`/api/outreach/events/${id}/undo`),
    onSuccess: refresh,
  });
  if (!events.length) return <p>Nothing yet. No call or email is saved.</p>;
  return (
    <div>
      {undo.error ? <div className="alert" role="alert">Not undone. {errorText(undo.error)}</div> : null}
      {events.map((e) => (
        <div className="fact" key={e.id}>
          <div className="head" style={{ margin: 0, alignItems: "start", flexWrap: "nowrap" }}>
            <div className="any">
              <strong>{e.channel === "whatsapp" && e.outcome === "sent" ? "WhatsApp sent" : outcomeWord(e.outcome)}</strong>
              <div>
                {[e.outcome === "sent" ? `to ${e.address}` : e.address, e.person_name, ago(e.created_at)].filter(Boolean).join(", ")}
              </div>
              {e.follow_up_on ? <div className="small">Next: {onDay(e.follow_up_on)}</div> : null}
              {e.note ? <div>{e.note}</div> : null}
            </div>
            <button className="text-btn" style={{ flexShrink: 0 }} disabled={undo.isPending} onClick={() => undo.mutate(e.id)}>Undo</button>
          </div>
          {e.body ? (
            <details>
              <summary>{e.subject || "Message"}</summary>
              <p style={{ whiteSpace: "pre-wrap" }}>{e.body}</p>
            </details>
          ) : null}
        </div>
      ))}
    </div>
  );
}

/** Buttons and history for a company met on another screen. */
export function ContactPanel({ organizationId, person }: { organizationId: string; person?: string }) {
  const [form, setForm] = useState<Way | null>(null);
  const [said, setSaid] = useState<string | null>(null);
  const one = useQuery({
    queryKey: ["outreach-one", organizationId],
    queryFn: () => api.get<OutreachTarget>(`/api/organizations/${organizationId}/outreach`),
  });
  if (one.isLoading) return <Loading what="calls and emails" />;
  if (one.isError) return <Failed error={one.error} what="Calls and emails" />;
  const t = one.data!;
  const done = (text: string) => { setSaid(text); setForm(null); };
  return (
    <div className="stack">
      <h3>Calls and emails</h3>
      {!person && t.contacts.length ? (
        <p>Ask for {t.contacts.map((c) => (c.role ? `${c.name} (${c.role})` : c.name)).join(", ")}.</p>
      ) : null}
      {said ? <div className="tell" role="status">{said}</div> : null}
      {t.off_limits ? <p>This company is on your do-not-contact list.</p> : (
        <div className="toggles">
          {waysFor(t).map(([w, label]) => (
            <button key={w} className="toggle" aria-pressed={form === w} onClick={() => setForm(form === w ? null : w)}>{label}</button>
          ))}
          {waysFor(t).length ? null : <p>No phone or email is known.</p>}
        </div>
      )}
      {form ? <ContactForm key={form} way={form} target={t} person={person} onSaved={done} /> : null}
      {t.off_limits ? null : <ReplyForm target={t} onSaved={done} />}
      <ContactHistory events={t.events} />
    </div>
  );
}
