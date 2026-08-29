/**
 * Data quality.
 *
 * Entity resolution refuses to decide borderline pairs on its own, because a
 * false merge silently fuses two companies and is far harder to detect than a
 * duplicate. This page is where those deferred decisions surface, along with
 * the exact rules and vetoes that produced them.
 */

import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";

import { api, type MergeReviewOut } from "../lib/api";
import { ago, absolute } from "../lib/format";
import { Empty, ErrorBox, Loading, Section } from "../components/primitives";

export default function DataQuality() {
  const { data, isPending, isError, error } = useQuery({
    queryKey: ["merge-reviews"],
    queryFn: () => api.get<MergeReviewOut[]>("/api/merge-reviews"),
    refetchInterval: 30_000,
  });

  if (isPending) return <Loading what="review queue" />;
  if (isError)
    return (
      <div className="pad">
        <ErrorBox error={error} />
      </div>
    );

  return (
    <div className="pad">
      <Section title={`Merge review queue (${data.length})`}>
        <p style={{ fontSize: 'var(--fs-small)', color: "var(--text-muted)", marginTop: 0 }}>
          Pairs that scored too high to ignore and too low to merge
          automatically. Nothing here has been merged — each pair exists as two
          separate organizations until someone decides otherwise.
        </p>

        {data.length === 0 ? (
          <Empty>Nothing awaiting review. Every pair so far was decisive.</Empty>
        ) : (
          data.map((review) => {
            const rules = review.rules_matched?.rules ?? {};
            const vetoes = review.rules_matched?.vetoes ?? [];
            return (
              <div key={review.id} className="evidence">
                <div className="head">
                  <span className="attr">
                    <Link to={`/organizations/${review.survivor_id}`}>
                      {review.survivor_name ?? review.survivor_id.slice(0, 8)}
                    </Link>
                    {" ↔ "}
                    <Link to={`/organizations/${review.candidate_id}`}>
                      {review.candidate_name ?? review.candidate_id.slice(0, 8)}
                    </Link>
                  </span>
                  <span
                    style={{
                      fontVariantNumeric: "tabular-nums",
                      color: "var(--text-muted)",
                      fontSize: 'var(--fs-small)',
                    }}
                  >
                    score {review.score.toFixed(3)}
                  </span>
                </div>

                {Object.keys(rules).length > 0 ? (
                  <div className="reason-tree" style={{ marginBottom: 6 }}>
                    {Object.entries(rules).map(([rule, contribution]) => (
                      <div className="row" key={rule}>
                        <span className="k">{rule.replace(/_/g, " ")}</span>
                        <span className="v">+{Number(contribution).toFixed(3)}</span>
                      </div>
                    ))}
                  </div>
                ) : null}

                {vetoes.length > 0 ? (
                  <div style={{ fontSize: 'var(--fs-small)', color: "var(--bad)", marginBottom: 4 }}>
                    {vetoes.map((veto) => (
                      <div key={veto}>veto · {veto}</div>
                    ))}
                  </div>
                ) : null}

                <div className="prov">
                  {review.notes ? <span>{review.notes}</span> : null}
                  <span title={absolute(review.decided_at)}>{ago(review.decided_at)}</span>
                </div>
              </div>
            );
          })
        )}
      </Section>
    </div>
  );
}
