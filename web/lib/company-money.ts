// Formatting shared by the company money map and its page. Amounts are cents.

export function dollars(cents: number): string {
  const n = cents / 100;
  if (n >= 1_000_000) return `$${+(n / 1_000_000).toFixed(1)}M`;
  if (n >= 1_000) return `$${Math.round(n / 1_000)}K`;
  return `$${Math.round(n)}`;
}

export function percent(share: number | null): string {
  if (share === null) return "—";
  const p = share * 100;
  return `${p >= 10 ? p.toFixed(0) : p >= 1 ? p.toFixed(1) : p.toFixed(2)}%`;
}
