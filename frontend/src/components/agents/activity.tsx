"use client";

import { Activity, ArrowUpRight, Bell, Bot, ClipboardList, Compass, MessagesSquare, Wrench } from "lucide-react";
import Link from "next/link";

import { EmptyState, Panel } from "@/components/common/states";
import { ExecutionsTable } from "@/components/agents/agents-view";
import { ExecutionStatusBadge, SeverityBadge } from "@/components/agents/shared";
import { WorkOrderStatus } from "@/components/maintenance/work-orders-view";
import { Skeleton } from "@/components/ui/skeleton";
import { useApiQuery } from "@/hooks/use-api";
import { formatDateTime, formatRelative } from "@/lib/format";
import type { AlertItem, ExecutionSummary, WorkOrderItem } from "@/types/ops";

export function RecentDiagnoses() {
  const runs = useApiQuery<ExecutionSummary[]>(["agents", "executions", "recent"], "/agents/executions", { limit: 5 }, { refetchInterval: 8000 });
  return (
    <Panel title="Recent AI diagnoses" description="Latest investigations by the agent workflow"
           action={<Link href="/agents" className="text-xs text-primary hover:underline">View all</Link>} bodyClassName="p-0">
      {runs.isPending ? <div className="p-4"><Skeleton className="h-32" /></div>
        : !runs.data?.length ? <EmptyState icon={Bot} className="py-5" title="No investigations yet" description="They start automatically when a high or critical alert is raised." />
        : <ExecutionsTable rows={runs.data} compact />}
    </Panel>
  );
}

const STEPS = [
  { icon: Activity, href: "/live", title: "Start the simulation", text: "Live Monitoring: press Start, pick a machine such as P-104 and inject Accelerated bearing wear." },
  { icon: Bell, href: "/alerts", title: "Watch the alert arrive", text: "Vibration crosses its limit within a few readings; the alert carries the sensor evidence." },
  { icon: Bot, href: "/agents", title: "Follow the investigation", text: "The agents triage, retrieve manual sections and past repairs, test hypotheses on telemetry and draft a work order." },
  { icon: Compass, href: "/agents", title: "Approve as the engineer", text: "Review the diagnosis, critic checks and schedule, edit if needed, then approve." },
  { icon: Wrench, href: "/work-orders", title: "Complete the repair", text: "Sign in as the technician: start the work order, tick the checklist, record the outcome." },
  { icon: MessagesSquare, href: "/copilot", title: "Ask the copilot", text: "“Why is P-104 flagged?” or “Which machines are at risk in the next 48 hours?”" },
];

export function GuidedDemo() {
  return (
    <Panel title="Guided demo" description="The full fault-to-repair scenario. At 1× speed an injected fault takes a few minutes to reach failure; at 4× it fails in about a minute.">
      <ol className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
        {STEPS.map((step, i) => (
          <li key={step.title}>
            <Link href={step.href} className="flex h-full gap-3 rounded-md border border-border p-3 transition-colors hover:border-primary/40">
              <span className="flex size-7 shrink-0 items-center justify-center rounded-md border border-primary/30 bg-primary/10 text-xs font-semibold text-primary">{i + 1}</span>
              <span>
                <span className="flex items-center gap-1.5 text-[13px] font-medium"><step.icon className="size-3.5 text-muted-foreground" />{step.title}</span>
                <span className="mt-0.5 block text-xs leading-relaxed text-muted-foreground">{step.text}</span>
              </span>
            </Link>
          </li>
        ))}
      </ol>
    </Panel>
  );
}

export function MachineActivity({ code }: { code: string }) {
  const alerts = useApiQuery<{ items: AlertItem[] }>(["alerts", "machine", code], "/alerts", { machine: code, limit: 5 });
  const runs = useApiQuery<ExecutionSummary[]>(["agents", "executions", "machine", code], "/agents/executions", { machine: code, limit: 5 });
  const wos = useApiQuery<{ items: WorkOrderItem[] }>(["work-orders", "machine", code], "/work-orders", { machine: code, limit: 10 });
  const openWos = (wos.data?.items ?? []).filter((w) => !["completed", "cancelled"].includes(w.completion_status) && w.approval_status !== "rejected");
  return (
    <div className="grid gap-3 xl:grid-cols-3">
      <Panel title="Alerts" description="Most recent first" bodyClassName="p-0">
        {!alerts.data?.items.length ? <EmptyState icon={Bell} className="py-5" title="No alerts for this machine" /> : (
          <ul className="divide-y divide-border">
            {alerts.data.items.map((a) => (
              <li key={a.id} className="px-4 py-2.5 text-[13px]">
                <div className="flex items-center justify-between gap-2"><SeverityBadge severity={a.severity} /><span className="text-[11px] text-muted-foreground">{formatRelative(a.created_at)} · {a.status}</span></div>
                <Link href="/alerts" className="mt-0.5 block truncate hover:text-primary">{a.title}</Link>
              </li>
            ))}
          </ul>
        )}
      </Panel>
      <Panel title="AI diagnosis" description="Investigations of this machine" bodyClassName="p-0">
        {!runs.data?.length ? <EmptyState icon={Bot} className="py-5" title="Not investigated" /> : (
          <ul className="divide-y divide-border">
            {runs.data.map((r) => (
              <li key={r.id} className="px-4 py-2.5 text-[13px]">
                <div className="flex items-center justify-between gap-2"><ExecutionStatusBadge status={r.status} /><span className="text-[11px] text-muted-foreground">{formatRelative(r.started_at)}</span></div>
                <Link href={`/agents/${r.id}`} className="mt-0.5 flex items-center gap-1 hover:text-primary">
                  #{r.id} {r.top_hypothesis ?? "in progress"}{r.confidence != null ? ` · ${Math.round(r.confidence * 100)}%` : ""} <ArrowUpRight className="size-3" />
                </Link>
              </li>
            ))}
          </ul>
        )}
      </Panel>
      <Panel title="Open work orders" bodyClassName="p-0">
        {!openWos.length ? <EmptyState icon={ClipboardList} className="py-5" title="No open work orders" /> : (
          <ul className="divide-y divide-border">
            {openWos.map((w) => (
              <li key={w.id} className="px-4 py-2.5 text-[13px]">
                <div className="flex items-center justify-between gap-2"><Link href={`/work-orders/${w.id}`} className="font-mono text-xs text-primary hover:underline">{w.code}</Link><WorkOrderStatus wo={w} /></div>
                <p className="mt-0.5 truncate text-xs text-muted-foreground">{w.scheduled_for ? `Scheduled ${formatDateTime(w.scheduled_for)}` : "Not scheduled"} · {w.technician?.name ?? "unassigned"}</p>
              </li>
            ))}
          </ul>
        )}
      </Panel>
    </div>
  );
}
