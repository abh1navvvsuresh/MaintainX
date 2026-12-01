"use client";

import { ArrowLeft, ArrowUpRight, Check, ClipboardList, Play, Plus } from "lucide-react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useState } from "react";

import { EmptyState, ErrorState, PageHeader, Panel } from "@/components/common/states";
import { MachineLink, MetricTile } from "@/components/intelligence/shared";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Textarea } from "@/components/ui/textarea";
import { useApiAction, useApiQuery } from "@/hooks/use-api";
import { useRole } from "@/hooks/use-auth";
import { formatCurrency, formatDateTime, titleCase } from "@/lib/format";
import { cn } from "@/lib/utils";
import type { TechnicianOption, WorkOrderDetail, WorkOrderItem } from "@/types/ops";

const OPERATORS = ["administrator", "operations_manager", "maintenance_engineer"];
const REVIEWERS = ["administrator", "maintenance_engineer"];
const FIELD = [...OPERATORS, "technician"];
const INVALIDATE = [["work-orders"], ["alerts"], ["dashboard"], ["machines"], ["agents"], ["maintenance"]];

export function WorkOrderStatus({ wo }: { wo: Pick<WorkOrderItem, "approval_status" | "completion_status"> }) {
  const [label, color] =
    wo.completion_status === "completed" ? ["Completed", "var(--status-healthy)"]
      : wo.completion_status === "cancelled" ? ["Cancelled", "var(--status-neutral)"]
      : wo.completion_status === "in_progress" ? ["In progress", "var(--status-info)"]
      : wo.approval_status === "pending_approval" ? ["Awaiting approval", "var(--status-warning)"]
      : wo.approval_status === "rejected" ? ["Rejected", "var(--status-neutral)"]
      : ["Scheduled", "var(--chart-1)"];
  return (
    <span className="inline-flex items-center gap-1.5 text-xs font-medium">
      <span className="size-1.5 rounded-full" style={{ background: color }} />
      {label}
    </span>
  );
}

function CreateDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (v: boolean) => void }) {
  const router = useRouter();
  const machines = useApiQuery<{ items: { code: string; name: string }[] }>(["machines", "all"], "/machines", { page_size: 100 }, { enabled: open });
  const techs = useApiQuery<{ id: number; full_name: string; shift: string }[]>(["maintenance", "technicians"], "/maintenance/technicians", undefined, { enabled: open });
  const [form, setForm] = useState({ machine_code: "", description: "", priority: "medium", steps: "", technician: "none", scheduled: "", hours: "" });
  const create = useApiAction<Record<string, unknown>, WorkOrderItem>("POST", "/work-orders", { invalidate: INVALIDATE, success: (r) => `${r.code} created` });
  const set = (k: keyof typeof form) => (v: string) => setForm((f) => ({ ...f, [k]: v }));
  const submit = () => create.mutate({
    machine_code: form.machine_code, description: form.description, priority: form.priority,
    repair_steps: form.steps.split("\n").map((s) => s.trim()).filter(Boolean),
    technician_id: form.technician === "none" ? null : Number(form.technician),
    scheduled_for: form.scheduled ? new Date(form.scheduled).toISOString() : null,
    estimated_hours: form.hours ? Number(form.hours) : null,
    safety_precautions: ["Lock out and tag out every energy source before opening the machine (SP-01)."],
  }, { onSuccess: (r) => { onOpenChange(false); router.push(`/work-orders/${r.id}`); } });
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-xl">
        <DialogHeader>
          <DialogTitle>New work order</DialogTitle>
          <DialogDescription>Engineers&apos; and administrators&apos; work orders are approved on creation; others go to an engineer for approval.</DialogDescription>
        </DialogHeader>
        <div className="grid gap-3 sm:grid-cols-2">
          <div className="space-y-1.5">
            <Label>Machine</Label>
            <Select value={form.machine_code} onValueChange={set("machine_code")}>
              <SelectTrigger className="w-full"><SelectValue placeholder="Select" /></SelectTrigger>
              <SelectContent>{(machines.data?.items ?? []).map((m) => <SelectItem key={m.code} value={m.code}>{m.code} · {m.name}</SelectItem>)}</SelectContent>
            </Select>
          </div>
          <div className="space-y-1.5">
            <Label>Priority</Label>
            <Select value={form.priority} onValueChange={set("priority")}>
              <SelectTrigger className="w-full"><SelectValue /></SelectTrigger>
              <SelectContent>{["urgent", "high", "medium", "low"].map((p) => <SelectItem key={p} value={p}>{titleCase(p)}</SelectItem>)}</SelectContent>
            </Select>
          </div>
          <div className="space-y-1.5 sm:col-span-2">
            <Label htmlFor="desc">Description</Label>
            <Input id="desc" value={form.description} onChange={(e) => set("description")(e.target.value)} maxLength={4000} />
          </div>
          <div className="space-y-1.5 sm:col-span-2">
            <Label htmlFor="steps">Repair steps <span className="font-normal text-muted-foreground">(one per line)</span></Label>
            <Textarea id="steps" rows={4} value={form.steps} onChange={(e) => set("steps")(e.target.value)} />
          </div>
          <div className="space-y-1.5">
            <Label>Technician</Label>
            <Select value={form.technician} onValueChange={set("technician")}>
              <SelectTrigger className="w-full"><SelectValue /></SelectTrigger>
              <SelectContent>
                <SelectItem value="none">Unassigned</SelectItem>
                {(techs.data ?? []).map((t) => <SelectItem key={t.id} value={String(t.id)}>{t.full_name} · {t.shift}</SelectItem>)}
              </SelectContent>
            </Select>
          </div>
          <div className="grid grid-cols-2 gap-2">
            <div className="space-y-1.5"><Label htmlFor="when">Start</Label><Input id="when" type="datetime-local" value={form.scheduled} onChange={(e) => set("scheduled")(e.target.value)} className="h-8" /></div>
            <div className="space-y-1.5"><Label htmlFor="hours">Hours</Label><Input id="hours" type="number" min={0} value={form.hours} onChange={(e) => set("hours")(e.target.value)} className="h-8" /></div>
          </div>
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>Cancel</Button>
          <Button disabled={!form.machine_code || form.description.trim().length < 3 || create.isPending} onClick={submit}>Create</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

export function WorkOrdersView() {
  const router = useRouter();
  const role = useRole();
  const isTech = role === "technician";
  const [status, setStatus] = useState("all");
  const [mine, setMine] = useState(false);
  const [createOpen, setCreateOpen] = useState(false);
  const list = useApiQuery<{ items: WorkOrderItem[]; counts: Record<string, number> }>(
    ["work-orders", status, mine || isTech], "/work-orders", { status, mine: mine || isTech ? true : undefined },
    { refetchInterval: 8000, placeholderData: (p) => p });
  const counts = list.data?.counts ?? {};

  return (
    <>
      <PageHeader
        title="Work Orders"
        description={isTech ? "Work assigned to you." : "From AI draft through engineer approval to technician completion."}
        actions={OPERATORS.includes(role) && <Button size="sm" onClick={() => setCreateOpen(true)}><Plus /> New work order</Button>}
      />
      <div className="grid grid-cols-3 gap-3">
        <MetricTile label="Awaiting approval" value={counts.pending_approval ?? 0} />
        <MetricTile label="Scheduled" value={counts.scheduled ?? 0} />
        <MetricTile label="In progress" value={counts.in_progress ?? 0} />
      </div>
      <div className="flex flex-wrap items-center gap-3">
        <Tabs value={status} onValueChange={setStatus}>
          <TabsList>
            {[["all", "All"], ["pending_approval", "Awaiting approval"], ["scheduled", "Scheduled"], ["in_progress", "In progress"], ["completed", "Completed"]].map(([v, l]) => <TabsTrigger key={v} value={v}>{l}</TabsTrigger>)}
          </TabsList>
        </Tabs>
        {!isTech && (
          <label className="flex items-center gap-2 text-xs text-muted-foreground">
            <input type="checkbox" checked={mine} onChange={(e) => setMine(e.target.checked)} className="accent-[var(--primary)]" /> Only mine
          </label>
        )}
      </div>
      <div className="surface-panel overflow-hidden">
        {list.isPending ? <div className="p-4"><Skeleton className="h-64 w-full" /></div>
          : list.error ? <ErrorState error={list.error} onRetry={() => list.refetch()} />
          : list.data.items.length === 0 ? <EmptyState icon={ClipboardList} title="No work orders" description="Approved investigations and manually created work appear here." />
          : (
            <Table className="text-[13px]">
              <TableHeader>
                <TableRow className="hover:bg-transparent">
                  <TableHead className="pl-4">Work order</TableHead><TableHead>Machine</TableHead><TableHead>Status</TableHead>
                  <TableHead>Priority</TableHead><TableHead>Technician</TableHead><TableHead>Scheduled</TableHead>
                  <TableHead className="pr-4 text-right">Progress</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {list.data.items.map((wo) => (
                  <TableRow key={wo.id} className="cursor-pointer" onClick={() => router.push(`/work-orders/${wo.id}`)}>
                    <TableCell className="pl-4">
                      <span className="font-mono text-xs text-primary">{wo.code}</span>
                      <span className="ml-2 rounded border border-border px-1 text-[10px] uppercase text-muted-foreground">{wo.origin === "ai" ? "AI" : "Manual"}</span>
                      <span className="block max-w-80 truncate text-xs text-muted-foreground">{wo.description}</span>
                    </TableCell>
                    <TableCell><MachineLink code={wo.machine.code} /><span className="ml-2 hidden xl:inline">{wo.machine.name}</span></TableCell>
                    <TableCell><WorkOrderStatus wo={wo} /></TableCell>
                    <TableCell>{titleCase(wo.priority)}</TableCell>
                    <TableCell className="text-muted-foreground">{wo.technician?.name ?? "Unassigned"}</TableCell>
                    <TableCell className="whitespace-nowrap text-muted-foreground">{formatDateTime(wo.scheduled_for)}</TableCell>
                    <TableCell className="pr-4 text-right tabular text-muted-foreground">{wo.progress.total ? `${wo.progress.done}/${wo.progress.total}` : "–"}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
      </div>
      <CreateDialog open={createOpen} onOpenChange={setCreateOpen} />
    </>
  );
}

function CompleteDialog({ wo, open, onOpenChange }: { wo: WorkOrderDetail; open: boolean; onOpenChange: (v: boolean) => void }) {
  const [outcome, setOutcome] = useState("resolved");
  const [downtime, setDowntime] = useState(String(wo.estimated_hours ?? ""));
  const [observations, setObservations] = useState("");
  const [feedback, setFeedback] = useState(wo.origin === "ai" ? "correct" : "none");
  const [useParts, setUseParts] = useState(true);
  const complete = useApiAction<Record<string, unknown>>("POST", `/work-orders/${wo.id}/complete`, { invalidate: INVALIDATE, success: "Repair recorded" });
  const submit = () => complete.mutate({
    outcome, downtime_hours: Number(downtime || 0), observations: observations.trim() || null,
    diagnosis_feedback: feedback === "none" ? null : feedback,
    parts_used: useParts ? wo.required_parts.map((p) => ({ part_number: p.part_number, quantity: p.quantity || 1 })) : [],
    replaced_components: useParts && wo.failure_category ? [wo.failure_category === "bearing_wear" ? "bearing" : wo.failure_category] : [],
  }, { onSuccess: () => onOpenChange(false) });
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Record the repair</DialogTitle>
          <DialogDescription>This writes a maintenance record, draws parts from stock, resolves the alert and adds the repair to the machine&apos;s history in the knowledge base.</DialogDescription>
        </DialogHeader>
        <div className="grid gap-3 sm:grid-cols-2">
          <div className="space-y-1.5">
            <Label>Outcome</Label>
            <Select value={outcome} onValueChange={setOutcome}>
              <SelectTrigger className="w-full"><SelectValue /></SelectTrigger>
              <SelectContent><SelectItem value="resolved">Resolved</SelectItem><SelectItem value="partial">Partly resolved</SelectItem><SelectItem value="not_resolved">Not resolved</SelectItem></SelectContent>
            </Select>
          </div>
          <div className="space-y-1.5"><Label htmlFor="downtime">Downtime (hours)</Label><Input id="downtime" type="number" min={0} step="0.5" value={downtime} onChange={(e) => setDowntime(e.target.value)} className="h-8" /></div>
          {wo.origin === "ai" && (
            <div className="space-y-1.5 sm:col-span-2">
              <Label>Was the AI root cause right?</Label>
              <Select value={feedback} onValueChange={setFeedback}>
                <SelectTrigger className="w-full"><SelectValue /></SelectTrigger>
                <SelectContent><SelectItem value="correct">Yes, correct</SelectItem><SelectItem value="partly">Partly</SelectItem><SelectItem value="incorrect">No, it was something else</SelectItem><SelectItem value="none">Not sure</SelectItem></SelectContent>
              </Select>
            </div>
          )}
          <div className="space-y-1.5 sm:col-span-2"><Label htmlFor="obs">Observations</Label><Textarea id="obs" rows={3} value={observations} onChange={(e) => setObservations(e.target.value)} maxLength={4000} placeholder="What you found and did" /></div>
          {wo.required_parts.length > 0 && (
            <label className="flex items-center gap-2 text-[13px] sm:col-span-2">
              <input type="checkbox" checked={useParts} onChange={(e) => setUseParts(e.target.checked)} className="accent-[var(--primary)]" />
              Used {wo.required_parts.map((p) => `${p.quantity || 1} × ${p.part_number}`).join(", ")}
            </label>
          )}
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>Cancel</Button>
          <Button disabled={complete.isPending || downtime === ""} onClick={submit}>Complete work order</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

export function WorkOrderDetailView() {
  const { id } = useParams<{ id: string }>();
  const role = useRole();
  const wo = useApiQuery<WorkOrderDetail>(["work-orders", "detail", id], `/work-orders/${id}`);
  const start = useApiAction("POST", `/work-orders/${id}/start`, { invalidate: INVALIDATE, success: "Work started" });
  const approve = useApiAction("POST", `/work-orders/${id}/approve`, { invalidate: INVALIDATE, success: "Approved" });
  const reject = useApiAction("POST", `/work-orders/${id}/reject`, { invalidate: INVALIDATE, success: "Rejected" });
  const cancel = useApiAction("POST", `/work-orders/${id}/cancel`, { invalidate: INVALIDATE, success: "Cancelled" });
  const assign = useApiAction<{ technician_id: number | null }>("PATCH", `/work-orders/${id}`, { invalidate: INVALIDATE, success: "Technician assigned" });
  const check = useApiAction<{ index: number; done: boolean }>("PUT", `/work-orders/${id}/checklist`, { invalidate: [["work-orders", "detail", id]] });
  const [completeOpen, setCompleteOpen] = useState(false);

  if (wo.isPending) return <Skeleton className="h-96 w-full" />;
  if (wo.error) return <div className="surface-panel"><ErrorState error={wo.error} onRetry={() => wo.refetch()} /></div>;
  const w = wo.data;
  const canWork = role === "technician" ? w.assigned_to_me : FIELD.includes(role);
  const inReview = w.investigation && ["queued", "running", "awaiting_approval"].includes(w.investigation.status);
  const open = !["completed", "cancelled"].includes(w.completion_status);

  return (
    <>
      <div>
        <Link href="/work-orders" className="inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground"><ArrowLeft className="size-3" /> Work Orders</Link>
        <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-2">
          <h1 className="font-mono text-xl font-semibold tracking-tight">{w.code}</h1>
          <WorkOrderStatus wo={w} />
          <span className="rounded border border-border px-1.5 text-[11px] text-muted-foreground">{w.origin === "ai" ? "Drafted by AI" : "Manual"} · {titleCase(w.priority)} priority</span>
        </div>
        <p className="mt-1 text-sm text-muted-foreground"><MachineLink code={w.machine.code} /> <span className="ml-1">{w.machine.name} · {w.machine.equipment_label} · {w.machine.location}</span></p>
      </div>

      <div className="flex flex-wrap gap-2">
        {inReview && w.investigation && (
          <Button size="sm" asChild><Link href={`/agents/${w.investigation.id}`}>Review in investigation #{w.investigation.id} <ArrowUpRight /></Link></Button>
        )}
        {!inReview && w.approval_status === "pending_approval" && REVIEWERS.includes(role) && (
          <>
            <Button size="sm" disabled={approve.isPending} onClick={() => approve.mutate({})}><Check /> Approve</Button>
            <Button size="sm" variant="destructive" disabled={reject.isPending} onClick={() => reject.mutate({})}>Reject</Button>
          </>
        )}
        {w.approval_status === "approved" && w.completion_status === "not_started" && canWork && (
          <Button size="sm" disabled={start.isPending} onClick={() => start.mutate({})}><Play /> Start work</Button>
        )}
        {w.completion_status === "in_progress" && canWork && <Button size="sm" onClick={() => setCompleteOpen(true)}><Check /> Complete</Button>}
        {open && !inReview && OPERATORS.includes(role) && <Button size="sm" variant="outline" disabled={cancel.isPending} onClick={() => cancel.mutate({})}>Cancel work order</Button>}
      </div>

      <div className="grid gap-3 xl:grid-cols-3">
        <div className="space-y-3 xl:col-span-2">
          <Panel title="Work">
            <p className="text-[13px] leading-relaxed">{w.description}</p>
            {w.root_cause && <p className="mt-2 text-[13px]"><span className="font-medium">Root cause:</span> {w.root_cause}</p>}
          </Panel>
          <Panel title="Repair checklist" description={w.completion_status === "in_progress" ? "Tick each step as it is done" : w.completion_status === "not_started" ? "Start the work order to tick steps" : undefined}>
            {w.repair_steps.length === 0 ? <p className="text-[13px] text-muted-foreground">No steps recorded.</p> : (
              <ol className="space-y-2">
                {w.repair_steps.map((step, i) => {
                  const done = w.checklist_state[i] ?? false;
                  const editable = w.completion_status === "in_progress" && canWork;
                  return (
                    <li key={i} className="flex gap-3 text-[13px]">
                      <input type="checkbox" checked={done} disabled={!editable || check.isPending} aria-label={`Step ${i + 1}`}
                             onChange={(e) => check.mutate({ index: i, done: e.target.checked })}
                             className="mt-0.5 size-4 shrink-0 accent-[var(--primary)]" />
                      <span className={cn(done && "text-muted-foreground line-through")}><span className="mr-1.5 tabular text-muted-foreground">{i + 1}.</span>{step}</span>
                    </li>
                  );
                })}
              </ol>
            )}
          </Panel>
          {w.record && (
            <Panel title="Repair record">
              <dl className="grid grid-cols-2 gap-3 text-[13px] sm:grid-cols-4">
                <div><dt className="text-xs text-muted-foreground">Completed</dt><dd>{formatDateTime(w.record.performed_at)}</dd></div>
                <div><dt className="text-xs text-muted-foreground">Outcome</dt><dd>{titleCase(w.record.outcome)}</dd></div>
                <div><dt className="text-xs text-muted-foreground">Downtime</dt><dd className="tabular">{w.record.downtime_hours ?? "–"} h</dd></div>
                <div><dt className="text-xs text-muted-foreground">Cost</dt><dd className="tabular">{formatCurrency(w.record.cost)}</dd></div>
              </dl>
              {w.record.observations && <p className="mt-3 text-[13px]">{w.record.observations}</p>}
              {w.diagnosis_feedback && <p className="mt-2 text-xs text-muted-foreground">Technician verdict on the AI diagnosis: {titleCase(w.diagnosis_feedback)}.</p>}
            </Panel>
          )}
        </div>
        <div className="space-y-3">
          <Panel title="Schedule">
            <dl className="space-y-2 text-[13px]">
              <div><dt className="text-xs text-muted-foreground">Scheduled start</dt><dd>{formatDateTime(w.scheduled_for)}</dd></div>
              <div><dt className="text-xs text-muted-foreground">Estimated duration</dt><dd>{w.estimated_hours ?? "–"} h</dd></div>
              <div>
                <dt className="text-xs text-muted-foreground">Technician</dt>
                {open && !inReview && OPERATORS.includes(role) ? (
                  <Select value={w.technician ? String(w.technician.id) : "none"} onValueChange={(v) => assign.mutate({ technician_id: v === "none" ? null : Number(v) })}>
                    <SelectTrigger size="sm" className="mt-1 w-full"><SelectValue /></SelectTrigger>
                    <SelectContent>
                      <SelectItem value="none">Unassigned</SelectItem>
                      {w.technicians.map((t: TechnicianOption) => <SelectItem key={t.id} value={String(t.id)}>{t.name} · {t.shift}</SelectItem>)}
                    </SelectContent>
                  </Select>
                ) : <dd>{w.technician?.name ?? "Unassigned"}</dd>}
              </div>
            </dl>
          </Panel>
          <Panel title="Parts">
            <ul className="space-y-1 text-xs">{w.required_parts.length ? w.required_parts.map((p) => <li key={p.part_number}><span className="font-mono">{p.part_number}</span> × {p.quantity || 1} {p.name ?? ""}</li>) : <li className="text-muted-foreground">None</li>}</ul>
          </Panel>
          <Panel title="Safety precautions">
            <ul className="list-disc space-y-1 pl-4 text-xs">{w.safety_precautions.map((s, i) => <li key={i}>{s}</li>)}</ul>
          </Panel>
          {w.citations.length > 0 && (
            <Panel title="Sources"><ul className="space-y-1 text-xs text-muted-foreground">{w.citations.map((c, i) => <li key={`${c.role ?? ""}-${c.chunk_id}-${i}`}>{titleCase(c.role ?? "")}: {c.citation}</li>)}</ul></Panel>
          )}
          {w.history.length > 0 && (
            <Panel title="History"><ul className="space-y-1.5 text-xs">{w.history.map((h, i) => <li key={i}><span className="font-medium">{h.user}</span> {h.decision} {h.subject.replace("_", " ")} · {formatDateTime(h.at)}{h.comment ? `: “${h.comment}”` : ""}</li>)}</ul></Panel>
          )}
        </div>
      </div>
      <CompleteDialog wo={w} open={completeOpen} onOpenChange={setCompleteOpen} />
    </>
  );
}
