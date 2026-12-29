/**
 * Scoring: what makes a company worth the crawl.
 *
 * The form shows the parts an operator tunes. Everything else in a profile is
 * passed through unchanged, so editing one field never drops the rest.
 */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";

import { Failed, Field, Loading, errorText } from "../components/ui";
import { api, type IcpProfile } from "../lib/api";

type Def = Record<string, unknown>;
const WEIGHTS: [key: string, label: string][] = [
  ["weight_country", "Country"], ["weight_hiring_signal", "Hiring signal"], ["weight_size", "Size"],
  ["weight_function_fit", "Role match"], ["weight_completeness", "Complete record"],
];
const BUNDLED = "global_default";

const num = (v: unknown) => Number(v) || 0;
const list = (v: unknown) => (Array.isArray(v) ? v.join(", ") : "");
const split = (text: string) => text.split(",").map((s) => s.trim()).filter(Boolean);

export default function Scoring() {
  const qc = useQueryClient();
  const profiles = useQuery({
    queryKey: ["icp-profiles"], queryFn: () => api.get<IcpProfile[]>("/api/icp/profiles"),
  });
  /** A stored key, or null for a profile not saved yet. */
  const [key, setKey] = useState<string | null | undefined>(undefined);
  const [name, setName] = useState("");
  const [def, setDef] = useState<Def>({});
  const [countries, setCountries] = useState("");
  const [roles, setRoles] = useState("");
  const [isDefault, setIsDefault] = useState(false);
  const [said, setSaid] = useState<string | null>(null);

  const open = (p: IcpProfile, copy = false) => {
    setKey(copy ? null : p.key);
    setName(copy ? "" : p.name);
    setDef({ ...p.definition });
    setCountries(list(p.definition.allowed_countries));
    setRoles(list(p.definition.target_functions));
    setIsDefault(copy ? false : p.is_default);
    setSaid(null);
    save.reset();
    remove.reset();
  };

  const save = useMutation({
    mutationFn: async () => {
      const definition: Def = {
        ...def, name, allowed_countries: split(countries.toUpperCase()),
        target_functions: split(roles.toLowerCase()),
      };
      if (key) {
        return api.patch<IcpProfile>(`/api/icp/profiles/${encodeURIComponent(key)}`,
          { name, definition, is_default: isDefault });
      }
      const taken = new Set(profiles.data?.map((p) => p.key));
      const base = name.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_|_$/g, "").slice(0, 50) || "profile";
      let fresh = base;
      for (let n = 2; taken.has(fresh); n += 1) fresh = `${base}_${n}`;
      return api.post<IcpProfile>("/api/icp/profiles",
        { key: fresh, name, definition: { ...definition, key: fresh }, is_default: isDefault });
    },
    onSuccess: async (p) => {
      await qc.invalidateQueries({ queryKey: ["icp-profiles"] });
      open(p);
      setSaid("Saved. Each company gets its new score at its next check.");
    },
  });
  const remove = useMutation({
    mutationFn: (k: string) => api.del(`/api/icp/profiles/${encodeURIComponent(k)}`),
    onSuccess: async () => {
      setKey(undefined);
      await qc.invalidateQueries({ queryKey: ["icp-profiles"] });
    },
  });

  useEffect(() => {
    if (key === undefined && profiles.data?.length) {
      open(profiles.data.find((p) => p.is_default) ?? profiles.data[0]);
    }
  });

  if (profiles.isLoading) return <Loading what="scoring" />;
  if (profiles.isError) return <Failed error={profiles.error} what="Scoring" />;

  const total = WEIGHTS.reduce((n, [k]) => n + num(def[k]), 0);
  const badCountries = split(countries).filter((c) => !/^[a-z]{2}$/i.test(c));
  const failure = save.error ?? remove.error;
  const set = (k: string, v: unknown) => setDef((d) => ({ ...d, [k]: v }));

  return (
    <div className="split">
      <div className="side">
        <h1>Scoring</h1>
        <button className="btn wide" style={{ marginBottom: 8 }}
          onClick={() => open(profiles.data!.find((p) => p.is_default) ?? profiles.data![0], true)}>
          New scoring profile
        </button>
        {profiles.data!.map((p) => (
          <button key={p.key} className="list-btn" aria-pressed={p.key === key} onClick={() => open(p)}>
            <strong>{p.name}</strong>
            <span>{p.is_default ? "Default" : p.key === BUNDLED ? "Built in" : "For briefs that choose it"}</span>
          </button>
        ))}
      </div>
      <div className="main">
        <div className="weights" aria-hidden>
          {WEIGHTS.map(([k, label]) => (
            <div key={k} style={{ "--n": num(def[k]) } as React.CSSProperties}>
              <b>{num(def[k])}</b><span>{label}</span>
            </div>
          ))}
        </div>
        <form className="panel stack" onSubmit={(e) => { e.preventDefault(); setSaid(null); save.mutate(); }}>
          <h2>{total === 100 ? "Weights add up to 100" : `Weights add up to ${total}, aim for 100`}</h2>
          <div className="row">
            {WEIGHTS.map(([k, label]) => (
              <Field key={k} id={k} label={label} w="130px">
                <input id={k} type="number" min={0} max={100} step="any" value={String(def[k] ?? 0)}
                  onChange={(e) => set(k, e.target.value === "" ? 0 : Number(e.target.value))} />
              </Field>
            ))}
          </div>
          <div className="row">
            <Field id="pn" label="Profile name" w="300px">
              <input id="pn" required maxLength={128} value={name} onChange={(e) => setName(e.target.value)} />
            </Field>
            <Field id="pm" label="Most employees, empty means no limit" w="300px">
              <input id="pm" type="number" min={1} value={def.max_employee_count == null ? "" : String(def.max_employee_count)}
                onChange={(e) => set("max_employee_count", e.target.value === "" ? null : Number(e.target.value))} />
            </Field>
          </div>
          <Field id="pc" label="Allowed countries as two-letter codes, empty means any">
            <input id="pc" value={countries} onChange={(e) => setCountries(e.target.value)} placeholder="DE, NL, IN" />
          </Field>
          {badCountries.length ? <div className="alert">Not a two-letter code: {badCountries.join(", ")}</div> : null}
          <Field id="pf" label="Departments that matter">
            <input id="pf" value={roles} onChange={(e) => setRoles(e.target.value)} placeholder="sales, marketing" />
          </Field>
          <p>With no limit, size changes the rank but never rejects a company. A brief uses its own country instead of this list.</p>
          <div>
            <label className="check">
              <input type="checkbox" checked={Boolean(def.require_domain ?? true)} onChange={(e) => set("require_domain", e.target.checked)} />
              Company must have a working website
            </label>
            <label className="check">
              <input type="checkbox" checked={isDefault} onChange={(e) => setIsDefault(e.target.checked)}
                disabled={profiles.data!.find((p) => p.key === key)?.is_default} />
              Use for every company that no brief claims
            </label>
          </div>
          {said ? <div className="tell" role="status">{said}</div> : null}
          {failure ? <div className="alert" role="alert">Not saved. {errorText(failure)}</div> : null}
          <div className="acts">
            <button className="btn" disabled={save.isPending || badCountries.length > 0 || total <= 0}>
              {save.isPending ? "Saving…" : "Save scoring"}
            </button>
            {key && key !== BUNDLED ? (
              <button type="button" className="text-btn" disabled={remove.isPending}
                onClick={() => {
                  if (window.confirm(`Delete the scoring profile “${name}”? Briefs that use it go back to the default.`)) remove.mutate(key);
                }}>
                Delete profile
              </button>
            ) : null}
          </div>
        </form>
      </div>
    </div>
  );
}
