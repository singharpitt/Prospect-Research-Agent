/** Display helpers. Kept in one place so formatting is consistent everywhere. */

export function num(value: number | null | undefined): string {
  if (value === null || value === undefined) return "—";
  return value.toLocaleString("en-US");
}

export function bytes(value: number | null | undefined): string {
  if (!value) return "—";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let n = value;
  let i = 0;
  while (n >= 1024 && i < units.length - 1) {
    n /= 1024;
    i += 1;
  }
  return `${n < 10 && i > 0 ? n.toFixed(1) : Math.round(n)} ${units[i]}`;
}

/** Relative time. Ages are what the operator reads; absolute dates go in title. */
export function ago(iso: string | null | undefined): string {
  if (!iso) return "—";
  const then = new Date(iso).getTime();
  if (Number.isNaN(then)) return "—";
  const seconds = Math.round((Date.now() - then) / 1000);
  const future = seconds < 0;
  const s = Math.abs(seconds);

  const pick = (): string => {
    const of = (n: number, unit: string) => {
      const whole = Math.max(1, Math.round(n));
      return `${whole} ${unit}${whole === 1 ? "" : "s"}`;
    };
    if (s < 45) return "just now";
    if (s < 3570) return of(s / 60, "minute");
    if (s < 84600) return of(s / 3600, "hour");
    if (s < 2592000) return of(s / 86400, "day");
    if (s < 30240000) return of(s / 2592000, "month");
    return of(s / 31536000, "year");
  };

  const label = pick();
  if (label === "just now") return label;
  return future ? `in ${label}` : `${label} ago`;
}

export function absolute(iso: string | null | undefined): string {
  if (!iso) return "";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? "" : d.toISOString().replace("T", " ").slice(0, 19) + "Z";
}

export function duration(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined) return "—";
  if (seconds < 60) return `${seconds}s`;
  if (seconds < 3600) return `${Math.round(seconds / 60)}m`;
  return `${(seconds / 3600).toFixed(1)}h`;
}

export function percent(value: number | null | undefined, digits = 0): string {
  if (value === null || value === undefined) return "—";
  return `${(value * 100).toFixed(digits)}%`;
}

/** ISO-3166 alpha-2 to a flag emoji, for scanning a country column quickly. */
export function flag(code: string | null | undefined): string {
  if (!code || code.length !== 2) return "";
  const base = 0x1f1e6;
  return String.fromCodePoint(
    ...[...code.toUpperCase()].map((c) => base + c.charCodeAt(0) - 65),
  );
}

/**
 * Make a database-derived URL safe to put in an `href`.
 *
 * Returns undefined for anything that is not http(s). React does **not** block
 * `javascript:` URLs — it warns in development and sets the attribute anyway —
 * and every URL on these pages was read off a page the crawler visited, so it
 * is attacker-influenceable by definition. This origin is also the one whose
 * dev-server proxy attaches the operator's bearer token to every API request,
 * so a script running here is fully authenticated without ever seeing the
 * token. The backend validates at ingest; this is the second line, at the
 * point where the value actually becomes a navigation.
 */
export function safeHref(url: string | null | undefined): string | undefined {
  if (!url) return undefined;
  const trimmed = url.trim();
  // Deliberately an allow-list on the literal prefix rather than a parse:
  // `new URL()` resolves relative inputs against the current page, which would
  // quietly turn "javascript:..." handling into a same-origin navigation.
  if (!/^https?:\/\//i.test(trimmed)) return undefined;
  return trimmed;
}

/** `mailto:` for an address that actually looks like one. */
export function safeMailto(address: string | null | undefined): string | undefined {
  if (!address) return undefined;
  const trimmed = address.trim();
  if (!/^[^\s@<>"']+@[^\s@<>"']+\.[^\s@<>"']+$/.test(trimmed)) return undefined;
  return `mailto:${encodeURIComponent(trimmed)}`;
}

/** `tel:` for a normalised phone number. Numbers are stored in E.164. */
export function safeTel(phone: string | null | undefined): string | undefined {
  if (!phone) return undefined;
  const trimmed = phone.trim();
  if (!/^\+?[0-9][0-9 ()\-.]{4,24}$/.test(trimmed)) return undefined;
  return `tel:${trimmed.replace(/[^+0-9]/g, "")}`;
}

/** A calendar day where the operator is, not in UTC. */
export function day(offset = 0): string {
  const d = new Date();
  d.setDate(d.getDate() + offset);
  return [d.getFullYear(), d.getMonth() + 1, d.getDate()]
    .map((n) => String(n).padStart(2, "0")).join("-");
}

/** "2027-01-04" to "4 Jan", without a timezone shifting it by a day. */
export function onDay(iso: string): string {
  const [y, m, d] = iso.split("-").map(Number);
  const date = new Date(y!, m! - 1, d);
  return date.toLocaleDateString("en-GB", {
    day: "numeric", month: "short", ...(y === new Date().getFullYear() ? {} : { year: "numeric" }),
  });
}
