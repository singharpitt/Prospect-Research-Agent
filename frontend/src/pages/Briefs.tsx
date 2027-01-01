/** Briefs: say who you want, run it, read what came back. */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";

import FindWebsites from "../components/FindWebsites";
import { Chip, Failed, Field, Loading, errorText } from "../components/ui";
import {
  api, WANTED_FIELDS, type Brief, type BriefResults, type BriefRun, type BriefStatus,
  type IcpProfile, type SearchStatus, type WantedField,
} from "../lib/api";
import { ago } from "../lib/format";
import { BLOCKERS, briefStatusWord, COUNTRIES, country, fieldWord, plural } from "../lib/words";

const SIZES = ["1-10", "11-50", "51-200", "201-1000", "1000+"];

/** What the form holds. Lists stay as typed text until they are saved. */
interface Draft {
  name: string; status: BriefStatus; country: string; regions: string; cities: string;
  roles: string; keywords: string; excludes: string; websites: string;
  wanted: WantedField[]; required: WantedField[];
  limit: string; budget: string; size: string; gate: boolean; profile: string; notes: string;
}
const EMPTY: Draft = {
  name: "", status: "draft", country: "", regions: "", cities: "", roles: "", keywords: "",
  excludes: "", websites: "", wanted: ["person_email", "company_email", "phone"], required: [],
  limit: "50", budget: "0", size: "", gate: false, profile: "", notes: "",
};

const split = (text: string) => text.split(/[,\n]/).map((s) => s.trim()).filter(Boolean);
const websites = (text: string) => text.split(/[\s,;]+/).filter(Boolean);
const open = (level: string[]) => (level.length === 1 && level[0] === "all" ? "" : level.join(", "));

function toDraft(b: Brief): Draft {
  return {
    name: b.name, status: b.status, country: b.geography.country,
    regions: open(b.geography.regions), cities: open(b.geography.cities),
    roles: b.target_roles.join(", "), keywords: b.company_filters.keywords.join(", "),
    excludes: b.company_filters.name_excludes.join(", "),
    websites: (b.company_filters.websites ?? []).join("\n"),
    wanted: b.wanted_fields,
    required: b.wanted_fields.filter((f) => b.field_strictness[f] === "reject_if_missing"),
    limit: String(b.company_limit), budget: String(b.budget_cap),
    size: b.company_filters.size_band ?? "", gate: b.size_is_hard_gate,
    profile: b.icp_profile_key ?? "", notes: b.notes ?? "",
  };
}

function toBody(d: Draft) {
  return {
    name: d.name.trim(), status: d.status,
    geography: { country: d.country, regions: split(d.regions), cities: split(d.cities) },
    target_roles: split(d.roles),
    company_filters: {
      keywords: split(d.keywords), name_excludes: split(d.excludes),
      size_band: d.size || null, websites: websites(d.websites),
    },
    wanted_fields: d.wanted,
    field_strictness: Object.fromEntries(
      d.wanted.map((f) => [f, d.required.includes(f) ? "reject_if_missing" : "keep_blank"])),
    company_limit: Number(d.limit), budget_cap: Number(d.budget || 0),
    size_is_hard_gate: d.gate && Boolean(d.size),
    icp_profile_key: d.profile || null, notes: d.notes.trim() || null,
  };
}

export default function Briefs() {
  const { id } = useParams();
  const navigate = useNavigate();
  const briefs = useQuery({ queryKey: ["briefs"], queryFn: () => api.get<Brief[]>("/api/briefs") });

  if (briefs.isLoading) return <Loading what="briefs" />;
  if (briefs.isError) return <Failed error={briefs.error} what="Briefs" />;
  const all = briefs.data!;
  const current = id === "new" ? undefined : all.find((b) => b.id === id) ?? (id ? undefined : all[0]);

  return (
    <div className="split">
      <div className="side">
        <h1>Briefs</h1>
        <button className="btn wide" style={{ marginBottom: 8 }} onClick={() => navigate("/briefs/new")}>New brief</button>
        <Link className="btn line wide" style={{ marginBottom: 8 }} to="/briefs/automatic">Automatic search</Link>
        {all.map((b) => (
          <button key={b.id} className="list-btn" aria-pressed={b.id === current?.id}
            onClick={() => navigate(`/briefs/${b.id}`)}>
            <strong>{b.name}</strong>
            <span>{briefStatusWord(b.status)}, {country(b.geography.country)}</span>
          </button>
        ))}
        {all.length === 0 ? <p className="note">You have no briefs yet. Fill in the form to make the first.</p> : null}
      </div>
      {id && id !== "new" && !current ? (
        <div className="main panel"><p className="big">This brief no longer exists.</p></div>
      ) : (
        <Editor key={current?.id ?? "new"} brief={current} />
      )}
    </div>
  );
}

function Editor({ brief }: { brief?: Brief }) {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [asked] = useSearchParams();
  const [d, setD] = useState<Draft>(() => {
    if (brief) return toDraft(brief);
    // Home sends what was typed there.
    const industry = asked.get("industry") ?? "", city = asked.get("city") ?? "";
    return {
      ...EMPTY, keywords: industry, cities: city, country: asked.get("country") ?? "",
      name: industry ? [industry, city].filter(Boolean).join(", ") : "",
    };
  });
  const [said, setSaid] = useState<string | null>(null);
  const put = <K extends keyof Draft>(key: K, value: Draft[K]) => {
    setSaid(null);
    setD((old) => ({ ...old, [key]: value }));
  };
  const text = (key: keyof Draft) => ({
    id: `b-${key}`, value: d[key] as string,
    onChange: (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement>) =>
      put(key, e.target.value as never),
  });

  const search = useQuery({
    queryKey: ["search-status"], queryFn: () => api.get<SearchStatus>("/api/search-status"),
  });
  const profiles = useQuery({
    queryKey: ["icp-profiles"], queryFn: () => api.get<IcpProfile[]>("/api/icp/profiles"),
  });
  const runs = useQuery({
    queryKey: ["brief-runs", brief?.id], enabled: Boolean(brief),
    queryFn: () => api.get<BriefRun[]>(`/api/briefs/${brief!.id}/runs`),
    refetchInterval: (q) => (q.state.data?.[0]?.status === "running" ? 4000 : false),
  });
  const running = runs.data?.[0]?.status === "running";

  const save = useMutation({
    mutationFn: async (thenRun: boolean) => {
      const body = toBody(d);
      let saved = brief
        ? await api.patch<Brief>(`/api/briefs/${brief.id}`, body)
        : await api.post<Brief>("/api/briefs", body);
      // Creating always makes a draft, so a chosen status is a second step.
      if (!brief && d.status !== "draft") saved = await api.patch<Brief>(`/api/briefs/${saved.id}`, { status: d.status });
      if (!brief) {
        // Shown before the run starts: if the run is refused, the brief exists
        // and pressing the button again must not make another one.
        await qc.invalidateQueries({ queryKey: ["briefs"] });
        if (!thenRun) return { saved, thenRun };
      }
      if (thenRun) {
        try {
          await api.post(`/api/briefs/${saved.id}/run`);
        } catch (error) {
          if (!brief) navigate(`/briefs/${saved.id}`, { replace: true });
          throw error;
        }
      }
      return { saved, thenRun };
    },
    onSuccess: async ({ saved, thenRun }) => {
      setSaid(thenRun ? null : "Saved.");
      setD({ ...toDraft(saved), status: thenRun && saved.status === "draft" ? "active" : saved.status });
      await Promise.all(["briefs", "brief-runs", "brief-results"].map((k) => qc.invalidateQueries({ queryKey: [k] })));
      if (!brief) navigate(`/briefs/${saved.id}`, { replace: true });
    },
  });
  const stop = useMutation({
    mutationFn: () => api.post(`/api/briefs/${brief!.id}/stop`),
    onSettled: () => qc.invalidateQueries({ queryKey: ["brief-runs"] }),
  });
  const remove = useMutation({
    mutationFn: () => api.del(`/api/briefs/${brief!.id}`),
    onSuccess: async () => {
      navigate("/briefs", { replace: true });
      await qc.invalidateQueries({ queryKey: ["briefs"] });
    },
  });

  const connected = search.data?.connected;
  const sites = websites(d.websites).length;
  const nothingToRead = sites === 0;
  const incomplete = !d.name.trim() || !d.country || d.wanted.length === 0 || !(Number(d.limit) >= 1);
  const failure = save.error ?? stop.error ?? remove.error;

  const flip = (f: WantedField) => {
    const on = d.wanted.includes(f);
    setSaid(null);
    setD((old) => ({
      ...old,
      wanted: on ? old.wanted.filter((x) => x !== f) : [...old.wanted, f],
      required: on ? old.required.filter((x) => x !== f) : old.required,
    }));
  };

  return (
    <div className="main stack" style={{ gap: 4 }}>
      <RunPanel run={runs.data?.[0]} error={runs.error} known={Boolean(brief)}
        onStop={() => stop.mutate()} stopping={stop.isPending} />
      <form className="panel stack" onSubmit={(e) => {
        e.preventDefault();
        const submitter = (e.nativeEvent as SubmitEvent).submitter as HTMLButtonElement | null;
        save.mutate(submitter?.value === "run");
      }}>
        <div className="row">
          <Field id="b-name" label="Name" w="320px"><input {...text("name")} required maxLength={128} /></Field>
          <Field id="b-status" label="Status" w="160px">
            <select {...text("status")}>
              {(["draft", "active", "paused", "done"] as const).map((s) => <option key={s} value={s}>{briefStatusWord(s)}</option>)}
            </select>
          </Field>
        </div>

        <h3>Where to look</h3>
        <div className="row">
          <Field id="b-country" label="Country">
            <select {...text("country")} required>
              <option value="">Choose a country</option>
              {COUNTRIES.map((c) => <option key={c.code} value={c.code}>{c.name}</option>)}
            </select>
          </Field>
          <Field id="b-regions" label="Regions, empty means all"><input {...text("regions")} /></Field>
          <Field id="b-cities" label="Cities, empty means all"><input {...text("cities")} /></Field>
        </div>
        {connected ? (
          <FindWebsites status={search.data!} industry={d.keywords} country={d.country} city={d.cities || d.regions}
            chosen={websites(d.websites)} onIndustry={(v) => put("keywords", v)}
            onAdd={(found) => put("websites", [...websites(d.websites), ...found].join("\n"))} />
        ) : connected === false ? <p className="note">Web search is not connected. Paste websites instead.</p> : null}

        <h3>Companies to read</h3>
        <div>
          <Field id="b-websites" label={`Company websites you already have${sites ? ` (${sites})` : ""}`}>
            <textarea {...text("websites")} rows={5} spellCheck={false} placeholder={"acme.com\nstudio-example.nl"} />
          </Field>
          <p className="note" style={{ marginTop: 6 }}>
            One per line. Free, and needs nothing else.
            {" "}A run reads only these.
          </p>
        </div>

        <h3>Who to find there</h3>
        <div className="row">
          <Field id="b-roles" label="Roles to find, empty means every buyer" w="300px">
            <input {...text("roles")} placeholder="founder, head of marketing" />
          </Field>
          <Field id="b-excludes" label="Skip companies whose name contains" w="300px">
            <input {...text("excludes")} placeholder="recruitment, agency" />
          </Field>
        </div>
        <fieldset>
          <legend><h3>What to bring back</h3></legend>
          <div className="toggles">
            {WANTED_FIELDS.map((f) => (
              <button key={f} type="button" className="toggle" aria-pressed={d.wanted.includes(f)} onClick={() => flip(f)}>
                {fieldWord(f)}
              </button>
            ))}
          </div>
          {d.wanted.length ? (
            <div style={{ marginTop: 14 }}>
              <div className="label">Leave out anyone without</div>
              <div className="row" style={{ gap: "0 22px" }}>
                {d.wanted.map((f) => (
                  <label key={f} className="check">
                    <input type="checkbox" checked={d.required.includes(f)}
                      onChange={(e) => put("required", e.target.checked ? [...d.required, f] : d.required.filter((x) => x !== f))} />
                    {fieldWord(f)}
                  </label>
                ))}
              </div>
            </div>
          ) : <p className="note">Choose at least one.</p>}
        </fieldset>

        <h3>Limits</h3>
        <div className="row">
          <Field id="b-limit" label="Most companies to read" w="180px"><input {...text("limit")} type="number" min={1} max={500} required /></Field>
          <Field id="b-budget" label="Budget in ₹, 0 means free only" w="200px"><input {...text("budget")} type="number" min={0} step="any" /></Field>
          <Field id="b-size" label="Company size, optional" w="180px">
            <select {...text("size")}>
              <option value="">Any</option>
              {SIZES.map((s) => <option key={s} value={s}>{s} people</option>)}
            </select>
          </Field>
          <Field id="b-profile" label="Scoring" w="180px">
            <select {...text("profile")}>
              <option value="">Default</option>
              {profiles.data?.map((p) => <option key={p.key} value={p.key}>{p.name}</option>)}
            </select>
          </Field>
        </div>
        <label className="check">
          <input type="checkbox" checked={d.gate} disabled={!d.size} onChange={(e) => put("gate", e.target.checked)} />
          Leave out companies of another size. Unticked, this size is only listed first.
        </label>
        <Field id="b-notes" label="Notes"><textarea {...text("notes")} rows={2} /></Field>

        {said ? <div className="tell" role="status">{said}</div> : null}
        {failure ? <div className="alert" role="alert">{errorText(failure)}</div> : null}
        {nothingToRead ? <p className="muted">To run this brief, find or paste at least one company website above.</p> : null}
        <div className="acts">
          <button className="btn" value="run" disabled={save.isPending || incomplete || running || nothingToRead}>
            {running ? "Running" : save.isPending ? "Saving…" : "Save and run"}
          </button>
          <button className="btn line" value="save" disabled={save.isPending || incomplete}>Save</button>
          {brief ? (
            <>
              <a className="btn line" href={`/api/briefs/${brief.id}/export.csv?status=all`} download>Export results as CSV</a>
              <button type="button" className="text-btn" disabled={remove.isPending || running}
                onClick={() => {
                  if (window.confirm(`Delete the brief “${brief.name}” and its run history? The companies and people it found stay.`)) remove.mutate();
                }}>
                Delete brief
              </button>
            </>
          ) : null}
        </div>
      </form>
      {brief ? <Results brief={brief} running={running} last={runs.data?.[0]?.finished_at} /> : null}
      {runs.data && runs.data.length > 1 ? <History runs={runs.data.slice(1)} /> : null}
    </div>
  );
}

function RunPanel({ run, error, known, onStop, stopping }: {
  run?: BriefRun; error: unknown; known: boolean; onStop: () => void; stopping: boolean;
}) {
  const c = run?.counters ?? {};
  const running = run?.status === "running";
  const head = error ? "Run history did not load"
    : !run ? "Not run yet"
    : running ? "Running now"
    : run.status === "failed" ? "Last run failed"
    : run.status === "cancelled" ? "Last run was stopped" : "Last run finished";
  const total = c.companies_total ?? c.domains_found ?? 0;
  const line = !run ? (known ? "Results appear here after the first run." : "Save it, then run it. Results appear here.")
    : running ? (total ? `${plural(c.jobs_waiting ?? 0, "job")} left. You can leave this page.` : "Finding companies to read.")
    : run.last_error ? run.last_error
    : [
      `Ended ${ago(run.finished_at)}`,
      c.websites_over_limit ? `${plural(c.websites_over_limit, "website")} skipped, over your limit` : "",
      c.jobs_postponed ? `${plural(c.jobs_postponed, "job")} waiting for a website that refused us` : "",
      c.jobs_failed ? `${plural(c.jobs_failed, "job")} failed` : "",
      c.budget_stopped ? "stopped at your budget" : "",
    ].filter(Boolean).join(". ") + ".";
  const steps: [string, string, string][] = [
    ["Companies read", running && total ? `${c.companies_read ?? 0} of ${total}` : String(c.companies_read ?? 0), ""],
    ["Buyers found", String(c.buyers_found ?? 0), ""],
    ["Ready to contact", String(c.ready ?? 0), "g-ready"],
    ["More work can help", String(c.more_work ?? 0), "g-work"],
  ];
  return (
    <section className="run" aria-live="polite">
      <div className="head" style={{ margin: 0 }}>
        <div><h2>{head}</h2><p className="any">{line}</p></div>
        {running ? <button className="btn line" disabled={stopping} onClick={onStop}>{stopping ? "Stopping…" : "Stop"}</button> : null}
      </div>
      {run && run.status !== "failed" ? (
        <div className="steps">
          {steps.map(([t, n, css]) => <div key={t} className={`step ${css}`}><b>{n}</b><span>{t}</span></div>)}
        </div>
      ) : null}
    </section>
  );
}

function Results({ brief, running, last }: { brief: Brief; running: boolean; last?: string | null }) {
  const qc = useQueryClient();
  const results = useQuery({
    queryKey: ["brief-results", brief.id],
    queryFn: () => api.get<BriefResults>(`/api/briefs/${brief.id}/results`),
    refetchInterval: running ? 8000 : false,
  });
  // The run's last jobs land between two polls; read once more when it ends.
  useEffect(() => {
    if (last) void qc.invalidateQueries({ queryKey: ["brief-results", brief.id] });
  }, [last, brief.id, qc]);

  if (results.isError) return <Failed error={results.error} what="Results" />;
  if (!results.data || results.data.companies.length === 0) return null;
  const { people, companies, left_out } = results.data;
  const out = companies.filter((c) => c.excluded_because);
  const kept = companies.filter((c) => !c.excluded_because);

  return (
    <section className="panel stack" style={{ marginTop: 16 }}>
      <h2>{people.length ? `${plural(people.length, "person", "people")} at ${plural(new Set(people.map((p) => p.organization_id)).size, "company", "companies")}` : "Nobody matches yet"}</h2>
      {Object.keys(left_out).length ? (
        <p>Left out: {Object.entries(left_out).map(([why, n]) => `${n} ${why.toLowerCase()}`).join(", ")}.</p>
      ) : null}
      {people.length ? (
        <div className="scroll">
          <table className="cards" style={{ minWidth: 420 + 170 * brief.wanted_fields.length }}>
            <thead><tr>
              {["Person", "What blocks them", ...brief.wanted_fields.map((f) => fieldWord(f))].map((t) => <th key={t} scope="col">{t}</th>)}
            </tr></thead>
            <tbody>
              {people.map((p) => (
                <tr key={p.person_id}>
                  <th scope="row">
                    <Link className="strong" to={`/review/${p.prospect_id}`}>{p.full_name}</Link>
                    <div className="small">{[p.title, p.company_name].filter(Boolean).join(", ")}</div>
                  </th>
                  <td><Chip group={p.blocker} /></td>
                  {brief.wanted_fields.map((f) => <td key={f} data-l={fieldWord(f)}>{p.fields[f] || "–"}</td>)}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
      <details>
        <summary>{plural(kept.length, "company", "companies")} kept, {out.length} left out</summary>
        {[...kept, ...out].map((c) => (
          <div className="fact" key={c.id}>
            <Link className="strong" to={`/companies/${c.id}`}>{c.name}</Link>
            <div className="small">
              {c.excluded_because ?? (c.score === null ? "Still being read" : `${plural(c.buyers, "buyer")}, fit ${Math.round(c.score)}`)}
            </div>
          </div>
        ))}
      </details>
      <p className="note" style={{ margin: 0 }}>
        Results follow the saved brief: change a role or a limit, save, and this list changes with it. {BLOCKERS.nothing_published.title} means free search is finished.
      </p>
    </section>
  );
}

function History({ runs }: { runs: BriefRun[] }) {
  return (
    <details className="panel" style={{ marginTop: 16 }}>
      <summary>{plural(runs.length, "earlier run")}</summary>
      {runs.map((r) => (
        <div className="fact" key={r.id}>
          <strong>{{ succeeded: "Finished", failed: "Failed", cancelled: "Stopped", running: "Running" }[r.status] ?? r.status} {ago(r.finished_at ?? r.created_at)}</strong>
          <div className="small">
            {r.last_error ?? `${plural(r.counters?.companies_read ?? 0, "company", "companies")} read, ${plural(r.counters?.buyers_found ?? 0, "buyer")} found, ${r.counters?.ready ?? 0} ready`}
          </div>
        </div>
      ))}
    </details>
  );
}
