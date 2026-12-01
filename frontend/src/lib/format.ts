const number = new Intl.NumberFormat("en-IN");
const compact = new Intl.NumberFormat("en-IN", { notation: "compact", maximumFractionDigits: 1 });
const currency = new Intl.NumberFormat("en-IN", {
  style: "currency",
  currency: "INR",
  notation: "compact",
  maximumFractionDigits: 1,
});
const dateFmt = new Intl.DateTimeFormat("en-GB", { day: "2-digit", month: "short", year: "numeric" });
const dateTimeFmt = new Intl.DateTimeFormat("en-GB", {
  day: "2-digit",
  month: "short",
  hour: "2-digit",
  minute: "2-digit",
});
const timeFmt = new Intl.DateTimeFormat("en-GB", { hour: "2-digit", minute: "2-digit" });

export const DASH = "–";

export const formatNumber = (value: number | null | undefined, digits = 0) =>
  value == null ? DASH : digits ? value.toFixed(digits) : number.format(value);
export const formatCompact = (value: number | null | undefined) =>
  value == null ? DASH : compact.format(value);
export const formatCurrency = (value: number | null | undefined) =>
  value == null ? DASH : currency.format(value);
export const formatDate = (value: string | null | undefined) =>
  value ? dateFmt.format(new Date(value)) : DASH;
export const formatDateTime = (value: string | null | undefined) =>
  value ? dateTimeFmt.format(new Date(value)) : DASH;
export const formatTime = (value: string | null | undefined) =>
  value ? timeFmt.format(new Date(value)) : DASH;

export function formatRelative(value: string | null | undefined): string {
  if (!value) return DASH;
  const minutes = Math.round((Date.now() - new Date(value).getTime()) / 60000);
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 48) return `${hours} h ago`;
  return `${Math.round(hours / 24)} d ago`;
}

export function formatDueIn(days: number): string {
  if (days < 0) return `${Math.abs(days)} d overdue`;
  if (days === 0) return "Due today";
  return `In ${days} d`;
}

export const titleCase = (value: string) =>
  value.replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase());

export const ROLE_LABELS: Record<string, string> = {
  administrator: "Administrator",
  operations_manager: "Operations Manager",
  maintenance_engineer: "Maintenance Engineer",
  technician: "Technician",
  viewer: "Viewer",
};

/** "simulated" | "dataset:cmapss" | "live" -> human label. */
export function sourceLabel(source: string): string {
  if (source === "simulated") return "Simulated";
  if (source.startsWith("dataset:")) return `Benchmark dataset (${source.slice(8)})`;
  if (source === "live") return "Live sensors";
  return titleCase(source);
}
