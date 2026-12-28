/**
 * ICP profiles — create and tune the scoring that decides which companies are
 * worth spending budget on.
 *
 * The editor exposes the fields an operator actually tunes (countries,
 * weights, size handling, target functions); everything else in the profile
 * definition (country weights map, exclusion patterns) is passed through
 * unchanged, so editing one field never silently drops the rest.
 */

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, ApiError, type IcpProfile } from "../lib/api";
import { ErrorBox, Loading, Pill } from "../components/primitives";

type Def = Record<string, unknown>;

function asNum(v: unknown, fallback = 0): number {
  return typeof v === "number" ? v : Number(v) || fallback;
}
function asList(v: unknown): string {
  return Array.isArray(v) ? v.join(", ") : "";
}
function splitList(text: string): string[] {
  return text.split(",").map((s) => s.trim()).filter(Boolean);
}

export default function Icp() {
  const qc = useQueryClient();
  const [selected, setSelected] = useState<string | null>(null);
  const [def, setDef] = useState<Def>({});
  const [name, setName] = useState("");
  const [newKey, setNewKey] = useState("");
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const profiles = useQuery({
    queryKey: ["icp-profiles"],
    queryFn: () => api.get<IcpProfile[]>("/api/icp/profiles"),
  });
  const invalidate = () => qc.invalidateQueries({ queryKey: ["icp-profiles"] });

  function open(p: IcpProfile) {
    setSelected(p.key);
    setDef({ ...p.definition });
    setName(p.name);
    setCreating(false);
    setError(null);
  }

  function openNew() {
    const base = profiles.data?.find((p) => p.is_default) ?? profiles.data?.[0];
    setSelected(null);
    setCreating(true);
    setNewKey("");
    setName("");
    setDef(base ? { ...base.definition } : {});
    setError(null);
  }

  const save = useMutation({
    mutationFn: async () => {
      const definition: Record<string, unknown> = { ...def, name };
      if (creating) {
        definition.key = newKey;
        return api.post<IcpProfile>("/api/icp/profiles", {
          key: newKey,
          name,
          definition,
        });
      }
      return api.patch<IcpProfile>(`/api/icp/profiles/${selected}`, { name, definition });
    },
    onSuccess: (p) => {
      invalidate();
      setCreating(false);
      setSelected(p.key);
      setError(null);
    },
    onError: (e) => setError(e instanceof ApiError ? e.message : "Could not save."),
  });

  const remove = useMutation({
    mutationFn: (key: string) => api.del(`/api/icp/profiles/${key}`),
    onSuccess: () => {
      invalidate();
      setSelected(null);
    },
    onError: (e) => setError(e instanceof ApiError ? e.message : "Could not delete."),
  });

  const editing = selected !== null || creating;
  const set = (key: string, value: unknown) => setDef((d) => ({ ...d, [key]: value }));
  const weight = (key: string, label: string) => (
    <div className="field" key={key}>
      <label>{label}</label>
      <input
        type="number"
        min={0}
        value={asNum(def[key])}
        onChange={(e) => set(key, Number(e.target.value))}
      />
    </div>
  );

  return (
    <div className="page briefs-page">
      <div className="briefs-list">
        <div className="list-head">
          <span>ICP profiles</span>
          <button className="btn primary" onClick={openNew}>+ New</button>
        </div>
        {profiles.isLoading ? (
          <Loading what="profiles" />
        ) : profiles.isError ? (
          <ErrorBox error={profiles.error} />
        ) : (
          profiles.data!.map((p) => (
            <button
              key={p.key}
              className={`brief-item${selected === p.key ? " active" : ""}`}
              onClick={() => open(p)}
            >
              <div className="brief-item-top">
                <span className="brief-item-name">{p.name}</span>
                {p.is_default ? <Pill tone="info">default</Pill> : null}
              </div>
              <div className="brief-item-sub">{p.key}</div>
            </button>
          ))
        )}
      </div>

      <div className="brief-editor">
        {!editing ? (
          <div className="empty pad">Select a profile, or create one.</div>
        ) : (
          <form
            onSubmit={(e) => {
              e.preventDefault();
              save.mutate();
            }}
          >
            <div className="editor-head">
              <h2>{creating ? "New ICP profile" : `Edit: ${name}`}</h2>
              <div className="editor-actions">
                {!creating && selected !== "global_default" ? (
                  <button type="button" className="btn danger" onClick={() => remove.mutate(selected!)}>
                    Delete
                  </button>
                ) : null}
                <button type="submit" className="btn primary" disabled={save.isPending}>
                  {save.isPending ? "Saving…" : "Save"}
                </button>
              </div>
            </div>

            {error ? <div className="banner bad">{error}</div> : null}

            <div className="field-row">
              {creating ? (
                <div className="field">
                  <label>Key (stable id)</label>
                  <input value={newKey} onChange={(e) => setNewKey(e.target.value)} required />
                </div>
              ) : null}
              <div className="field">
                <label>Name</label>
                <input value={name} onChange={(e) => setName(e.target.value)} required />
              </div>
            </div>

            <div className="field">
              <label>Allowed countries (comma, blank = any)</label>
              <input
                value={asList(def.allowed_countries)}
                onChange={(e) => set("allowed_countries", splitList(e.target.value.toUpperCase()))}
              />
            </div>

            <div className="field">
              <label>Target functions (comma)</label>
              <input
                value={asList(def.target_functions)}
                onChange={(e) => set("target_functions", splitList(e.target.value))}
              />
            </div>

            <fieldset className="field-group">
              <legend>Scoring weights (sum ≈ 100)</legend>
              <div className="field-row">
                {weight("weight_country", "Country")}
                {weight("weight_size", "Size")}
                {weight("weight_hiring_signal", "Hiring signal")}
                {weight("weight_function_fit", "Function fit")}
                {weight("weight_completeness", "Completeness")}
              </div>
            </fieldset>

            <fieldset className="field-group">
              <legend>Size handling</legend>
              <div className="field-row">
                <div className="field check-field">
                  <label className="check">
                    <input
                      type="checkbox"
                      checked={Boolean(def.require_domain ?? true)}
                      onChange={(e) => set("require_domain", e.target.checked)}
                    />
                    Require a resolvable domain
                  </label>
                </div>
                <div className="field">
                  <label>Max employees (blank = no ceiling)</label>
                  <input
                    type="number"
                    min={0}
                    value={def.max_employee_count == null ? "" : asNum(def.max_employee_count)}
                    onChange={(e) =>
                      set("max_employee_count", e.target.value === "" ? null : Number(e.target.value))
                    }
                  />
                </div>
              </div>
              <p className="hint">
                Leave the ceiling blank to rank by size rather than reject (the default; D-019).
              </p>
            </fieldset>
          </form>
        )}
      </div>
    </div>
  );
}
