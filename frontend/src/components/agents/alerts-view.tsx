"use client";

import { ArrowUpRight, Bell, Bot, CheckCheck, ChevronsUp, CircleCheck, UserPlus } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { EmptyState, ErrorState, PageHeader, Panel } from "@/components/common/states";
import { SourceBadge } from "@/components/common/status";
import { ExecutionStatusBadge, SeverityBadge } from "@/components/agents/shared";
import { MachineLink } from "@/components/intelligence/shared";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Textarea } from "@/components/ui/textarea";
import { useApiAction, useApiQuery } from "@/hooks/use-api";
import { useRole } from "@/hooks/use-auth";
import { formatDateTime, formatRelative, titleCase } from "@/lib/format";
import { cn } from "@/lib/utils";
import type { User } from "@/types/api";
import type { AlertDetail, AlertItem } from "@/types/ops";

const OPERATORS = ["administrator", "operations_manager", "maintenance_engineer"];
const FIELD = [...OPERATORS, "technician"];
const SENSORS: Record<string, { label: string; unit: string; digits: number }> = {
  temperature_c: { label: "Temperature", unit: "°C", digits: 1 },
  vibration_mm_s: { label: "Vibration", unit: "mm/s", digits: 2 },
  pressure_bar: { label: "Pressure", unit: "bar", digits: 2 },
  speed_rpm: { label: "Speed", unit: "rpm", digits: 0 },
  load_pct: { label: "Load", unit: "%", digits: 1 },
};

function AlertDetailPanel({ id, role }: { id: number; role: string }) {
  const key = ["alerts", "detail", id];
  const detail = useApiQuery<AlertDetail>(key, `/alerts/${id}`, undefined, { refetchInterval: 5000 });
  const invalidate = [["alerts"], ["dashboard"], ["agents"]];
  const ack = useApiAction("POST", `/alerts/${id}/acknowledge`, { invalidate, success: "Alert acknowledged" });
  const escalate = useApiAction("POST", `/alerts/${id}/escalate`, { invalidate, success: "Severity raised" });
  const investigate = useApiAction<unknown, { execution_id: number }>("POST", `/alerts/${id}/investigate`, {
    invalidate, success: (r) => `Investigation #${r.execution_id} started`,
  });
  const [resolveOpen, setResolveOpen] = useState(false);
  const [assignOpen, setAssignOpen] = useState(false);

  if (detail.isPending) return <Skeleton className="h-96 w-full" />;
  if (detail.error) return <ErrorState error={detail.error} onRetry={() => detail.refetch()} />;
  const a = detail.data;
  const operator = OPERATORS.includes(role);
  const active = a.status !== "resolved";
  const latest = a.investigations[0];
  const busy = latest && ["queued", "running", "awaiting_approval"].includes(latest.status);

  return (
    <div className="space-y-4">
      <div>
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <SeverityBadge severity={a.severity} />
          <span className="text-xs text-muted-foreground">{titleCase(a.category)} · {titleCase(a.status)} · raised {formatRelative(a.created_at)}</span>
          {a.data_source && <SourceBadge sources={[a.data_source]} />}
        </div>
        <h2 className="mt-2 text-base font-semibold">{a.title}</h2>
        <p className="mt-0.5 text-sm text-muted-foreground">
          <MachineLink code={a.machine.code} /> <span className="ml-1.5">{a.machine.name} · {a.machine.equipment_label}</span>
        </p>
        {a.description && <p className="mt-2 text-[13px]">{a.description}</p>}
      </div>

      <div className="flex flex-wrap gap-2">
        {active && a.status === "open" && FIELD.includes(role) && (
          <Button size="sm" variant="outline" disabled={ack.isPending} onClick={() => ack.mutate(undefined)}><CheckCheck /> Acknowledge</Button>
        )}
        {active && operator && <Button size="sm" variant="outline" onClick={() => setAssignOpen(true)}><UserPlus /> Assign</Button>}
        {active && operator && a.severity !== "critical" && (
          <Button size="sm" variant="outline" disabled={escalate.isPending} onClick={() => escalate.mutate(undefined)}><ChevronsUp /> Escalate</Button>
        )}
        {active && operator && !busy && !a.work_order && (
          <Button size="sm" disabled={investigate.isPending} onClick={() => investigate.mutate(undefined)}><Bot /> Investigate and draft work order</Button>
        )}
        {active && operator && <Button size="sm" variant="outline" onClick={() => setResolveOpen(true)}><CircleCheck /> Resolve</Button>}
      </div>

      {(latest || a.work_order) && (
        <div className="grid gap-2 sm:grid-cols-2">
          {latest && (
            <Link href={`/agents/${latest.id}`} className="rounded-md border border-border p-3 transition-colors hover:border-primary/40">
              <p className="flex items-center justify-between text-xs text-muted-foreground">Investigation #{latest.id} <ArrowUpRight className="size-3.5" /></p>
              <div className="mt-1.5"><ExecutionStatusBadge status={latest.status as never} /></div>
              {latest.top_hypothesis && <p className="mt-1.5 text-[13px]">{latest.top_hypothesis} · {Math.round((latest.confidence ?? 0) * 100)}%</p>}
            </Link>
          )}
          {a.work_order && (
            <Link href={`/work-orders/${a.work_order.id}`} className="rounded-md border border-border p-3 transition-colors hover:border-primary/40">
              <p className="flex items-center justify-between text-xs text-muted-foreground">Work order <ArrowUpRight className="size-3.5" /></p>
              <p className="mt-1.5 font-mono text-xs text-primary">{a.work_order.code}</p>
              <p className="mt-1 text-[13px]">{titleCase(a.work_order.approval_status)} · {titleCase(a.work_order.completion_status)}</p>
            </Link>
          )}
        </div>
      )}

      {a.evidence?.reading && (
        <Panel title="Sensor evidence" description="Reading when the alert fired, and its deviation from the value expected at that load" bodyClassName="p-0">
          <table className="w-full text-[13px]">
            <tbody className="divide-y divide-border">
              {Object.entries(SENSORS).map(([key, meta]) => {
                const value = a.evidence?.reading?.[key];
                const sigma = a.evidence?.residual_sigma?.[key];
                return (
                  <tr key={key}>
                    <td className="px-4 py-2 text-muted-foreground">{meta.label}</td>
                    <td className="px-4 py-2 text-right tabular">{value == null ? "–" : value.toFixed(meta.digits)} <span className="text-xs text-muted-foreground">{meta.unit}</span></td>
                    <td className={cn("px-4 py-2 text-right tabular", sigma != null && Math.abs(sigma) >= 5 ? "font-semibold text-status-warning" : "text-muted-foreground")}>
                      {sigma == null ? "" : `${sigma >= 0 ? "+" : ""}${sigma.toFixed(1)}σ`}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </Panel>
      )}

      {a.prediction && (
        <div className="grid grid-cols-2 gap-2">
          <div className="rounded-md border border-border px-3 py-2.5"><p className="text-[11px] text-muted-foreground">Predicted remaining life</p><p className="mt-1 text-lg font-semibold tabular">{Math.round(a.prediction.rul_hours)} h</p></div>
          <div className="rounded-md border border-border px-3 py-2.5"><p className="text-[11px] text-muted-foreground">Failure probability</p><p className="mt-1 text-lg font-semibold tabular">{Math.round(a.prediction.failure_probability * 100)}%</p></div>
        </div>
      )}

      {a.shap && (
        <Panel title="Model explanation (SHAP)" description={`${a.shap.model} · scored ${formatRelative(a.shap.scored_at)}`}>
          <ul className="space-y-1.5">
            {a.shap.contributions.slice(0, 5).map((c) => (
              <li key={c.feature} className="flex justify-between gap-3 text-xs">
                <span className="truncate text-muted-foreground">{c.label}</span>
                <span className="font-medium tabular">{c.shap >= 0 ? "+" : "−"}{Math.abs(c.shap).toFixed(1)}</span>
              </li>
            ))}
          </ul>
          <p className="mt-2 text-[11px] text-muted-foreground">Change in predicted remaining life ({a.shap.unit}) relative to the average of {a.shap.base_value.toFixed(0)}.</p>
        </Panel>
      )}

      {latest?.summary && (
        <Panel title="AI diagnosis" description={`Investigation #${latest.id}`}>
          <p className="text-[13px] leading-relaxed">{latest.summary}</p>
          {latest.citations.length > 0 && (
            <ul className="mt-3 space-y-1 border-t border-border pt-3">
              {latest.citations.map((c, i) => <li key={`${c.role ?? ""}-${c.chunk_id}-${i}`} className="text-xs text-muted-foreground">{c.role ? `${titleCase(c.role)}: ` : ""}{c.citation}</li>)}
            </ul>
          )}
        </Panel>
      )}

      <p className="text-xs text-muted-foreground">
        {a.assignee ? `Assigned to ${a.assignee}. ` : "Unassigned. "}
        {a.acknowledged_at && `Acknowledged ${formatDateTime(a.acknowledged_at)}. `}
        {a.resolved_at && `Resolved ${formatDateTime(a.resolved_at)} (${titleCase(a.resolution ?? "")})${a.resolution_note ? `: ${a.resolution_note}` : ""}.`}
      </p>
      <ResolveDialog id={id} open={resolveOpen} onOpenChange={setResolveOpen} />
      <AssignDialog id={id} open={assignOpen} onOpenChange={setAssignOpen} />
    </div>
  );
}

function ResolveDialog({ id, open, onOpenChange }: { id: number; open: boolean; onOpenChange: (v: boolean) => void }) {
  const [resolution, setResolution] = useState("repaired");
  const [note, setNote] = useState("");
  const resolve = useApiAction<{ resolution: string; note: string | null }>("POST", `/alerts/${id}/resolve`, {
    invalidate: [["alerts"], ["dashboard"]], success: "Alert resolved",
  });
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Resolve alert</DialogTitle>
          <DialogDescription>The resolution feeds the alert precision figure in Analytics, so choose it carefully.</DialogDescription>
        </DialogHeader>
        <div className="space-y-3">
          <div className="space-y-1.5">
            <Label>Resolution</Label>
            <Select value={resolution} onValueChange={setResolution}>
              <SelectTrigger className="w-full"><SelectValue /></SelectTrigger>
              <SelectContent>
                <SelectItem value="repaired">Real fault, repaired</SelectItem>
                <SelectItem value="false_alarm">False alarm</SelectItem>
                <SelectItem value="duplicate">Duplicate of another alert</SelectItem>
                <SelectItem value="monitoring">Real but tolerable, monitoring</SelectItem>
              </SelectContent>
            </Select>
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="note">Note (optional)</Label>
            <Textarea id="note" value={note} onChange={(e) => setNote(e.target.value)} maxLength={1000} rows={3} />
          </div>
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>Cancel</Button>
          <Button disabled={resolve.isPending} onClick={() => resolve.mutate({ resolution, note: note.trim() || null }, { onSuccess: () => onOpenChange(false) })}>Resolve</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function AssignDialog({ id, open, onOpenChange }: { id: number; open: boolean; onOpenChange: (v: boolean) => void }) {
  const users = useApiQuery<User[]>(["users"], "/users", undefined, { enabled: open, retry: false });
  const [userId, setUserId] = useState<string>("");
  const assign = useApiAction<{ user_id: number }>("POST", `/alerts/${id}/assign`, { invalidate: [["alerts"]], success: "Alert assigned" });
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Assign alert</DialogTitle>
          <DialogDescription>Choose who owns the follow-up.</DialogDescription>
        </DialogHeader>
        {users.error ? (
          <p className="text-[13px] text-muted-foreground">Only administrators can list users. Acknowledging an alert assigns it to you.</p>
        ) : (
          <Select value={userId} onValueChange={setUserId}>
            <SelectTrigger className="w-full"><SelectValue placeholder="Select a person" /></SelectTrigger>
            <SelectContent>
              {(users.data ?? []).filter((u) => u.is_active).map((u) => <SelectItem key={u.id} value={String(u.id)}>{u.full_name} · {titleCase(u.role)}</SelectItem>)}
            </SelectContent>
          </Select>
        )}
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>Cancel</Button>
          <Button disabled={!userId || assign.isPending} onClick={() => assign.mutate({ user_id: Number(userId) }, { onSuccess: () => onOpenChange(false) })}>Assign</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

export function AlertsView() {
  const role = useRole();
  const [status, setStatus] = useState("active");
  const [severity, setSeverity] = useState("all");
  const [selected, setSelected] = useState<number | null>(null);
  const alerts = useApiQuery<{ items: AlertItem[]; counts: Record<string, number> }>(
    ["alerts", "list", status, severity], "/alerts",
    { status: status === "all" ? undefined : status, severity: severity === "all" ? undefined : severity },
    { refetchInterval: 5000, placeholderData: (previous) => previous },
  );
  const items = alerts.data?.items ?? [];
  const current = items.find((a) => a.id === selected) ?? items[0];
  const counts = alerts.data?.counts ?? {};

  return (
    <>
      <PageHeader
        title="Alert Inbox"
        description="Alerts raised by threshold rules and models on live telemetry. High and critical alerts start an investigation automatically."
        actions={
          <Select value={severity} onValueChange={setSeverity}>
            <SelectTrigger size="sm" className="w-40" aria-label="Severity"><SelectValue /></SelectTrigger>
            <SelectContent>
              <SelectItem value="all">All severities</SelectItem>
              {["critical", "high", "medium", "low"].map((s) => <SelectItem key={s} value={s}>{titleCase(s)}</SelectItem>)}
            </SelectContent>
          </Select>
        }
      />
      <Tabs value={status} onValueChange={(v) => { setStatus(v); setSelected(null); }}>
        <TabsList>
          <TabsTrigger value="active">Active ({(counts.open ?? 0) + (counts.acknowledged ?? 0)})</TabsTrigger>
          <TabsTrigger value="open">Open ({counts.open ?? 0})</TabsTrigger>
          <TabsTrigger value="resolved">Resolved ({counts.resolved ?? 0})</TabsTrigger>
          <TabsTrigger value="all">All</TabsTrigger>
        </TabsList>
      </Tabs>
      {alerts.isPending ? (
        <Skeleton className="h-96 w-full" />
      ) : alerts.error ? (
        <div className="surface-panel"><ErrorState error={alerts.error} onRetry={() => alerts.refetch()} /></div>
      ) : items.length === 0 ? (
        <div className="surface-panel">
          <EmptyState icon={Bell} title="No alerts here" description={<>Alerts appear when live telemetry crosses a limit. Start the simulation and inject a fault in <Link href="/live" className="text-primary hover:underline">Live Monitoring</Link> to see one.</>} />
        </div>
      ) : (
        <div className="grid gap-3 lg:grid-cols-[minmax(0,22rem)_minmax(0,1fr)] xl:grid-cols-[minmax(0,26rem)_minmax(0,1fr)]">
          <div className="surface-panel max-h-[calc(100vh-15rem)] overflow-y-auto [scrollbar-width:thin]">
            <ul className="divide-y divide-border">
              {items.map((a) => (
                <li key={a.id}>
                  <button
                    onClick={() => setSelected(a.id)}
                    className={cn("w-full border-l-2 px-4 py-3 text-left transition-colors hover:bg-muted/40",
                      current?.id === a.id ? "border-primary bg-muted/40" : "border-transparent")}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <SeverityBadge severity={a.severity} />
                      <span className="text-[11px] text-muted-foreground">{formatRelative(a.created_at)}</span>
                    </div>
                    <p className="mt-1 truncate text-[13px] font-medium">{a.title}</p>
                    <p className="mt-0.5 flex items-center gap-2 text-xs text-muted-foreground">
                      <span>{titleCase(a.status)}</span>
                      {a.investigation && <span>· investigation {a.investigation.status.replace("_", " ")}</span>}
                      {a.work_order && <span className="font-mono text-[11px]">· {a.work_order.code}</span>}
                    </p>
                  </button>
                </li>
              ))}
            </ul>
          </div>
          <div className="surface-panel p-4">{current && <AlertDetailPanel key={current.id} id={current.id} role={role} />}</div>
        </div>
      )}
    </>
  );
}
