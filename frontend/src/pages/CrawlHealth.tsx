/**
 * Crawl health.
 *
 * The operator's single residential IP is the only egress this system has, so
 * this page exists to answer "are we about to get blocked?" before the answer
 * becomes yes.
 */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, type HostHealthOut } from "../lib/api";
import { ago, absolute, num } from "../lib/format";
import { Empty, ErrorBox, Loading, Pill } from "../components/primitives";

export default function CrawlHealth() {
  const queryClient = useQueryClient();

  const { data, isPending, isError, error } = useQuery({
    queryKey: ["hosts"],
    queryFn: () => api.get<HostHealthOut[]>("/api/hosts?limit=200"),
    refetchInterval: 20_000,
  });

  const unban = useMutation({
    mutationFn: (hostname: string) =>
      api.post(`/api/hosts/${encodeURIComponent(hostname)}/unban`),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["hosts"] }),
  });

  if (isPending) return <Loading what="crawl health" />;
  if (isError)
    return (
      <div className="pad">
        <ErrorBox error={error} />
      </div>
    );
  if (data.length === 0)
    return <Empty>No hosts contacted yet.</Empty>;

  const now = Date.now();
  const banned = data.filter((h) => h.is_banned).length;
  const cooling = data.filter(
    (h) => h.cooldown_until && new Date(h.cooldown_until).getTime() > now,
  ).length;

  return (
    <>
      {banned > 0 ? (
        <div className="pad" style={{ paddingBottom: 0 }}>
          <div className="banner bad">
            <strong>{banned} host(s) banned.</strong> The crawler stopped
            contacting them after repeated refusals. Unban only once the cause
            is understood — resuming into a block is how an IP earns a permanent
            one.
          </div>
        </div>
      ) : null}

      <div className="stats">
        <div className="stat">
          <div className="k">Hosts contacted</div>
          <div className="v">{num(data.length)}</div>
        </div>
        <div className="stat">
          <div className="k">Cooling down</div>
          <div className={`v${cooling ? " alert" : ""}`}>{num(cooling)}</div>
        </div>
        <div className="stat">
          <div className="k">Banned</div>
          <div className={`v${banned ? " alert" : ""}`}>{num(banned)}</div>
        </div>
        <div className="stat">
          <div className="k">Total requests</div>
          <div className="v">
            {num(data.reduce((sum, h) => sum + h.total_requests, 0))}
          </div>
        </div>
      </div>

      <div className="table-wrap">
        <table className="data">
          <thead>
            <tr>
              <th>Host</th>
              <th className="num" style={{ width: 90 }}>Requests</th>
              <th className="num" style={{ width: 80 }}>Failures</th>
              <th className="num" style={{ width: 70 }}>Blocks</th>
              <th className="num" style={{ width: 100 }}>Interval</th>
              <th className="num" style={{ width: 90 }}>Latency</th>
              <th style={{ width: 110 }}>Last request</th>
              <th style={{ width: 200 }}>State</th>
            </tr>
          </thead>
          <tbody>
            {data.map((h) => {
              const coolingUntil =
                h.cooldown_until && new Date(h.cooldown_until).getTime() > now
                  ? h.cooldown_until
                  : null;
              return (
                <tr key={h.hostname}>
                  <td className="mono" title={h.hostname}>{h.hostname}</td>
                  <td className="num">{num(h.total_requests)}</td>
                  <td
                    className="num"
                    style={{ color: h.total_failures ? "var(--warn)" : undefined }}
                  >
                    {h.total_failures || "—"}
                  </td>
                  <td
                    className="num"
                    style={{ color: h.total_blocks ? "var(--bad)" : undefined }}
                  >
                    {h.total_blocks || "—"}
                  </td>
                  <td
                    className="num"
                    title="Minimum gap between requests to this host. Doubles after each refusal."
                  >
                    {(h.min_interval_ms / 1000).toFixed(1)}s
                  </td>
                  <td className="num">
                    {h.avg_latency_ms ? `${Math.round(h.avg_latency_ms)}ms` : "—"}
                  </td>
                  <td title={absolute(h.last_request_at)}>{ago(h.last_request_at)}</td>
                  <td>
                    <div style={{ display: "flex", gap: 6, alignItems: "center" }}>
                      {h.is_banned ? (
                        <>
                          <Pill tone="bad" title={h.ban_reason ?? undefined}>
                            banned
                          </Pill>
                          <button
                            onClick={() => unban.mutate(h.hostname)}
                            disabled={unban.isPending}
                          >
                            Unban
                          </button>
                        </>
                      ) : coolingUntil ? (
                        <Pill tone="warn">cooling · {ago(coolingUntil)}</Pill>
                      ) : h.consecutive_failures > 0 ? (
                        <Pill tone="warn">
                          {h.consecutive_failures} consecutive failures
                        </Pill>
                      ) : (
                        <Pill tone="ok">healthy</Pill>
                      )}
                    </div>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </>
  );
}
