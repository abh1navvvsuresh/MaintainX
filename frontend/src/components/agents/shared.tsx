import { CircleCheck, CircleDashed, CircleX, Clock, Hourglass, Loader2, OctagonAlert, TriangleAlert, UserCheck } from "lucide-react";

import { cn } from "@/lib/utils";
import type { ExecutionSummary, Severity, WorkflowGraph } from "@/types/ops";

export const EXECUTION_STATUS: Record<ExecutionSummary["status"], { label: string; color: string; icon: typeof Clock }> = {
  queued: { label: "Queued", color: "var(--status-neutral)", icon: Clock },
  running: { label: "Running", color: "var(--status-info)", icon: Loader2 },
  awaiting_approval: { label: "Awaiting approval", color: "var(--status-warning)", icon: UserCheck },
  completed: { label: "Approved", color: "var(--status-healthy)", icon: CircleCheck },
  rejected: { label: "Rejected", color: "var(--status-neutral)", icon: CircleX },
  failed: { label: "Failed", color: "var(--status-critical)", icon: OctagonAlert },
};

export function ExecutionStatusBadge({ status }: { status: ExecutionSummary["status"] }) {
  const meta = EXECUTION_STATUS[status] ?? EXECUTION_STATUS.queued;
  return (
    <span className="inline-flex items-center gap-1.5 text-xs font-medium" style={{ color: meta.color }}>
      <meta.icon className={cn("size-3.5", status === "running" && "animate-spin")} />
      <span className="text-foreground/90">{meta.label}</span>
    </span>
  );
}

export const SEVERITY_META: Record<Severity, { label: string; color: string; icon: typeof Clock }> = {
  critical: { label: "Critical", color: "var(--status-critical)", icon: OctagonAlert },
  high: { label: "High", color: "var(--status-warning)", icon: TriangleAlert },
  medium: { label: "Medium", color: "var(--status-info)", icon: Hourglass },
  low: { label: "Low", color: "var(--status-neutral)", icon: CircleDashed },
};

export function SeverityBadge({ severity }: { severity: Severity }) {
  const meta = SEVERITY_META[severity] ?? SEVERITY_META.medium;
  return (
    <span className="inline-flex items-center gap-1.5 text-xs font-medium" style={{ color: meta.color }}>
      <meta.icon className="size-3.5" />
      <span className="text-foreground/90">{meta.label}</span>
    </span>
  );
}

export function ConfidenceBar({ value, className }: { value: number | null | undefined; className?: string }) {
  if (value == null) return <span className="text-muted-foreground/50">–</span>;
  const color = value >= 0.6 ? "var(--chart-1)" : value >= 0.4 ? "var(--chart-2)" : "var(--chart-4)";
  return (
    <span className={cn("flex items-center gap-2", className)}>
      <span className="block h-1.5 w-16 shrink-0 rounded-sm bg-muted/70">
        <span className="block h-full rounded-sm" style={{ width: `${Math.max(2, value * 100)}%`, background: color }} />
      </span>
      <span className="w-9 text-right text-xs tabular">{Math.round(value * 100)}%</span>
    </span>
  );
}

// Fixed layout for the eight-node workflow: main path left to right, loops drawn as arcs.
const POSITIONS: Record<string, [number, number]> = {
  triage: [70, 70], diagnosis: [200, 70], data_analysis: [330, 70], planner: [460, 70],
  critic: [590, 70], scheduler: [590, 170], human_review: [400, 170], finalize: [210, 170],
};
const NODE_W = 108;
const NODE_H = 34;

/** The investigation workflow. `active` highlights the current stage; `counts` shows how
 *  many runs sit at each stage (control-center view). */
export function WorkflowGraphView({
  graph,
  active,
  visited = [],
  counts,
}: {
  graph: WorkflowGraph;
  active?: string | null;
  visited?: string[];
  counts?: Record<string, number>;
}) {
  const centre = (id: string) => POSITIONS[id] ?? [0, 0];
  return (
    <svg viewBox="0 0 680 220" className="h-auto w-full" role="img" aria-label="Investigation workflow graph">
      <defs>
        <marker id="arrow" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
          <path d="M0,0 L8,4 L0,8 z" fill="var(--chart-axis)" />
        </marker>
      </defs>
      {graph.edges.map((edge) => {
        const [x1, y1] = centre(edge.source);
        const [x2, y2] = centre(edge.target);
        const loop = edge.label === "revise";
        const path = loop
          ? edge.source === "critic"
            ? `M${x1 - 20},${y1 - NODE_H / 2} C${x1 - 120},${y1 - 75} ${x2 + 100},${y2 - 75} ${x2 + 20},${y2 - NODE_H / 2}`
            : `M${x1 - NODE_W / 2 + 10},${y1 - NODE_H / 2} C${x1 - 120},${y1 - 60} ${x2 + 40},${y2 + 40} ${x2 + 10},${y2 + NODE_H / 2}`
          : y1 === y2
            ? `M${x1 + (x2 > x1 ? NODE_W / 2 : -NODE_W / 2)},${y1} L${x2 + (x2 > x1 ? -NODE_W / 2 : NODE_W / 2)},${y2}`
            : `M${x1},${y1 + NODE_H / 2} L${x2},${y2 - NODE_H / 2}`;
        return (
          <g key={`${edge.source}-${edge.target}`}>
            <path d={path} fill="none" stroke="var(--chart-axis)" strokeOpacity={loop ? 0.55 : 0.8} strokeWidth={1.2}
                  strokeDasharray={loop ? "4 3" : undefined} markerEnd="url(#arrow)" />
          </g>
        );
      })}
      <text x={395} y={18} fontSize={9.5} fill="var(--chart-axis)" textAnchor="middle">revise (critic)</text>
      <text x={300} y={212} fontSize={9.5} fill="var(--chart-axis)" textAnchor="middle">revise (engineer)</text>
      {graph.nodes.map((node) => {
        const [x, y] = centre(node.id);
        const isActive = node.id === active;
        const seen = visited.includes(node.id);
        const count = counts?.[node.id];
        return (
          <g key={node.id}>
            <rect
              x={x - NODE_W / 2} y={y - NODE_H / 2} width={NODE_W} height={NODE_H} rx={6}
              fill={isActive ? "color-mix(in oklab, var(--primary) 22%, var(--card))" : "var(--card)"}
              stroke={isActive ? "var(--primary)" : seen ? "color-mix(in oklab, var(--primary) 45%, var(--border))" : "var(--border)"}
              strokeWidth={isActive ? 1.6 : 1}
            />
            <text x={x} y={y + 4} fontSize={10.5} fill={isActive || seen ? "var(--foreground)" : "var(--muted-foreground)"} textAnchor="middle">
              {node.label}
            </text>
            {count ? (
              <g>
                <circle cx={x + NODE_W / 2 - 4} cy={y - NODE_H / 2 + 2} r={8} fill="var(--status-warning)" />
                <text x={x + NODE_W / 2 - 4} y={y - NODE_H / 2 + 5.5} fontSize={9.5} fontWeight={600} fill="#000" textAnchor="middle">{count}</text>
              </g>
            ) : null}
          </g>
        );
      })}
    </svg>
  );
}
