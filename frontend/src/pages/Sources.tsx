/**
 * Source performance.
 *
 * Shows *measured* yield rather than configured intent (spec §14): which
 * sources actually produce qualified, domain-resolvable organizations is what
 * decides where crawl budget goes next.
 */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, type SourceOut } from "../lib/api";
import { ago, absolute, num, percent } from "../lib/format";
import { Empty, ErrorBox, Loading, Pill } from "../components/primitives";

export default function Sources() {
  const queryClient = useQueryClient();

  const { data, isPending, isError, error } = useQuery({
    queryKey: ["sources"],
    queryFn: () => api.get<SourceOut[]>("/api/sources"),
    refetchInterval: 15_000,
  });

  const run = useMutation({
    mutationFn: (key: string) => api.post(`/api/sources/${key}/run`),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["sources"] });
      queryClient.invalidateQueries({ queryKey: ["stats"] });
    },
  });

  const toggle = useMutation({
    mutationFn: ({ key, enabled }: { key: string; enabled: boolean }) =>
      api.post(`/api/sources/${key}/enabled?enabled=${enabled}`),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["sources"] }),
  });

  if (isPending) return <Loading what="sources" />;
  if (isError)
    return (
      <div className="pad">
        <ErrorBox error={error} />
      </div>
    );
  if (data.length === 0)
    return <Empty>No sources configured. Run `python -m app.cli seed`.</Empty>;

  return (
    <>
      {run.isError ? (
        <div className="pad" style={{ paddingBottom: 0 }}>
          <ErrorBox error={run.error} />
        </div>
      ) : null}

      <div className="table-wrap">
        <table className="data">
          <thead>
            <tr>
              <th>Source</th>
              <th style={{ width: 90 }}>Kind</th>
              <th className="num" style={{ width: 70 }}>
                Trust
              </th>
              <th className="num" style={{ width: 80 }}>
                Seen
              </th>
              <th className="num" style={{ width: 80 }}>
                Created
              </th>
              <th className="num" style={{ width: 90 }}>
                Qualified
              </th>
              <th className="num" style={{ width: 80 }}>
                Buyers
              </th>
              <th className="num" style={{ width: 90 }}>
                Contacts
              </th>
              <th className="num" style={{ width: 90 }}>
                Accepted
              </th>
              <th className="num" style={{ width: 110 }}>
                Accepted/org
              </th>
              <th className="num" style={{ width: 100 }}>
                Fetch success
              </th>
              <th style={{ width: 100 }}>Last run</th>
              <th style={{ width: 170 }}></th>
            </tr>
          </thead>
          <tbody>
            {data.map((s) => (
              <tr key={s.key}>
                <td>
                  <strong>{s.name}</strong>
                  <div className="mono" style={{ fontSize: 'var(--fs-small)', color: "var(--text-faint)" }}>
                    {s.key}
                  </div>
                </td>
                <td>{s.kind}</td>
                <td className="num" title="How reliable this source is in general">
                  {s.trust_score.toFixed(2)}
                </td>
                <td className="num">{num(s.records_seen)}</td>
                <td className="num">{num(s.organizations_created)}</td>
                <td className="num">{num(s.organizations_qualified)}</td>
                <td className="num">{num(s.buyers_found)}</td>
                <td
                  className="num"
                  style={{ color: s.buyers_found > 0 && s.contacts_found === 0 ? "var(--warn)" : undefined }}
                  title="Buyers with a contact path. Buyers without one cannot become prospects."
                >
                  {num(s.contacts_found)}
                </td>
                <td className="num">
                  <strong>{num(s.prospects_accepted)}</strong>
                </td>
                <td
                  className="num"
                  title="Accepted prospects per organization discovered — the metric that decides where crawl budget goes"
                >
                  {percent(s.accepted_per_organization, 1)}
                </td>
                <td className="num">{percent(s.fetch_success_rate, 1)}</td>
                <td title={absolute(s.last_run_at)}>{ago(s.last_run_at)}</td>
                <td>
                  <div style={{ display: "flex", gap: 6, justifyContent: "flex-end" }}>
                    {s.enabled ? (
                      <Pill tone="ok">enabled</Pill>
                    ) : (
                      <Pill tone="neutral">disabled</Pill>
                    )}
                    <button
                      onClick={() => toggle.mutate({ key: s.key, enabled: !s.enabled })}
                      disabled={toggle.isPending}
                    >
                      {s.enabled ? "Disable" : "Enable"}
                    </button>
                    <button
                      className="primary"
                      onClick={() => run.mutate(s.key)}
                      disabled={!s.enabled || run.isPending}
                    >
                      Run
                    </button>
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}
