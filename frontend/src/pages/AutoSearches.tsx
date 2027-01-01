/** Searches that run by themselves. Nothing here ever writes to anybody. */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";

import { Failed, Field, Loading, errorText } from "../components/ui";
import { api, type AutoSearch, type WorldArea, type WorldSearch, type WorldSettings } from "../lib/api";
import { ago } from "../lib/format";
import { COUNTRIES, country, plural } from "../lib/words";

type Draft = Omit<AutoSearch, "id" | "brief_id" | "last_run_at" | "last_result" | "left" | "next_run_at">;
const BLANK: Draft = {
  name: "", country_code: "IN", places: [], queries: [], per_day: 2, shopify_only: false,
  enabled: true, icp_profile_key: null,
};
const KEY = ["auto-searches"];

export default function AutoSearches() {
  const [picked, setPicked] = useState<string | null>(null);
  const plans = useQuery({
    queryKey: KEY, queryFn: () => api.get<AutoSearch[]>("/api/auto-searches"), refetchInterval: 30_000,
  });
  const usage = useQuery({
    queryKey: ["search-status"],
    queryFn: () => api.get<{ connected: boolean; used: number; limit: number }>("/api/search-status"),
  });
  if (plans.isLoading) return <Loading what="automatic searches" />;
  if (plans.isError) return <Failed error={plans.error} what="Automatic searches" />;
  const all = plans.data!;
  const current = all.find((p) => p.id === picked);
  const world = picked !== "new" && !current;
  return (
    <>
      <div className="head">
        <div>
          <h1>Automatic search</h1>
          <p className="big" style={{ marginTop: 8 }}>New companies arrive every day. You only open Outreach and contact them.</p>
        </div>
        <Link to="/briefs">All briefs</Link>
      </div>
      {usage.data && !usage.data.connected ? <div className="alert" style={{ marginBottom: 16 }}>No search service is connected, so nothing can be searched.</div> : null}
      <div className="split">
        <div className="side">
          <button className="list-btn" aria-pressed={world} onClick={() => setPicked(null)}>
            <strong>Whole world</strong>
            <span className="small">Every country, by industry</span>
          </button>
          <h3 style={{ margin: "16px 0 8px" }}>Own lists</h3>
          <button className="btn wide" style={{ marginBottom: 8 }} onClick={() => setPicked("new")}>New automatic search</button>
          {all.map((p) => (
            <button key={p.id} className="list-btn" aria-pressed={p === current} onClick={() => setPicked(p.id)}>
              <strong>{p.name}</strong>
              <span className="small">{[country(p.country_code), !p.enabled ? "off" : p.left ? "on" : "finished"].join(", ")}</span>
            </button>
          ))}
          {usage.data ? <p className="note">{usage.data.used} of {usage.data.limit.toLocaleString("en-US")} free searches used this month. Automatic searches stop at 80%.</p> : null}
        </div>
        <div className="main">
          {world ? <World /> : <PlanForm key={current?.id ?? "new"} plan={current} onSaved={setPicked} />}
        </div>
      </div>
    </>
  );
}

const WORLD_KEY = ["world-search"];

function World() {
  const qc = useQueryClient();
  const world = useQuery({
    queryKey: WORLD_KEY, queryFn: () => api.get<WorldSearch>("/api/world-search"), refetchInterval: 30_000,
  });
  const [perDay, setPerDay] = useState<number | null>(null);
  const save = useMutation({
    mutationFn: (change: Partial<WorldSettings>) => {
      const { enabled, per_day, industries_off, countries_off } = world.data!;
      return api.put<WorldSearch>("/api/world-search", { enabled, per_day, industries_off, countries_off, ...change });
    },
    onSuccess: (saved) => { qc.setQueryData(WORLD_KEY, saved); setPerDay(null); },
  });
  const now = useMutation({
    mutationFn: () => api.post("/api/world-search/run"),
    onSuccess: () => qc.invalidateQueries({ queryKey: WORLD_KEY }),
  });
  if (world.isLoading) return <Loading what="the world search" />;
  if (world.isError) return <Failed error={world.error} what="The world search" />;
  const w = world.data!;
  const r = w.last_result;
  const failure = save.error ?? now.error;
  const toggle = (off: "industries_off" | "countries_off", key: string) =>
    save.mutate({ [off]: w[off].includes(key) ? w[off].filter((k) => k !== key) : [...w[off], key] });
  const table = (label: string, rows: WorldArea[], off: "industries_off" | "countries_off", filter: string) => (
    <table>
      <thead><tr><th>{label}</th><th>Searches</th><th>Companies</th></tr></thead>
      <tbody>
        {rows.map((a) => (
          <tr key={a.key}>
            <th scope="row">
              <label className="check">
                {/* Not `disabled` while saving: that would drop the keyboard focus. */}
                <input type="checkbox" checked={!w[off].includes(a.key)} aria-disabled={save.isPending}
                  onChange={() => { if (!save.isPending) toggle(off, a.key); }} />
                {a.name}
              </label>
            </th>
            <td>{a.searches}</td>
            <td>
              {a.companies
                ? <Link to={`/outreach?${filter}=${a.key}`} aria-label={`${a.companies} companies in ${a.name}`}>{a.companies}</Link>
                : 0}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
  return (
    <div className="panel stack">
      <div className="tell">
        <strong>
          {w.enabled ? "On." : "Switched off."} {plural(w.searched, "search", "searches")} done.
          {w.running ? " Searching now." : w.enabled ? ` Next run ${w.next_run_at && new Date(w.next_run_at) > new Date() ? ago(w.next_run_at) : "starts soon"}.` : ""}
        </strong>
        {w.last_run_at && r ? (
          <div>
            Last run {ago(w.last_run_at)}: {plural(r.websites_added ?? 0, "new website")} kept from {r.websites_seen ?? 0} seen.
            {r.stopped ? ` ${r.stopped}` : ""}
          </div>
        ) : null}
        <div>{plural(w.first_pass_left, "country and industry pair")} not searched yet.</div>
        <div>{w.used} of {w.limit.toLocaleString("en-US")} free searches used this month. This stops at {w.stops_at.toLocaleString("en-US")}.</div>
      </div>
      <div className="acts">
        <button className="btn" disabled={save.isPending} onClick={() => save.mutate({ enabled: !w.enabled })}>
          {w.enabled ? "Switch off" : "Switch on"}
        </button>
        <button className="btn line" disabled={now.isPending || w.running} onClick={() => now.mutate()}>Search now</button>
      </div>
      <form className="row" onSubmit={(e) => { e.preventDefault(); save.mutate({ per_day: perDay ?? w.per_day }); }}>
        <Field id="w-day" label="Searches a day" w="130px">
          <input id="w-day" type="number" min={1} max={30} required value={perDay ?? w.per_day} onChange={(e) => setPerDay(Number(e.target.value))} />
        </Field>
        <button className="btn line" disabled={save.isPending || perDay === null}>Save</button>
      </form>
      {failure ? <div className="alert" role="alert">{errorText(failure)}</div> : null}
      {now.isSuccess ? <div className="tell" role="status">Started. Reading websites can take an hour.</div> : null}
      <p className="note" style={{ margin: 0 }}>Untick what you do not want searched. The number of companies opens them in Outreach.</p>
      <div>
        <h2>Industries</h2>
        {w.groups.map((g) => (
          <section key={g.name} style={{ marginTop: 16 }}>
            <h3>{g.name}</h3>
            {table("Industry", g.industries, "industries_off", "industry")}
          </section>
        ))}
      </div>
      <div>
        <h2>Countries</h2>
        {table("Country", w.countries, "countries_off", "country")}
      </div>
    </div>
  );
}

function State({ plan: p }: { plan: AutoSearch }) {
  const r = p.last_result;
  const days = Math.ceil(p.left / p.per_day);
  return (
    <div className="tell">
      <strong>{!p.enabled ? "Switched off." : p.left ? `On. ${plural(p.left, "search", "searches")} left, about ${plural(days, "day")}.` : "Every search is done. Add more below."}</strong>
      {p.last_run_at && r ? (
        <div>
          Last run {ago(p.last_run_at)}: {plural(r.websites_added ?? 0, "new website")} kept from {r.websites_seen ?? 0} seen.
          {r.set_aside ? ` ${plural(r.set_aside, "company", "companies")} set aside as outside your area.` : ""}
          {r.stopped ? ` ${r.stopped}` : ""}
        </div>
      ) : <div>Not run yet. It starts within a few minutes.</div>}
      {p.next_run_at ? <div>Next run {new Date(p.next_run_at) > new Date() ? ago(p.next_run_at) : "starts soon"}.</div> : null}
      {p.brief_id ? <div><Link to={`/briefs/${p.brief_id}`}>See what it found</Link>, or <Link to={`/outreach?list=${p.brief_id}`}>contact them</Link></div> : null}
    </div>
  );
}

const lines = (text: string) => text.split("\n").map((l) => l.trim()).filter(Boolean);

function PlanForm({ plan, onSaved }: { plan?: AutoSearch; onSaved: (id: string | null) => void }) {
  const qc = useQueryClient();
  const [d, setD] = useState<Draft>(plan ?? BLANK);
  const [queries, setQueries] = useState(d.queries.join("\n"));
  const [places, setPlaces] = useState(d.places.join(", "));
  const refresh = () => qc.invalidateQueries({ queryKey: KEY });
  const save = useMutation({
    mutationFn: (enabled: boolean) => {
      const body: Draft = {
        name: d.name, country_code: d.country_code, per_day: d.per_day, shopify_only: d.shopify_only,
        icp_profile_key: d.icp_profile_key, enabled, queries: lines(queries),
        places: places.split(",").map((p) => p.trim()).filter(Boolean),
      };
      return plan ? api.put<AutoSearch>(`/api/auto-searches/${plan.id}`, body) : api.post<AutoSearch>("/api/auto-searches", body);
    },
    onSuccess: async (saved) => { await refresh(); setD(saved); onSaved(saved.id); },
  });
  const now = useMutation({
    mutationFn: () => api.post(`/api/auto-searches/${plan!.id}/run`), onSuccess: refresh,
  });
  const remove = useMutation({
    mutationFn: () => api.del(`/api/auto-searches/${plan!.id}`),
    onSuccess: async () => { onSaved(null); await refresh(); },
  });
  const failure = save.error ?? now.error ?? remove.error;
  return (
    <form className="panel stack" onSubmit={(e) => { e.preventDefault(); save.mutate(d.enabled); }}>
      {plan ? <State plan={plan} /> : null}
      <div className="row">
        <Field id="a-name" label="Name" w="260px">
          <input id="a-name" value={d.name} required maxLength={100} placeholder="UK shops" onChange={(e) => setD({ ...d, name: e.target.value })} />
        </Field>
        <Field id="a-country" label="Country" w="180px">
          <select id="a-country" value={d.country_code} onChange={(e) => setD({ ...d, country_code: e.target.value })}>
            {COUNTRIES.map((c) => <option key={c.code} value={c.code}>{c.name}</option>)}
          </select>
        </Field>
        <Field id="a-day" label="Searches a day" w="130px">
          <input id="a-day" type="number" min={1} max={10} required value={d.per_day} onChange={(e) => setD({ ...d, per_day: Number(e.target.value) })} />
        </Field>
      </div>
      <Field id="a-q" label="What to search, one on each line">
        <textarea id="a-q" rows={12} required value={queries} placeholder={"brass handicraft manufacturer moradabad contact us\nleather shoe factory agra contact us"}
          onChange={(e) => setQueries(e.target.value)} />
      </Field>
      <p className="note" style={{ margin: 0 }}>Name the product and the city, the way you would in Google. Each line is searched once, from the top.</p>
      <Field id="a-places" label="Keep only websites that name one of these places">
        <textarea id="a-places" rows={3} value={places} placeholder="Kanpur, Agra, Uttar Pradesh" onChange={(e) => setPlaces(e.target.value)} />
      </Field>
      <label className="check">
        <input type="checkbox" checked={d.shopify_only} onChange={(e) => setD({ ...d, shopify_only: e.target.checked })} />
        Keep only shops made with Shopify
      </label>
      {failure ? <div className="alert" role="alert">{errorText(failure)}</div> : null}
      {save.isSuccess ? <div className="tell" role="status">Saved.</div> : null}
      {now.isSuccess ? <div className="tell" role="status">Started. Reading websites can take an hour.</div> : null}
      <div className="acts">
        <button className="btn" disabled={save.isPending}>{save.isPending ? "Saving…" : "Save"}</button>
        {plan ? (
          <>
            <button type="button" className="btn line" disabled={save.isPending} onClick={() => save.mutate(!plan.enabled)}>
              {plan.enabled ? "Switch off" : "Switch on"}
            </button>
            {plan.left ? <button type="button" className="btn line" disabled={now.isPending} onClick={() => now.mutate()}>Search now</button> : null}
            <button type="button" className="text-btn" disabled={remove.isPending}
              onClick={() => { if (window.confirm(`Delete “${plan.name}”? Companies it found stay.`)) remove.mutate(); }}>Delete</button>
          </>
        ) : null}
      </div>
    </form>
  );
}
