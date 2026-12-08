/** "5 min ago"-style label; `now` is injectable for tests. Accepts ISO or "YYYY-MM-DD HH:MM". */
export function relativeTime(value: string, now: number = Date.now()): string {
  const t = Date.parse(value.includes("T") ? value : value.replace(" ", "T"));
  if (Number.isNaN(t)) return value;
  const s = Math.max(0, Math.round((now - t) / 1000));
  if (s < 45) return "just now";
  const m = Math.round(s / 60);
  if (m < 60) return `${m} min ago`;
  const h = Math.round(m / 60);
  if (h < 24) return `${h} h ago`;
  const d = Math.round(h / 24);
  if (d < 30) return `${d} d ago`;
  return new Date(t).toLocaleDateString();
}

export function formatTokens(n: number): string {
  return n >= 1000 ? `${(n / 1000).toFixed(n >= 10000 ? 0 : 1)}k` : String(n);
}
