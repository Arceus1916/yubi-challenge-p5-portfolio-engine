export function formatCurrency(value: number | string | null | undefined): string {
  if (value === null || value === undefined || value === "") return "--";
  const num = typeof value === "string" ? Number(value) : value;
  if (!Number.isFinite(num)) return "--";
  return new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: "USD",
    maximumFractionDigits: Math.abs(num) >= 1000 ? 0 : 2,
  }).format(num);
}

export function formatCurrencyPrecise(value: number | string | null | undefined): string {
  if (value === null || value === undefined || value === "") return "--";
  const num = typeof value === "string" ? Number(value) : value;
  if (!Number.isFinite(num)) return "--";
  return new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: "USD",
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(num);
}

export function formatPercent(
  ratio: number | string | null | undefined,
  decimals = 2,
  signed = false,
): string {
  if (ratio === null || ratio === undefined || ratio === "") return "--";
  const num = typeof ratio === "string" ? Number(ratio) : ratio;
  if (!Number.isFinite(num)) return "--";
  const pct = num * 100;
  const prefix = signed && pct > 0 ? "+" : "";
  return `${prefix}${pct.toFixed(decimals)}%`;
}

export function formatNumber(value: number | string | null | undefined, decimals = 2): string {
  if (value === null || value === undefined || value === "") return "--";
  const num = typeof value === "string" ? Number(value) : value;
  if (!Number.isFinite(num)) return "--";
  return num.toLocaleString("en-US", {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  });
}

export function formatShortId(id: string | null | undefined): string {
  if (!id) return "--";
  return id.length > 10 ? `${id.slice(0, 8)}...` : id;
}

export function formatTimestamp(iso: string | null | undefined): string {
  if (!iso) return "--";
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) return iso;
  return dt.toISOString().replace("T", " ").slice(0, 19);
}
