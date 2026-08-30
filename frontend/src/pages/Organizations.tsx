/**
 * The organization table.
 *
 * Organizations are *context*, not the product — the prospect table is the
 * principal view. This page exists for the operator questions that are
 * genuinely company-shaped: which companies were discovered, which qualified,
 * and which are still waiting for buyer discovery to reach them.
 */

import { useMemo } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { keepPreviousData, useQuery } from "@tanstack/react-query";

import { api, type OrganizationSummary, type Paginated } from "../lib/api";
import { absolute, ago, flag, num, safeMailto, safeTel } from "../lib/format";
import { Empty, ErrorBox, Loading, Score, StatusPill } from "../components/primitives";

const PAGE_SIZE = 100;

const COLUMNS: {
  key: string;
  label: string;
  sortable?: boolean;
  numeric?: boolean;
  width?: number;
}[] = [
  { key: "name", label: "Company", sortable: true },
  { key: "domain", label: "Domain" },
  { key: "country", label: "Country", width: 90 },
  { key: "icp_score", label: "ICP", sortable: true, numeric: true, width: 100 },
  { key: "status", label: "Status", width: 100 },
  { key: "buyers", label: "Buyers", numeric: true, width: 72 },
  { key: "phone", label: "Phone", width: 150 },
  { key: "contact", label: "Company email", width: 190 },
  { key: "signal", label: "Signal" },
  { key: "evidence", label: "Evidence", numeric: true, width: 84 },
  { key: "last_seen_at", label: "Seen", sortable: true, width: 84 },
  { key: "refresh_due_at", label: "Refresh", sortable: true, width: 92 },
];

export default function Organizations() {
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();

  const q = params.get("q") ?? "";
  const status = params.get("status") ?? "qualified,active";
  const sort = params.get("sort") ?? "icp_score";
  const order = (params.get("order") ?? "desc") as "asc" | "desc";
  const page = Number(params.get("page") ?? "0");

  function update(next: Record<string, string | null>) {
    const merged = new URLSearchParams(params);
    for (const [key, value] of Object.entries(next)) {
      if (value === null || value === "") merged.delete(key);
      else merged.set(key, value);
    }
    // Any filter change invalidates the current page offset.
    if (!("page" in next)) merged.delete("page");
    setParams(merged, { replace: true });
  }

  const query = useMemo(() => {
    const search = new URLSearchParams();
    if (q) search.set("q", q);
    for (const s of status.split(",").filter(Boolean)) search.append("status", s);
    search.set("sort", sort);
    search.set("order", order);
    search.set("limit", String(PAGE_SIZE));
    search.set("offset", String(page * PAGE_SIZE));
    return search.toString();
  }, [q, status, sort, order, page]);

  const { data, isPending, isError, error, isFetching } = useQuery({
    queryKey: ["organizations", query],
    queryFn: () =>
      api.get<Paginated<OrganizationSummary>>(`/api/organizations?${query}`),
    // Keep the previous page visible while the next loads, so paging does not
    // blank the table under the reader.
    placeholderData: keepPreviousData,
  });

  function toggleSort(key: string) {
    if (sort === key) update({ order: order === "desc" ? "asc" : "desc" });
    else update({ sort: key, order: "desc" });
  }

  const total = data?.total ?? 0;
  const lastPage = Math.max(0, Math.ceil(total / PAGE_SIZE) - 1);

  return (
    <>
      <div className="toolbar">
        <input
          type="search"
          placeholder="Search company or domain…"
          defaultValue={q}
          onChange={(e) => {
            const value = e.target.value;
            // Debounce so typing does not fire a query per keystroke.
            window.clearTimeout((window as any).__searchTimer);
            (window as any).__searchTimer = window.setTimeout(
              () => update({ q: value }),
              250,
            );
          }}
        />

        <div className="seg" role="group" aria-label="Status filter">
          {[
            { value: "qualified,active", label: "Qualified" },
            { value: "discovered,enriching", label: "In progress" },
            { value: "rejected", label: "Rejected" },
            { value: "", label: "All" },
          ].map((option) => (
            <button
              key={option.label}
              aria-pressed={status === option.value}
              onClick={() => update({ status: option.value || null })}
            >
              {option.label}
            </button>
          ))}
        </div>

        <a
          href={`/api/export/prospects.csv?status=${encodeURIComponent(status || "qualified,active")}`}
          download
        >
          <button>Export CSV</button>
        </a>

        <div style={{ flex: 1 }} />
        <span className="meta" style={{ color: "var(--text-faint)", fontSize: 'var(--fs-small)' }}>
          {isFetching ? "updating… · " : ""}
          {num(total)} {total === 1 ? "record" : "records"}
        </span>
      </div>

      {isError ? (
        <div className="pad">
          <ErrorBox error={error} />
        </div>
      ) : isPending ? (
        <Loading what="prospects" />
      ) : total === 0 ? (
        <Empty>
          No prospects match this view. Run a source from the Sources page to
          start discovery.
        </Empty>
      ) : (
        <>
          <div className="table-wrap">
            <table className="data">
              <thead>
                <tr>
                  {COLUMNS.map((column) => (
                    <th
                      key={column.key}
                      className={[
                        column.sortable ? "sortable" : "",
                        column.numeric ? "num" : "",
                      ].join(" ")}
                      style={column.width ? { width: column.width } : undefined}
                      onClick={
                        column.sortable ? () => toggleSort(column.key) : undefined
                      }
                      aria-sort={
                        sort === column.key
                          ? order === "asc"
                            ? "ascending"
                            : "descending"
                          : undefined
                      }
                    >
                      {column.label}
                      {sort === column.key ? (
                        <span className="arrow">{order === "desc" ? "↓" : "↑"}</span>
                      ) : null}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {data.items.map((org) => (
                  <tr
                    key={org.id}
                    className="clickable"
                    onClick={() => navigate(`/organizations/${org.id}`)}
                  >
                    <td title={org.canonical_name}>
                      <strong>{org.canonical_name}</strong>
                    </td>
                    <td className="mono" title={org.primary_domain ?? ""}>
                      {org.primary_domain ?? (
                        <span style={{ color: "var(--text-faint)" }}>unresolved</span>
                      )}
                    </td>
                    <td>
                      {org.country_code ? (
                        <>
                          {flag(org.country_code)} {org.country_code}
                        </>
                      ) : (
                        <span style={{ color: "var(--text-faint)" }}>—</span>
                      )}
                    </td>
                    <td className="num">
                      <Score value={org.icp_score} tier={org.icp_tier} />
                    </td>
                    <td>
                      <StatusPill status={org.status} />
                    </td>
                    <td className="num">{org.buyer_count || "—"}</td>
                    <td className="mono">
                      {org.phone ? (
                        <a href={safeTel(org.phone)} onClick={(e) => e.stopPropagation()}>
                          {org.phone}
                        </a>
                      ) : (
                        <span style={{ color: "var(--text-faint)" }}>—</span>
                      )}
                    </td>
                    <td className="mono" title={org.contact_email ?? ""}>
                      {org.contact_email ? (
                        <a
                          href={safeMailto(org.contact_email)}
                          onClick={(e) => e.stopPropagation()}
                        >
                          {org.contact_email}
                        </a>
                      ) : (
                        <span style={{ color: "var(--text-faint)" }}>—</span>
                      )}
                    </td>
                    <td title={org.top_signal ?? ""} style={{ color: "var(--text-muted)" }}>
                      {org.top_signal ?? "—"}
                    </td>
                    <td className="num">{num(org.evidence_count)}</td>
                    <td title={absolute(org.last_seen_at)}>{ago(org.last_seen_at)}</td>
                    <td title={absolute(org.refresh_due_at)}>{ago(org.refresh_due_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          {lastPage > 0 ? (
            <div className="toolbar" style={{ borderTop: "1px solid var(--border)" }}>
              <button disabled={page <= 0} onClick={() => update({ page: String(page - 1) })}>
                ← Previous
              </button>
              <span style={{ fontSize: 'var(--fs-small)', color: "var(--text-muted)" }}>
                Page {page + 1} of {lastPage + 1}
              </span>
              <button
                disabled={page >= lastPage}
                onClick={() => update({ page: String(page + 1) })}
              >
                Next →
              </button>
            </div>
          ) : null}
        </>
      )}
    </>
  );
}
