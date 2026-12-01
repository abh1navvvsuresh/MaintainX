"use client";

import { ArrowLeft, Bot, CircleAlert, CircleCheck, Database, FileSearch, Gavel, ListChecks, Wrench } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";

import { EmptyState, ErrorState, Panel } from "@/components/common/states";
import { ConfidenceBar, ExecutionStatusBadge, SeverityBadge, WorkflowGraphView } from "@/components/agents/shared";
import { MachineLink } from "@/components/intelligence/shared";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Textarea } from "@/components/ui/textarea";
import { useApiAction, useApiQuery } from "@/hooks/use-api";
import { useRole } from "@/hooks/use-auth";
import { formatDateTime, titleCase } from "@/lib/format";
import { cn } from "@/lib/utils";
import type { AgentMessageItem, ExecutionDetail, WorkflowGraph } from "@/types/ops";

const KIND_ICON = { message: Bot, tool_call: Database, retrieval: FileSearch, decision: Gavel, error: CircleAlert };
const REVIEWERS = ["administrator", "maintenance_engineer"];

function toLocalInput(iso: string | null | undefined) {
  if (!iso) return "";
  const d = new Date(iso);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

function MessagePayload({ message }: { message: AgentMessageItem }) {
  const payload = message.payload ?? {};
  if (message.kind === "retrieval" && Array.isArray(payload.results)) {
    return (
      <ol className="mt-2 space-y-1">
        {(payload.results as { chunk_id: number; citation: string; scores: Record<string, number | null> }[]).map((r, i) => (
          <li key={r.chunk_id} className="flex gap-2 text-xs">
            <span className="w-4 shrink-0 text-right tabular text-muted-foreground">{i + 1}.</span>
            <span className="min-w-0 flex-1 truncate">{r.citation}</span>
            {r.scores.rerank != null && <span className="shrink-0 tabular text-muted-foreground">{Number(r.scores.rerank).toFixed(2)}</span>}
          </li>
        ))}
      </ol>
    );
  }
  if (Array.isArray(payload.checks)) {
    return (
      <ul className="mt-2 space-y-1">
        {(payload.checks as { check: string; passed: boolean; blocking: boolean; detail: string }[]).map((c) => (
          <li key={c.check} className="flex gap-2 text-xs">
            {c.passed ? <CircleCheck className="mt-0.5 size-3.5 shrink-0 text-status-healthy" /> : <CircleAlert className={cn("mt-0.5 size-3.5 shrink-0", c.blocking ? "text-status-critical" : "text-status-warning")} />}
            <span><span className="font-medium">{c.check}</span> <span className="text-muted-foreground">{c.detail}</span></span>
          </li>
        ))}
      </ul>
    );
  }
  return null;
}

function ReviewPanel({ run }: { run: ExecutionDetail }) {
  const wo = run.work_order!;
  const [priority, setPriority] = useState(wo.priority);
  const [scheduled, setScheduled] = useState(toLocalInput(wo.scheduled_for));
  const [technician, setTechnician] = useState(wo.technician ? String(wo.technician.id) : "none");
  const [comment, setComment] = useState("");
  const review = useApiAction<{ decision: string; comment: string | null; edits?: Record<string, unknown> }>(
    "POST", `/agents/executions/${run.id}/review`,
    { invalidate: [["agents"], ["alerts"], ["work-orders"]], success: "Decision recorded; the workflow is resuming" });

  const approve = () => {
    const edits: Record<string, unknown> = {};
    if (priority !== wo.priority) edits.priority = priority;
    if (scheduled && scheduled !== toLocalInput(wo.scheduled_for)) edits.scheduled_for = new Date(scheduled).toISOString();
    const techId = technician === "none" ? null : Number(technician);
    if (techId !== (wo.technician?.id ?? null)) edits.technician_id = techId;
    review.mutate({ decision: "approve", comment: comment.trim() || null, edits });
  };

  return (
    <Panel title="Engineer review" description="Nothing is executed until you approve. Edits apply to the work order on approval.">
      <div className="grid gap-3 sm:grid-cols-3">
        <div className="space-y-1.5">
          <Label>Priority</Label>
          <Select value={priority} onValueChange={setPriority}>
            <SelectTrigger className="w-full"><SelectValue /></SelectTrigger>
            <SelectContent>{["urgent", "high", "medium", "low"].map((p) => <SelectItem key={p} value={p}>{titleCase(p)}</SelectItem>)}</SelectContent>
          </Select>
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="when">Scheduled start</Label>
          <Input id="when" type="datetime-local" value={scheduled} onChange={(e) => setScheduled(e.target.value)} className="h-8" />
        </div>
        <div className="space-y-1.5">
          <Label>Technician</Label>
          <Select value={technician} onValueChange={setTechnician}>
            <SelectTrigger className="w-full"><SelectValue /></SelectTrigger>
            <SelectContent>
              <SelectItem value="none">Unassigned</SelectItem>
              {run.technicians.map((t) => <SelectItem key={t.id} value={String(t.id)}>{t.name} · {t.shift}{t.available ? "" : " (unavailable)"}</SelectItem>)}
            </SelectContent>
          </Select>
        </div>
      </div>
      <div className="mt-3 space-y-1.5">
        <Label htmlFor="comment">Comment {""}<span className="font-normal text-muted-foreground">(required to request another diagnosis)</span></Label>
        <Textarea id="comment" rows={2} value={comment} onChange={(e) => setComment(e.target.value)} maxLength={1000}
                  placeholder="For a new diagnosis, say what to rule out or check, e.g. “not a pressure problem, check the drive”" />
      </div>
      <div className="mt-3 flex flex-wrap gap-2">
        <Button disabled={review.isPending} onClick={approve}><CircleCheck /> Approve diagnosis, work order and schedule</Button>
        <Button variant="outline" disabled={review.isPending || !comment.trim()} onClick={() => review.mutate({ decision: "revise", comment: comment.trim() })}>Request another diagnosis</Button>
        <Button variant="destructive" disabled={review.isPending} onClick={() => review.mutate({ decision: "reject", comment: comment.trim() || null })}>Reject</Button>
      </div>
    </Panel>
  );
}

export function InvestigationView() {
  const { id } = useParams<{ id: string }>();
  const role = useRole();
  const run = useApiQuery<ExecutionDetail>(["agents", "execution", id], `/agents/executions/${id}`, undefined, {
    refetchInterval: (query) => (["queued", "running"].includes(query.state.data?.status ?? "running") ? 1500 : 8000),
  });
  const graph = useApiQuery<WorkflowGraph>(["agents", "graph"], "/agents/graph", undefined, { staleTime: Infinity });

  if (run.isPending) return <Skeleton className="h-96 w-full" />;
  if (run.error) return <div className="surface-panel"><ErrorState error={run.error} onRetry={() => run.refetch()} /></div>;
  const r = run.data;
  const d = r.diagnosis;
  const visited = [...new Set(r.messages.map((m) => m.agent))];
  const canReview = r.status === "awaiting_approval" && REVIEWERS.includes(role) && r.work_order;

  return (
    <>
      <div>
        <Link href="/agents" className="inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground"><ArrowLeft className="size-3" /> Agent Control Center</Link>
        <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-2">
          <h1 className="text-xl font-semibold tracking-tight">Investigation #{r.id}</h1>
          <ExecutionStatusBadge status={r.status} />
          {d.triage && <SeverityBadge severity={d.triage.severity} />}
          {r.low_confidence && <span className="rounded border border-status-warning/40 px-1.5 text-[11px] text-status-warning">Low confidence</span>}
        </div>
        <p className="mt-1 text-sm text-muted-foreground">
          {r.machine && <><MachineLink code={r.machine.code} /> <span className="ml-1">{r.machine.name} · {r.machine.equipment_label}</span></>}
          {" · "}{titleCase(r.trigger)} trigger · {r.llm_mode === "demo" ? "demo mode (templated wording)" : r.llm_mode}
          {r.alert_id && <> · <Link href="/alerts" className="text-primary hover:underline">alert #{r.alert_id}</Link></>}
        </p>
      </div>

      {r.status === "failed" && <div className="surface-panel border-status-critical/40 p-4 text-[13px] text-status-critical">{r.error}</div>}

      <Panel title="Workflow" description={r.current_stage ? `Current stage: ${titleCase(r.current_stage)}` : undefined}>
        {graph.data ? <WorkflowGraphView graph={graph.data} active={["completed", "rejected", "failed"].includes(r.status) ? null : r.current_stage} visited={visited} /> : <Skeleton className="h-40" />}
      </Panel>

      {canReview && <ReviewPanel key={r.work_order!.id + r.revisions} run={r} />}

      <div className="grid gap-3 xl:grid-cols-5">
        <div className="space-y-3 xl:col-span-3">
          {d.narrative && (
            <Panel title="Diagnosis" description={d.narrative.mode === "template" ? "Wording templated from the evidence (demo mode)" : `Written by ${d.narrative.mode}`}>
              <p className="text-[13px] leading-relaxed">{d.narrative.summary}</p>
              <p className="mt-2 text-[13px]"><span className="font-medium">Root cause:</span> {d.narrative.root_cause}</p>
              {d.narrative.reasoning?.length > 0 && <ul className="mt-2 list-disc space-y-1 pl-5 text-xs text-muted-foreground">{d.narrative.reasoning.map((x, i) => <li key={i}>{x}</li>)}</ul>}
            </Panel>
          )}
          {d.hypotheses && (
            <Panel title="Hypotheses" description="Confidence = 65% telemetry pattern match + 35% knowledge-base ranking" bodyClassName="p-0">
              <table className="w-full text-[13px]">
                <thead><tr className="border-b border-border text-left text-xs text-muted-foreground">
                  <th className="px-4 py-2 font-medium">Fault mode</th><th className="px-2 py-2 font-medium">Code</th>
                  <th className="px-2 py-2 text-right font-medium">Telemetry</th><th className="px-2 py-2 text-right font-medium">Search rank</th>
                  <th className="px-4 py-2 font-medium">Confidence</th></tr></thead>
                <tbody className="divide-y divide-border">
                  {d.hypotheses.map((h) => (
                    <tr key={h.key}>
                      <td className="px-4 py-2"><span className="block">{h.title}</span>{h.note && <span className="text-[11px] text-status-warning">{h.note}</span>}</td>
                      <td className="px-2 py-2 font-mono text-xs text-muted-foreground">{h.fault_code}</td>
                      <td className="px-2 py-2 text-right tabular">{h.data_score == null ? "–" : h.data_score.toFixed(2)}</td>
                      <td className="px-2 py-2 text-right tabular text-muted-foreground">{h.retrieval_rank ?? "–"}</td>
                      <td className="px-4 py-2"><ConfidenceBar value={h.confidence} /></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </Panel>
          )}
          {r.work_order && (
            <Panel title={`Proposed work order ${r.work_order.code}`} description={`${titleCase(r.work_order.approval_status)} · ${titleCase(r.work_order.priority)} priority · ${r.work_order.estimated_hours ?? "?"} h`}
                   action={<Link href={`/work-orders/${r.work_order.id}`} className="text-xs text-primary hover:underline">Open</Link>}>
              <p className="flex items-center gap-1.5 text-xs font-medium"><ListChecks className="size-3.5" /> Repair steps</p>
              <ol className="mt-1.5 list-decimal space-y-1 pl-5 text-[13px]">{r.work_order.repair_steps.map((s, i) => <li key={i}>{s}</li>)}</ol>
              <div className="mt-4 grid gap-4 sm:grid-cols-2">
                <div>
                  <p className="flex items-center gap-1.5 text-xs font-medium"><Wrench className="size-3.5" /> Parts</p>
                  <ul className="mt-1.5 space-y-1 text-xs">
                    {r.work_order.required_parts.length ? r.work_order.required_parts.map((p) => (
                      <li key={p.part_number}><span className="font-mono">{p.part_number}</span> {p.name} <span className={p.in_stock ? "text-status-healthy" : "text-status-critical"}>· {p.in_stock ? "in stock" : "not in stock"}</span></li>
                    )) : <li className="text-muted-foreground">None</li>}
                  </ul>
                </div>
                <div>
                  <p className="text-xs font-medium">Safety precautions</p>
                  <ul className="mt-1.5 list-disc space-y-1 pl-4 text-xs text-muted-foreground">{r.work_order.safety_precautions.map((s, i) => <li key={i}>{s}</li>)}</ul>
                </div>
              </div>
              <div className="mt-4 border-t border-border pt-3">
                <p className="text-xs font-medium">Sources</p>
                <ul className="mt-1.5 space-y-1 text-xs text-muted-foreground">{r.work_order.citations.map((c, i) => <li key={`${c.role ?? ""}-${c.chunk_id}-${i}`}>{titleCase(c.role ?? "")}: {c.citation}</li>)}</ul>
              </div>
            </Panel>
          )}
        </div>

        <div className="space-y-3 xl:col-span-2">
          {d.schedule && (
            <Panel title="Proposed schedule">
              <dl className="grid grid-cols-2 gap-3 text-[13px]">
                <div><dt className="text-xs text-muted-foreground">Start</dt><dd>{formatDateTime(d.schedule.start)}</dd></div>
                <div><dt className="text-xs text-muted-foreground">Target finish</dt><dd className={d.schedule.at_risk ? "text-status-critical" : ""}>{formatDateTime(d.schedule.deadline)}</dd></div>
                <div className="col-span-2"><dt className="text-xs text-muted-foreground">Technician</dt><dd>{d.schedule.technician?.name ?? "Unassigned"}</dd></div>
              </dl>
              <ul className="mt-3 list-disc space-y-1 pl-4 text-xs text-muted-foreground">{d.schedule.notes.map((n, i) => <li key={i}>{n}</li>)}</ul>
            </Panel>
          )}
          {d.critique && (
            <Panel title="Critic" description={d.critique.passed ? "All blocking checks passed" : d.critique.low_confidence ? "Sent to the engineer as low confidence" : "Sent back for revision"}>
              <ul className="space-y-1.5">
                {d.critique.checks.map((c) => (
                  <li key={c.check} className="flex gap-2 text-xs">
                    {c.passed ? <CircleCheck className="mt-0.5 size-3.5 shrink-0 text-status-healthy" /> : <CircleAlert className={cn("mt-0.5 size-3.5 shrink-0", c.blocking ? "text-status-critical" : "text-status-warning")} />}
                    <span><span className="font-medium">{c.check}.</span> <span className="text-muted-foreground">{c.detail}</span></span>
                  </li>
                ))}
              </ul>
            </Panel>
          )}
          {d.signature?.sensors && (
            <Panel title="Telemetry analysis" description={`${d.signature.readings} operating readings, load-compensated`}>
              <table className="w-full text-xs">
                <thead><tr className="text-left text-muted-foreground"><th className="pb-1 font-medium">Sensor</th><th className="pb-1 text-right font-medium">Earlier</th><th className="pb-1 text-right font-medium">Recent</th><th className="pb-1 text-right font-medium">Step-like</th></tr></thead>
                <tbody>
                  {Object.entries(d.signature.sensors).map(([k, s]) => (
                    <tr key={k}><td className="py-0.5">{titleCase(k.split("_")[0])}</td><td className="text-right tabular text-muted-foreground">{s.baseline_sigma.toFixed(1)}σ</td>
                      <td className={cn("text-right tabular", Math.abs(s.recent_sigma) >= 3 && "font-semibold text-status-warning")}>{s.recent_sigma.toFixed(1)}σ</td>
                      <td className="text-right tabular text-muted-foreground">{s.suddenness.toFixed(2)}</td></tr>
                  ))}
                </tbody>
              </table>
            </Panel>
          )}
          {r.approvals.length > 0 && (
            <Panel title="Decisions">
              <ul className="space-y-1.5 text-xs">{r.approvals.map((a, i) => <li key={i}><span className="font-medium">{a.user}</span> {a.decision} {a.subject.replace("_", " ")} · {formatDateTime(a.created_at)}{a.comment ? `: “${a.comment}”` : ""}</li>)}</ul>
            </Panel>
          )}
        </div>
      </div>

      <Panel title="Agent timeline" description="Every step, tool call and retrieval, in order" bodyClassName="p-0">
        {r.messages.length === 0 ? <EmptyState icon={Bot} title="Waiting to start" /> : (
          <ol className="divide-y divide-border">
            {r.messages.map((m) => {
              const Icon = KIND_ICON[m.kind] ?? Bot;
              return (
                <li key={m.id} className="flex gap-3 px-4 py-3">
                  <span className={cn("mt-0.5 flex size-6 shrink-0 items-center justify-center rounded-md border", m.kind === "error" ? "border-status-critical/40 text-status-critical" : "border-border text-primary")}>
                    <Icon className="size-3.5" />
                  </span>
                  <div className="min-w-0 flex-1">
                    <p className="flex flex-wrap items-baseline gap-x-2 text-xs">
                      <span className="font-medium">{m.agent_label}</span>
                      <span className="text-muted-foreground">{titleCase(m.kind)}</span>
                      <span className="text-muted-foreground">{formatDateTime(m.created_at)}{m.duration_ms != null ? ` · ${m.duration_ms} ms` : ""}</span>
                    </p>
                    <p className="mt-1 text-[13px] leading-relaxed">{m.content}</p>
                    <MessagePayload message={m} />
                  </div>
                </li>
              );
            })}
          </ol>
        )}
      </Panel>
    </>
  );
}
