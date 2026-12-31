/** Calling and writing to one company: used by Outreach, Review and Company. */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";

import {
  api, type CallOutcome, type Channel, type ContactEvent, type EmailDraft, type EmailTemplate,
  type OutreachTarget,
} from "../lib/api";
import { ago, day, onDay, safeTel } from "../lib/format";
import { outcomeWord } from "../lib/words";
import { Failed, Field, Loading, errorText } from "./ui";

const OUTCOMES: CallOutcome[] = [
  "no_answer", "call_back", "interested", "not_interested", "wrong_number",
];
/** Days until the next call, filled in for the operator to change. */
const NEXT: Partial<Record<CallOutcome, number>> = { no_answer: 1, call_back: 2, interested: 3 };

function useRefresh() {
  const qc = useQueryClient();
  return () => Promise.all(["outreach", "outreach-one"].map((k) =>
    qc.invalidateQueries({ queryKey: [k] })));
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
  const templates = useQuery({
    queryKey: ["email-templates"], queryFn: () => api.get<EmailTemplate[]>("/api/email-templates"),
  });
  const writer = useQuery({
    queryKey: ["email-writer"], queryFn: () => api.get<{ connected: boolean }>("/api/email-writer"),
  });
  const own = target.contacts.find((c) => c.name === person)?.email?.toLowerCase();
  const [to, setTo] = useState(own ?? target.emails[0] ?? "");
  const [who, setWho] = useState(person ?? target.contacts[0]?.name ?? "");
  const [picked, setPicked] = useState("");
  const [draft, setDraft] = useState<EmailDraft | null>(null);
  const [opened, setOpened] = useState(false);
  const [follow, setFollow] = useState(day(4));
  const template = picked || templates.data?.[0]?.id || "";
  const before = target.events.find((e) => e.channel === "email");

  const write = useMutation({
    mutationFn: (use_ai: boolean) => api.post<EmailDraft>("/api/outreach/draft", {
      organization_id: target.organization_id, template_id: template, person_name: who || null, use_ai,
    }),
    onSuccess: (d) => { setDraft(d); setOpened(false); },
  });
  const save = useMutation({
    mutationFn: () => api.post<ContactEvent>("/api/outreach/emails", {
      organization_id: target.organization_id, to, person_name: who || null,
      subject: draft!.subject, body: draft!.body, follow_up_on: follow || null,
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
  if (!templates.data!.length) {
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
            {templates.data!.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
          </select>
        </Field>
      </div>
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
              <strong>{outcomeWord(e.outcome)}</strong>
              <div>
                {[e.channel === "email" ? `to ${e.address}` : e.address, e.person_name, ago(e.created_at)].filter(Boolean).join(", ")}
              </div>
              {e.follow_up_on ? <div className="small">Next: {onDay(e.follow_up_on)}</div> : null}
              {e.note ? <div>{e.note}</div> : null}
            </div>
            <button className="text-btn" style={{ flexShrink: 0 }} disabled={undo.isPending} onClick={() => undo.mutate(e.id)}>Undo</button>
          </div>
          {e.body ? (
            <details>
              <summary>{e.subject}</summary>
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
  const [form, setForm] = useState<Channel | null>(null);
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
          <button className="toggle" aria-pressed={form === "call"} disabled={!t.phones.length}
            onClick={() => setForm(form === "call" ? null : "call")}>{t.phones.length ? "Call" : "No phone known"}</button>
          <button className="toggle" aria-pressed={form === "email"} disabled={!t.emails.length}
            onClick={() => setForm(form === "email" ? null : "email")}>{t.emails.length ? "Write an email" : "No email known"}</button>
        </div>
      )}
      {form === "call" ? <CallForm target={t} person={person} onSaved={done} /> : null}
      {form === "email" ? <EmailForm target={t} person={person} onSaved={done} /> : null}
      <ContactHistory events={t.events} />
    </div>
  );
}
