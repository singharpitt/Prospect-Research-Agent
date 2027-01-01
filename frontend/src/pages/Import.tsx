/** Import: check a list of companies before any of it is saved. */

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";

import { Field, Tabs, errorText } from "../components/ui";
import { api, type ImportPreview } from "../lib/api";
import { COUNTRIES, plural } from "../lib/words";

type Result = ImportPreview["rows"][number]["result"];
const WORDS: Record<Result, string> = {
  new: "New", matched: "Already here", repeat: "Same company twice", problem: "Cannot import",
};

export default function Import() {
  const qc = useQueryClient();
  const [country, setCountry] = useState("IN");
  const [file, setFile] = useState<{ filename: string; text: string } | null>(null);
  const [show, setShow] = useState<Result>("new");
  const check = useMutation({
    mutationFn: (body: { filename: string; text: string; country: string }) =>
      api.post<ImportPreview>("/api/import/preview", body),
    onSuccess: (p) => setShow((Object.keys(WORDS) as Result[]).find((k) => p.counts[k]) ?? "new"),
  });
  const save = useMutation({
    mutationFn: () => api.post<ImportPreview["counts"]>("/api/import/confirm", { ...file, country }),
    onSuccess: () => qc.invalidateQueries(),
  });

  const read = async (picked: File | undefined, where = country) => {
    save.reset();
    check.reset();
    if (!picked) return setFile(null);
    const next = { filename: picked.name, text: await picked.text() };
    setFile(next);
    check.mutate({ ...next, country: where });
  };
  const preview = check.data;
  const rows = preview?.rows.filter((r) => r.result === show) ?? [];
  const usable = preview ? preview.counts.new + preview.counts.matched + preview.counts.repeat : 0;

  return (
    <>
      <Link to="/companies" style={{ display: "inline-block", padding: "8px 0" }}>Back to companies</Link>
      <h1 style={{ marginBottom: 20 }}>Import a list</h1>
      <div className="panel stack">
        <p>Choose a CSV file with a column named Company. Phone, email, website, person, role, city and product columns are read too.</p>
        <div className="row">
          <Field id="i-country" label="Country of these companies" w="240px">
            <select id="i-country" value={country} onChange={(e) => {
              setCountry(e.target.value);
              save.reset();
              if (file) check.mutate({ ...file, country: e.target.value });
            }}>
              {COUNTRIES.map((c) => <option key={c.code} value={c.code}>{c.name}</option>)}
            </select>
          </Field>
          <Field id="i-file" label="CSV file" w="320px">
            <input id="i-file" type="file" accept=".csv,text/csv" onChange={(e) => void read(e.target.files?.[0])} />
          </Field>
        </div>
        {check.isPending ? <p className="state" role="status">Checking the file…</p> : null}
        {check.error ? <div className="alert" role="alert">{errorText(check.error)}</div> : null}
        {save.error ? <div className="alert" role="alert">Nothing was imported. {errorText(save.error)}</div> : null}
        {save.data ? (
          <div className="tell" role="status">
            Imported. {plural(save.data.new, "new company", "new companies")}, {save.data.matched} already here.{" "}
            <Link to="/outreach/calls?list=imported">Start calling</Link>
          </div>
        ) : null}
        {preview && !save.data ? (
          <>
            <p className="big">
              {plural(preview.names, "name")}, {plural(preview.phones, "phone number")} and {plural(preview.emails, "email")} can
              be imported. Nothing is saved yet. Details you already have are never replaced.
            </p>
            <div className="acts">
              <button className="btn" disabled={save.isPending || !usable} onClick={() => save.mutate()}>
                {save.isPending ? "Importing…" : `Import ${plural(usable, "row")}`}
              </button>
            </div>
          </>
        ) : null}
      </div>
      {preview && !save.data ? (
        <div style={{ marginTop: 20 }}>
          <Tabs<Result> label="Rows" value={show} onPick={setShow}
            items={(Object.keys(WORDS) as Result[]).map((id) => ({ id, label: WORDS[id], count: preview.counts[id] }))} />
          <div className="panel">
            {rows.length === 0 ? <p>No row is here.</p> : (
              <div className="scroll">
                <table className="mid-table cards">
                  <thead><tr>{["Company", "People", "What will happen"].map((t) => <th key={t} scope="col">{t}</th>)}</tr></thead>
                  <tbody>
                    {rows.slice(0, 200).map((r) => (
                      <tr key={r.line}>
                        <th scope="row"><strong>{r.company || "No name"}</strong><div className="small muted">Line {r.line}</div></th>
                        <td data-l="People">{r.people.join(", ") || "None"}</td>
                        <td>
                          {r.result === "new" ? "Added" : r.why}
                          {r.match_id ? <>: <Link to={`/companies/${r.match_id}`}>{r.match_name}</Link></> : null}
                          {r.notes.map((n) => <div className="small" key={n}>{n}</div>)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            {rows.length > 200 ? <p className="note">The first 200 of {rows.length} are shown.</p> : null}
          </div>
        </div>
      ) : null}
    </>
  );
}
