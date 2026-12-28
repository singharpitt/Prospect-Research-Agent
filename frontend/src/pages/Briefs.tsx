/**
 * Briefs — the operator defines a search, the pipeline runs it.
 *
 * List on the left, an editor on the right. Creating or editing goes through
 * the same validated API the CLI uses, so the UI cannot store a Brief the
 * pipeline would reject. The Run button is wired but the backend returns 501
 * until Phase 2, so it reports that honestly rather than pretending.
 */

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  api,
  ApiError,
  WANTED_FIELDS,
  type Brief,
  type IcpProfile,
  type WantedField,
} from "../lib/api";
import { ErrorBox, Loading, Pill } from "../components/primitives";

interface FormState {
  name: string;
  country: string;
  regions: string;
  cities: string;
  roles: string;
  keywords: string;
  wanted_fields: WantedField[];
  company_limit: number;
  budget_cap: number;
  icp_profile_key: string;
  size_band: string;
  size_is_hard_gate: boolean;
  notes: string;
}

const BLANK: FormState = {
  name: "",
  country: "",
  regions: "",
  cities: "",
  roles: "",
  keywords: "",
  wanted_fields: ["company_email", "phone", "linkedin_url"],
  company_limit: 50,
  budget_cap: 0,
  icp_profile_key: "",
  size_band: "",
  size_is_hard_gate: false,
  notes: "",
};

function toForm(b: Brief): FormState {
  return {
    name: b.name,
    country: b.geography.country,
    regions: b.geography.regions.filter((r) => r !== "all").join(", "),
    cities: b.geography.cities.filter((c) => c !== "all").join(", "),
    roles: b.target_roles.join(", "),
    keywords: b.company_filters.keywords.join(", "),
    wanted_fields: b.wanted_fields,
    company_limit: b.company_limit,
    budget_cap: b.budget_cap,
    icp_profile_key: b.icp_profile_key ?? "",
    size_band: b.company_filters.size_band ?? "",
    size_is_hard_gate: b.size_is_hard_gate,
    notes: b.notes ?? "",
  };
}

function splitList(text: string): string[] {
  return text.split(",").map((s) => s.trim()).filter(Boolean);
}

function toPayload(f: FormState) {
  return {
    name: f.name,
    geography: {
      country: f.country,
      regions: splitList(f.regions),
      cities: splitList(f.cities),
    },
    target_roles: splitList(f.roles),
    wanted_fields: f.wanted_fields,
    company_filters: {
      keywords: splitList(f.keywords),
      name_excludes: [],
      size_band: f.size_band || null,
    },
    company_limit: Number(f.company_limit),
    budget_cap: Number(f.budget_cap),
    icp_profile_key: f.icp_profile_key || null,
    size_is_hard_gate: f.size_is_hard_gate,
    notes: f.notes || null,
  };
}

export default function Briefs() {
  const qc = useQueryClient();
  const [selected, setSelected] = useState<string | "new" | null>(null);
  const [form, setForm] = useState<FormState>(BLANK);
  const [error, setError] = useState<string | null>(null);
  const [runNote, setRunNote] = useState<string | null>(null);

  const briefs = useQuery({ queryKey: ["briefs"], queryFn: () => api.get<Brief[]>("/api/briefs") });
  const profiles = useQuery({
    queryKey: ["icp-profiles"],
    queryFn: () => api.get<IcpProfile[]>("/api/icp/profiles"),
  });

  const invalidate = () => qc.invalidateQueries({ queryKey: ["briefs"] });

  const save = useMutation({
    mutationFn: async () => {
      const payload = toPayload(form);
      if (selected === "new") return api.post<Brief>("/api/briefs", payload);
      return api.patch<Brief>(`/api/briefs/${selected}`, payload);
    },
    onSuccess: (b) => {
      setError(null);
      invalidate();
      setSelected(b.id);
    },
    onError: (e) =>
      setError(e instanceof ApiError ? e.message : "Could not save the brief."),
  });

  const remove = useMutation({
    mutationFn: (id: string) => api.del(`/api/briefs/${id}`),
    onSuccess: () => {
      invalidate();
      setSelected(null);
    },
  });

  const run = useMutation({
    mutationFn: (id: string) => api.post(`/api/briefs/${id}/run`),
    onError: (e) =>
      setRunNote(
        e instanceof ApiError && e.status === 501
          ? "Running briefs is not wired yet — that lands in Phase 2."
          : "Could not start the run.",
      ),
    onSuccess: () => setRunNote("Run queued."),
  });

  function openNew() {
    setSelected("new");
    setForm(BLANK);
    setError(null);
    setRunNote(null);
  }

  function openEdit(b: Brief) {
    setSelected(b.id);
    setForm(toForm(b));
    setError(null);
    setRunNote(null);
  }

  function toggleField(field: WantedField) {
    setForm((f) => ({
      ...f,
      wanted_fields: f.wanted_fields.includes(field)
        ? f.wanted_fields.filter((x) => x !== field)
        : [...f.wanted_fields, field],
    }));
  }

  return (
    <div className="page briefs-page">
      <div className="briefs-list">
        <div className="list-head">
          <span>Briefs</span>
          <button className="btn primary" onClick={openNew}>+ New</button>
        </div>
        {briefs.isLoading ? (
          <Loading what="briefs" />
        ) : briefs.isError ? (
          <ErrorBox error={briefs.error} />
        ) : briefs.data!.length === 0 ? (
          <div className="empty">No briefs yet. Create one to define a search.</div>
        ) : (
          briefs.data!.map((b) => (
            <button
              key={b.id}
              className={`brief-item${selected === b.id ? " active" : ""}`}
              onClick={() => openEdit(b)}
            >
              <div className="brief-item-top">
                <span className="brief-item-name">{b.name}</span>
                <Pill tone={b.status === "active" ? "ok" : "neutral"}>{b.status}</Pill>
              </div>
              <div className="brief-item-sub">
                {b.geography.country} · {b.wanted_fields.length} fields · limit {b.company_limit}
              </div>
            </button>
          ))
        )}
      </div>

      <div className="brief-editor">
        {selected === null ? (
          <div className="empty pad">Select a brief, or create a new one.</div>
        ) : (
          <form
            onSubmit={(e) => {
              e.preventDefault();
              save.mutate();
            }}
          >
            <div className="editor-head">
              <h2>{selected === "new" ? "New brief" : "Edit brief"}</h2>
              <div className="editor-actions">
                {selected !== "new" ? (
                  <>
                    <button type="button" className="btn" onClick={() => run.mutate(selected)}>
                      Run
                    </button>
                    <a className="btn" href={`/api/briefs/${selected}/export.csv`}>
                      Export CSV
                    </a>
                    <button
                      type="button"
                      className="btn danger"
                      onClick={() => remove.mutate(selected)}
                    >
                      Delete
                    </button>
                  </>
                ) : null}
                <button type="submit" className="btn primary" disabled={save.isPending}>
                  {save.isPending ? "Saving…" : "Save"}
                </button>
              </div>
            </div>

            {error ? <div className="banner bad">{error}</div> : null}
            {runNote ? <div className="banner info">{runNote}</div> : null}

            <div className="field">
              <label>Name</label>
              <input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} required />
            </div>

            <fieldset className="field-group">
              <legend>Geography</legend>
              <div className="field-row">
                <div className="field">
                  <label>Country (ISO code, e.g. IN)</label>
                  <input
                    value={form.country}
                    onChange={(e) => setForm({ ...form, country: e.target.value })}
                    required
                  />
                </div>
                <div className="field">
                  <label>Regions / states (comma, blank = all)</label>
                  <input value={form.regions} onChange={(e) => setForm({ ...form, regions: e.target.value })} />
                </div>
                <div className="field">
                  <label>Cities (comma, blank = all)</label>
                  <input value={form.cities} onChange={(e) => setForm({ ...form, cities: e.target.value })} />
                </div>
              </div>
            </fieldset>

            <div className="field">
              <label>Target roles (comma separated)</label>
              <input
                value={form.roles}
                placeholder="founder, head of marketing"
                onChange={(e) => setForm({ ...form, roles: e.target.value })}
              />
            </div>

            <fieldset className="field-group">
              <legend>Fields to collect</legend>
              <div className="checks">
                {WANTED_FIELDS.map((field) => (
                  <label key={field} className="check">
                    <input
                      type="checkbox"
                      checked={form.wanted_fields.includes(field)}
                      onChange={() => toggleField(field)}
                    />
                    {field.replace(/_/g, " ")}
                  </label>
                ))}
              </div>
            </fieldset>

            <div className="field-row">
              <div className="field">
                <label>Company limit</label>
                <input
                  type="number"
                  min={1}
                  value={form.company_limit}
                  onChange={(e) => setForm({ ...form, company_limit: Number(e.target.value) })}
                />
              </div>
              <div className="field">
                <label>Budget cap (0 = free only)</label>
                <input
                  type="number"
                  min={0}
                  step="0.01"
                  value={form.budget_cap}
                  onChange={(e) => setForm({ ...form, budget_cap: Number(e.target.value) })}
                />
              </div>
              <div className="field">
                <label>ICP profile</label>
                <select
                  value={form.icp_profile_key}
                  onChange={(e) => setForm({ ...form, icp_profile_key: e.target.value })}
                >
                  <option value="">Default</option>
                  {(profiles.data ?? []).map((p) => (
                    <option key={p.key} value={p.key}>{p.name}</option>
                  ))}
                </select>
              </div>
            </div>

            <div className="field-row">
              <div className="field">
                <label>Company keywords (comma)</label>
                <input value={form.keywords} onChange={(e) => setForm({ ...form, keywords: e.target.value })} />
              </div>
              <div className="field">
                <label>Size band (optional, e.g. 11-50)</label>
                <input value={form.size_band} onChange={(e) => setForm({ ...form, size_band: e.target.value })} />
              </div>
              <div className="field check-field">
                <label className="check">
                  <input
                    type="checkbox"
                    checked={form.size_is_hard_gate}
                    onChange={(e) => setForm({ ...form, size_is_hard_gate: e.target.checked })}
                  />
                  Size is a hard gate (reject outside band)
                </label>
              </div>
            </div>

            <div className="field">
              <label>Notes</label>
              <textarea
                rows={2}
                value={form.notes}
                onChange={(e) => setForm({ ...form, notes: e.target.value })}
              />
            </div>
          </form>
        )}
      </div>
    </div>
  );
}
