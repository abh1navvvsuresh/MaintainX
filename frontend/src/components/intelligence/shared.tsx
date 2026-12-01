import { CircleAlert, CircleCheck, FlaskConical, Info, OctagonAlert, TriangleAlert } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";

import { EmptyState } from "@/components/common/states";
import { cn } from "@/lib/utils";
import type { Explanation, RiskLevel } from "@/types/api";

export const RISK_META: Record<RiskLevel, { label: string; color: string; icon: typeof Info }> = {
  critical: { label: "Critical", color: "var(--status-critical)", icon: OctagonAlert },
  high: { label: "High", color: "var(--status-warning)", icon: TriangleAlert },
  medium: { label: "Medium", color: "var(--status-info)", icon: CircleAlert },
  low: { label: "Low", color: "var(--status-healthy)", icon: CircleCheck },
};

/** Risk level as icon + label, so it never relies on colour alone. */
export function RiskBadge({ level }: { level: RiskLevel | null }) {
  if (!level) return <span className="text-muted-foreground/50">–</span>;
  const meta = RISK_META[level];
  return (
    <span className="inline-flex items-center gap-1.5 text-xs font-medium" style={{ color: meta.color }}>
      <meta.icon className="size-3.5" />
      <span className="text-foreground/90">{meta.label}</span>
    </span>
  );
}

export function ProbabilityBar({ value, level }: { value: number | null; level: RiskLevel | null }) {
  if (value == null) return <span className="text-muted-foreground/50">–</span>;
  return (
    <span className="flex items-center gap-2">
      <span className="h-1.5 w-20 rounded-sm bg-muted/70">
        <span
          className="block h-full rounded-sm"
          style={{ width: `${Math.max(2, value * 100)}%`, background: level ? RISK_META[level].color : "var(--chart-1)" }}
        />
      </span>
      <span className="w-9 text-right tabular">{Math.round(value * 100)}%</span>
    </span>
  );
}

export function MetricTile({ label, value, hint }: { label: string; value: ReactNode; hint?: ReactNode }) {
  return (
    <div className="rounded-md border border-border bg-background/40 px-3 py-2.5">
      <p className="text-[11px] text-muted-foreground">{label}</p>
      <p className="mt-1 text-lg font-semibold leading-none tracking-tight tabular">{value}</p>
      {hint && <p className="mt-1 text-[11px] text-muted-foreground">{hint}</p>}
    </div>
  );
}

/** States plainly that numbers come from a public benchmark, not the customer's plant. */
export function BenchmarkNote({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <p className={cn("flex gap-2 rounded-md border border-status-info/25 bg-status-info/[0.07] px-3 py-2 text-xs leading-relaxed text-muted-foreground", className)}>
      <FlaskConical className="mt-0.5 size-3.5 shrink-0 text-status-info" />
      <span>{children}</span>
    </p>
  );
}

export function NoModels({ what }: { what: string }) {
  return (
    <EmptyState
      icon={Info}
      title="No trained models yet"
      description={
        <>
          {what} appear after the training pipeline has run:{" "}
          <code className="rounded bg-muted px-1 font-mono text-[11px]">python -m app.ml.pipeline all</code>
        </>
      }
    />
  );
}

/** Local SHAP explanation: diverging bars around zero. Cyan adds remaining life,
 *  magenta removes it; the signed number is printed on every row. */
export function ShapBars({ explanation, compact = false }: { explanation: Explanation; compact?: boolean }) {
  const rows = explanation.contributions ?? [];
  const max = Math.max(0.001, ...rows.map((row) => Math.abs(row.shap)));
  const unit = explanation.unit?.split(" ")[0] ?? "cycles";
  return (
    <div>
      <ul className="space-y-1.5">
        {rows.slice(0, compact ? 5 : rows.length).map((row) => {
          const width = (Math.abs(row.shap) / max) * 50;
          const positive = row.shap >= 0;
          return (
            <li key={row.feature} className={cn("grid items-center gap-2 text-xs", compact ? "grid-cols-[minmax(0,1.7fr)_minmax(0,1fr)_2.75rem]" : "grid-cols-[minmax(0,1fr)_10rem_3rem]")}>
              <span className="truncate text-muted-foreground" title={`${row.label} = ${row.value} (standardised)`}>
                {row.label}
              </span>
              <span className="relative h-2 rounded-sm bg-muted/50">
                <span className="absolute inset-y-0 left-1/2 w-px bg-border" />
                <span
                  className="absolute inset-y-0 rounded-sm"
                  style={{
                    width: `${width}%`,
                    left: positive ? "50%" : `${50 - width}%`,
                    background: positive ? "var(--chart-1)" : "var(--chart-4)",
                  }}
                />
              </span>
              <span className="text-right font-medium tabular">
                {positive ? "+" : "−"}
                {Math.abs(row.shap).toFixed(1)}
              </span>
            </li>
          );
        })}
      </ul>
      <p className="mt-3 text-[11px] leading-relaxed text-muted-foreground">
        {unit === "hours" ? "Hours" : "Cycles"} added to (+) or removed from (−) the average prediction of {explanation.base_value?.toFixed(0)} {unit}.
        {explanation.other_features_shap != null && <> All other features combined: {explanation.other_features_shap >= 0 ? "+" : "−"}{Math.abs(explanation.other_features_shap).toFixed(1)}.</>}
      </p>
    </div>
  );
}

export function MachineLink({ code }: { code: string }) {
  return (
    <Link href={`/machines/${code}`} className="font-mono text-xs text-primary hover:underline">
      {code}
    </Link>
  );
}
