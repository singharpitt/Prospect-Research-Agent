/** Search the web for company websites, and pick which ones a brief reads. */

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { api, type CompanySearch, type SearchStatus } from "../lib/api";
import { country as countryName, plural } from "../lib/words";
import { Field, errorText } from "./ui";

export default function FindWebsites({ status, industry, country, city, chosen, onIndustry, onAdd }: {
  status: SearchStatus; industry: string; country: string; city: string; chosen: string[];
  onIndustry: (text: string) => void; onAdd: (domains: string[]) => void;
}) {
  const qc = useQueryClient();
  const [queries, setQueries] = useState<string | null>(null);
  const [ticked, setTicked] = useState<Set<string>>(new Set());
  const base = { industry: industry.trim(), country, country_name: countryName(country), city };
  const suggest = useMutation({
    mutationFn: () => api.post<CompanySearch>("/api/company-search", base),
    onSuccess: (r) => setQueries(r.queries.join("\n")),
  });
  const lines = (queries ?? "").split("\n").map((q) => q.trim()).filter(Boolean).slice(0, 8);
  const run = useMutation({
    mutationFn: () => api.post<CompanySearch>("/api/company-search", { ...base, queries: lines }),
    onSuccess: (r) => {
      // Only what looks right on both counts is ticked for the operator.
      setTicked(new Set(r.websites.filter((w) => w.place_seen && w.industry_seen && !chosen.includes(w.domain)).map((w) => w.domain)));
      void qc.invalidateQueries({ queryKey: ["search-status"] });
    },
  });
  const flip = (domain: string) => setTicked((old) => {
    const next = new Set(old);
    if (!next.delete(domain)) next.add(domain);
    return next;
  });
  const ready = base.industry.length >= 2 && Boolean(country);
  const failure = suggest.error ?? run.error;

  return (
    <div className="stack">
      <div className="row">
        <Field id="f-industry" label="Industry or product" w="300px">
          <input id="f-industry" value={industry} placeholder="carpets" maxLength={120}
            onChange={(e) => { onIndustry(e.target.value); setQueries(null); }} />
        </Field>
        <button type="button" className="btn line" disabled={!ready || suggest.isPending} onClick={() => suggest.mutate()}>
          Suggest searches
        </button>
      </div>
      <p className="note" style={{ margin: 0 }}>
        {ready ? "" : "Choose a country and type an industry. "}
        {status.used.toLocaleString("en-US")} of {status.limit.toLocaleString("en-US")} free searches used this month.
      </p>
      {queries !== null ? (
        <>
          <Field id="f-queries" label="Searches, one per line. Change them if you like">
            <textarea id="f-queries" rows={5} value={queries} onChange={(e) => setQueries(e.target.value)} />
          </Field>
          <div className="acts">
            <button type="button" className="btn" disabled={!lines.length || run.isPending} onClick={() => run.mutate()}>
              {run.isPending ? "Searching…" : `Search, uses up to ${lines.length}`}
            </button>
          </div>
        </>
      ) : null}
      {failure ? <div className="alert" role="alert">{errorText(failure)}</div> : null}
      {run.data ? (
        <div>
          <h3>{run.data.websites.length ? `${plural(run.data.websites.length, "website")} found. Tick the ones to read.` : "No company website was found."}</h3>
          <p className="note" style={{ margin: "6px 0" }}>
            {plural(run.data.searches_used, "search", "searches")} used
            {run.data.searches_reused ? `, ${run.data.searches_reused} reused from the last 30 days` : ""}. {run.data.stopped ?? ""}
          </p>
          {run.data.websites.map((w) => {
            const here = chosen.includes(w.domain);
            const doubts = [w.place_seen ? "" : "place", w.industry_seen ? "" : "industry"].filter(Boolean);
            return (
              <label className="check fact" key={w.domain} style={{ alignItems: "start" }}>
                <input type="checkbox" checked={here || ticked.has(w.domain)} disabled={here} onChange={() => flip(w.domain)} />
                <span className="any">
                  <strong>{w.domain}</strong> {here ? "(already in this brief)" : ""}
                  <span className="small" style={{ display: "block" }}>{w.title}</span>
                  <span className="small muted" style={{ display: "block" }}>
                    {[doubts.length ? `${doubts.join(" and ")} not confirmed` : "place and industry mentioned", w.known_as ? `you already have ${w.known_as}` : ""].filter(Boolean).join("; ")}
                  </span>
                </span>
              </label>
            );
          })}
          {run.data.websites.length ? (
            <div className="acts" style={{ marginTop: 14 }}>
              <button type="button" className="btn" disabled={!ticked.size}
                onClick={() => { onAdd([...ticked]); setTicked(new Set()); }}>
                Add {plural(ticked.size, "website")} to this brief
              </button>
            </div>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
