import { useQuery } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";

import { api, type ContactQueueResponse } from "../lib/api";
import { Empty, ErrorBox, Loading, Section } from "../components/primitives";
import { safeHref } from "../lib/format";

/** Gaps that no further crawling can close, so they read as finished, not pending. */
const TERMINAL = new Set(["no_public_contact", "domain_accepts_no_mail"]);

const TIER_LABEL: Record<string, string> = {
  tier_1: "T1",
  tier_2: "T2",
  tier_3: "T3",
  tier_4: "T4",
};

export default function ContactQueue() {
  const [params, setParams] = useSearchParams();
  const gap = params.get("gap") ?? "";

  const q = useQuery({
    queryKey: ["contact-queue", gap],
    queryFn: () =>
      api.get<ContactQueueResponse>(
        `/api/contact-queue${gap ? `?gap=${encodeURIComponent(gap)}` : ""}`,
      ),
  });

  if (q.isLoading) return <Loading what="the contact queue" />;
  if (q.error) return <ErrorBox error={q.error} />;
  const data = q.data;
  if (!data) return <Empty>No data.</Empty>;

  const actionable = data.gaps
    .filter((g) => !TERMINAL.has(g.gap))
    .reduce((n, g) => n + g.count, 0);

  return (
    <div className="page">
      <header className="page-head">
        <h1>Contact queue</h1>
        <p className="page-sub">
          Every buyer we have identified and cannot yet reach, with the reason and
          what would change it. <strong>{actionable}</strong> of {data.total} are
          still actionable — the rest have exhausted every free strategy.
        </p>
      </header>

      <Section title="Why they are unreachable">
        <div className="gap-strip">
          <button
            className={`gap-chip${gap === "" ? " is-active" : ""}`}
            onClick={() => setParams({})}
          >
            <span className="gap-chip-n">{data.total}</span>
            <span className="gap-chip-label">all</span>
          </button>
          {data.gaps.map((g) => (
            <button
              key={g.gap}
              className={`gap-chip${gap === g.gap ? " is-active" : ""}${
                TERMINAL.has(g.gap) ? " is-terminal" : ""
              }`}
              onClick={() => setParams(gap === g.gap ? {} : { gap: g.gap })}
              title={g.remedy ?? ""}
            >
              <span className="gap-chip-n">{g.count}</span>
              <span className="gap-chip-label">{g.gap.replace(/_/g, " ")}</span>
            </button>
          ))}
        </div>
      </Section>

      <div className="table-wrap">
        <table className="grid">
          <thead>
            <tr>
              <th style={{ width: 180 }}>Person</th>
              <th style={{ width: 170 }}>Role</th>
              <th style={{ width: 150 }}>Organization</th>
              <th style={{ width: 150 }}>Contact state</th>
              <th>Why</th>
              <th style={{ width: 180 }}>Attempted</th>
              <th style={{ width: 190 }}>Next</th>
              <th style={{ width: 74 }}>Evidence</th>
            </tr>
          </thead>
          <tbody>
            {data.items.map((item) => (
              <tr key={item.person_id}>
                <td>
                  <span className="strong">{item.full_name}</span>
                  {item.profile_url ? (
                    <a
                      className="subtle-link"
                      href={safeHref(item.profile_url)}
                      target="_blank"
                      rel="noreferrer noopener"
                    >
                      page
                    </a>
                  ) : null}
                </td>
                <td>
                  <span className={`tier tier-${item.buyer_tier}`}>
                    {TIER_LABEL[item.buyer_tier] ?? item.buyer_tier}
                  </span>{" "}
                  <span className="muted">{item.title ?? "—"}</span>
                </td>
                <td>{item.organization}</td>
                <td>
                  <span
                    className={`contact-state${
                      TERMINAL.has(item.gap) ? " is-terminal" : " is-open"
                    }`}
                  >
                    {item.gap.replace(/_/g, " ")}
                  </span>
                </td>
                <td className="muted small">{item.detail}</td>
                <td className="small">
                  {item.strategies_attempted.length ? (
                    <>
                      {item.strategies_attempted.map((s) => (
                        <span key={s} className="strategy-chip">
                          {s.replace(/_/g, " ")}
                        </span>
                      ))}
                      <span className="muted"> · {item.requests_spent} req</span>
                    </>
                  ) : (
                    <span className="muted">not attempted</span>
                  )}
                </td>
                <td className="small">
                  {TERMINAL.has(item.gap) ? (
                    <span className="muted">{item.next_action}</span>
                  ) : (
                    <span className="next-action">{item.next_action}</span>
                  )}
                </td>
                <td className="num">
                  {item.evidence_count}
                  <span className="muted small"> · {item.pages_stored}p</span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {data.items.length === 0 ? <Empty>Nothing in this gap.</Empty> : null}
      </div>
    </div>
  );
}
