/** Shared pieces of the interface. */

import type { ReactNode } from "react";

import { ApiError, type BlockerGroup } from "../lib/api";
import { BLOCKERS } from "../lib/words";

export function Chip({ group }: { group: BlockerGroup | null | undefined }) {
  if (!group) return <span className="muted">Do not contact</span>;
  return <span className={`chip ${BLOCKERS[group].css}`}>{BLOCKERS[group].title}</span>;
}

export function Loading({ what }: { what: string }) {
  return <p className="state" role="status">Loading {what}…</p>;
}

export function Failed({ error, what = "This" }: { error: unknown; what?: string }) {
  const id = error instanceof ApiError ? error.requestId : undefined;
  return (
    <div className="alert" role="alert">
      {what} did not load. {errorText(error)}
      {id ? <div className="small">Request {id}</div> : null}
    </div>
  );
}

export function errorText(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

export interface TabItem<T extends string> {
  id: T;
  label: string;
  count?: number;
  css?: string;
}

export function Tabs<T extends string>({
  items, value, onPick, label,
}: {
  items: TabItem<T>[];
  value: T;
  onPick: (id: T) => void;
  label: string;
}) {
  return (
    <div className="tabs" role="group" aria-label={label}>
      {items.map((t) => (
        <button
          key={t.id} type="button" aria-pressed={t.id === value}
          className={`tab${t.css ? ` g ${t.css}` : ""}`} onClick={() => onPick(t.id)}
        >
          {t.label}{t.count === undefined ? "" : ` ${t.count.toLocaleString("en-US")}`}
        </button>
      ))}
    </div>
  );
}

export function Field({
  label, children, w, id,
}: {
  label: string;
  id: string;
  w?: string;
  children: ReactNode;
}) {
  return (
    <div className="field" style={w ? ({ "--w": w } as React.CSSProperties) : undefined}>
      <label htmlFor={id}>{label}</label>
      {children}
    </div>
  );
}

export function Bar({ value }: { value: number }) {
  return (
    <div className="bar" aria-hidden>
      <i style={{ width: `${Math.max(0, Math.min(100, value))}%` }} />
    </div>
  );
}

export function Pager({
  total, limit, offset, onMove, what,
}: {
  total: number;
  limit: number;
  offset: number;
  what: string;
  onMove: (offset: number) => void;
}) {
  if (total <= limit && offset === 0) return null;
  return (
    <div className="acts" style={{ marginTop: 18 }}>
      <button className="btn line sm" disabled={offset === 0}
        onClick={() => onMove(Math.max(0, offset - limit))}>Previous</button>
      <button className="btn line sm" disabled={offset + limit >= total}
        onClick={() => onMove(offset + limit)}>Next</button>
      <span>
        {Math.min(offset + 1, total)} to {Math.min(offset + limit, total)} of{" "}
        {total.toLocaleString("en-US")} {what}
      </span>
    </div>
  );
}
