import type { LucideIcon } from "lucide-react";
import type { ReactNode } from "react";

import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";

type Tone = "default" | "healthy" | "warning" | "critical";

const TONE: Record<Tone, string> = {
  default: "text-muted-foreground",
  healthy: "text-status-healthy",
  warning: "text-status-warning",
  critical: "text-status-critical",
};

export function StatTile({
  label,
  value,
  unit,
  hint,
  icon: Icon,
  tone = "default",
  loading,
  pending,
}: {
  label: string;
  value: ReactNode;
  unit?: string;
  hint?: ReactNode;
  icon: LucideIcon;
  tone?: Tone;
  loading?: boolean;
  /** The metric needs a later phase (for example a trained model). Shows no number. */
  pending?: string;
}) {
  return (
    <div className="surface-panel flex min-h-[6.5rem] flex-col justify-between p-4">
      <div className="flex items-center justify-between gap-2">
        <span className="text-xs text-muted-foreground">{label}</span>
        <Icon className={cn("size-4", TONE[tone])} />
      </div>
      {loading ? (
        <Skeleton className="h-7 w-20" />
      ) : pending ? (
        <div>
          <p className="text-2xl font-semibold leading-none text-muted-foreground/50">–</p>
          <p className="mt-1.5 text-[11px] text-muted-foreground">{pending}</p>
        </div>
      ) : (
        <div>
          <p className="text-2xl font-semibold leading-none tracking-tight tabular">
            {value}
            {unit && <span className="ml-1 text-sm font-normal text-muted-foreground">{unit}</span>}
          </p>
          {hint && <p className="mt-1.5 text-[11px] text-muted-foreground">{hint}</p>}
        </div>
      )}
    </div>
  );
}
