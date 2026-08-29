/**
 * Shared display primitives.
 *
 * Each one encodes a rule about how this product shows uncertainty, so the
 * rule is applied consistently rather than re-decided per page.
 */

import type { ReactNode } from "react";

export function Pill({
  tone = "neutral",
  children,
  title,
}: {
  tone?: "ok" | "warn" | "bad" | "info" | "neutral";
  children: ReactNode;
  title?: string;
}) {
  return (
    <span className={`pill ${tone}`} title={title}>
      {children}
    </span>
  );
}

const STATUS_TONE: Record<string, "ok" | "warn" | "bad" | "info" | "neutral"> = {
  active: "ok",
  qualified: "ok",
  enriching: "info",
  discovered: "info",
  dormant: "warn",
  archived: "neutral",
  rejected: "bad",
  merged: "neutral",
};

export function StatusPill({ status }: { status: string }) {
  return <Pill tone={STATUS_TONE[status] ?? "neutral"}>{status}</Pill>;
}

const VERIFICATION_TONE: Record<string, "ok" | "warn" | "bad" | "info" | "neutral"> = {
  verified: "ok",
  corroborated: "ok",
  unverified: "neutral",
  // A conflict is a real data problem, not a soft state, so it reads as one.
  conflicted: "warn",
  refuted: "bad",
};

export function VerificationPill({ state }: { state: string }) {
  const help: Record<string, string> = {
    corroborated: "Two or more independent sources agree",
    conflicted: "Sources disagree — the winning value is not settled",
    unverified: "Only one source has asserted this",
    verified: "Confirmed by direct observation",
    refuted: "Contradicted by stronger evidence",
  };
  return (
    <Pill tone={VERIFICATION_TONE[state] ?? "neutral"} title={help[state]}>
      {state}
    </Pill>
  );
}

/**
 * Score as a number plus a bar. The number gives precision; the bar makes the
 * column scannable without reading any of the numbers.
 */
export function Score({
  value,
  tier,
}: {
  value: number | null;
  tier: string | null;
}) {
  if (value === null) return <span className="text-faint">—</span>;
  return (
    <span className={`score tier-${tier ?? "d"}`}>
      <span className="val">{value.toFixed(0)}</span>
      <span className="bar">
        <i style={{ width: `${Math.max(2, Math.min(100, value))}%` }} />
      </span>
    </span>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="empty">{children}</div>;
}

export function Loading({ what = "data" }: { what?: string }) {
  return <div className="loading">Loading {what}…</div>;
}

export function ErrorBox({ error }: { error: unknown }) {
  const message = error instanceof Error ? error.message : String(error);
  const requestId =
    error && typeof error === "object" && "requestId" in error
      ? (error as { requestId?: string }).requestId
      : undefined;
  return (
    <div className="banner bad">
      <strong>Request failed.</strong> {message}
      {requestId ? <> · request <code className="mono">{requestId}</code></> : null}
    </div>
  );
}

export function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="section">
      <h2>{title}</h2>
      {children}
    </section>
  );
}

export function Stat({
  label,
  value,
  sub,
  alert = false,
}: {
  label: string;
  value: ReactNode;
  sub?: ReactNode;
  alert?: boolean;
}) {
  return (
    <div className="stat">
      <div className="k">{label}</div>
      <div className={`v${alert ? " alert" : ""}`}>{value}</div>
      {sub ? <div className="sub">{sub}</div> : null}
    </div>
  );
}
