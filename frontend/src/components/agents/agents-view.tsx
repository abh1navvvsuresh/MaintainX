"use client";

import { Bot, Cpu, Play } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { EmptyState, ErrorState, PageHeader, Panel } from "@/components/common/states";
import { ConfidenceBar, EXECUTION_STATUS, ExecutionStatusBadge, WorkflowGraphView } from "@/components/agents/shared";
import { MachineLink, MetricTile } from "@/components/intelligence/shared";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { useApiAction, useApiQuery } from "@/hooks/use-api";
import { useRole } from "@/hooks/use-auth";
import { formatRelative, titleCase } from "@/lib/format";
import type { AgentStatus, ExecutionSummary, WorkflowGraph } from "@/types/ops";

const OPERATORS = ["administrator", "operations_manager", "maintenance_engineer"];

function duration(seconds: number) {
  return seconds < 60 ? `${Math.round(seconds)} s` : seconds < 3600 ? `${Math.round(seconds / 60)} min` : `${(seconds / 3600).toFixed(1)} h`;
}

export function ExecutionsTable({ rows, compact = false }: { rows: ExecutionSummary[]; compact?: boolean }) {
  const router = useRouter();
  return (
    <Table className="text-[13px]">
      <TableHeader>
        <TableRow className="hover:bg-transparent">
          <TableHead className="pl-4">Run</TableHead>
          <TableHead>Machine</TableHead>
          <TableHead>Status</TableHead>
          {!compact && <TableHead>Stage</TableHead>}
          <TableHead>Top hypothesis</TableHead>
          <TableHead>Confidence</TableHead>
          {!compact && <TableHead>Work order</TableHead>}
          {!compact && <TableHead className="text-right">Duration</TableHead>}
          <TableHead className="pr-4 text-right">Started</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {rows.map((r) => (
          <TableRow key={r.id} className="cursor-pointer" onClick={() => router.push(`/agents/${r.id}`)}>
            <TableCell className="pl-4">
              <Link href={`/agents/${r.id}`} onClick={(e) => e.stopPropagation()} className="font-mono text-xs text-primary hover:underline">#{r.id}</Link>
              <span className="ml-2 text-[11px] text-muted-foreground">{titleCase(r.trigger)}</span>
            </TableCell>
            <TableCell>{r.machine ? <><MachineLink code={r.machine.code} /><span className="ml-2 hidden xl:inline">{r.machine.name}</span></> : "–"}</TableCell>
            <TableCell><ExecutionStatusBadge status={r.status} /></TableCell>
            {!compact && <TableCell className="text-muted-foreground">{titleCase(r.current_stage ?? "–")}</TableCell>}
            <TableCell className="max-w-64">
              <span className="block truncate">{r.top_hypothesis ?? "–"}</span>
              {r.fault_code && <span className="font-mono text-[11px] text-muted-foreground">{r.fault_code}{r.low_confidence ? " · low confidence" : ""}</span>}
            </TableCell>
            <TableCell><ConfidenceBar value={r.confidence} /></TableCell>
            {!compact && <TableCell className="font-mono text-xs">{r.work_order?.code ?? "–"}</TableCell>}
            {!compact && <TableCell className="text-right tabular text-muted-foreground">{duration(r.duration_seconds)}</TableCell>}
            <TableCell className="pr-4 text-right text-muted-foreground">{formatRelative(r.started_at)}</TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}

function StartDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (v: boolean) => void }) {
  const router = useRouter();
  const [code, setCode] = useState("");
  const machines = useApiQuery<{ items: { code: string; name: string; equipment_type: string }[] }>(
    ["machines", "all"], "/machines", { page_size: 100 }, { enabled: open });
  const start = useApiAction<{ machine_code: string }, { execution_id: number }>("POST", "/agents/executions", {
    invalidate: [["agents"]], success: (r) => `Investigation #${r.execution_id} started`,
  });
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Start an investigation</DialogTitle>
          <DialogDescription>The agents analyse the machine&apos;s telemetry and manuals, draft a work order and wait for an engineer&apos;s approval.</DialogDescription>
        </DialogHeader>
        <Select value={code} onValueChange={setCode}>
          <SelectTrigger className="w-full"><SelectValue placeholder="Select a machine" /></SelectTrigger>
          <SelectContent>
            {(machines.data?.items ?? []).filter((m) => m.equipment_type !== "turbofan_engine").map((m) => (
              <SelectItem key={m.code} value={m.code}>{m.code} · {m.name}</SelectItem>
            ))}
          </SelectContent>
        </Select>
        <p className="text-xs text-muted-foreground">Turbofans replay benchmark data and have no manuals in the knowledge base, so they are not listed.</p>
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>Cancel</Button>
          <Button disabled={!code || start.isPending} onClick={() => start.mutate({ machine_code: code }, { onSuccess: (r) => router.push(`/agents/${r.execution_id}`) })}>Start</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

export function AgentsView() {
  const role = useRole();
  const [filter, setFilter] = useState("all");
  const [startOpen, setStartOpen] = useState(false);
  const status = useApiQuery<AgentStatus>(["agents", "status"], "/agents/status", undefined, { refetchInterval: 5000 });
  const graph = useApiQuery<WorkflowGraph>(["agents", "graph"], "/agents/graph", undefined, { staleTime: Infinity });
  const runs = useApiQuery<ExecutionSummary[]>(["agents", "executions", filter], "/agents/executions",
    { status: filter === "all" ? undefined : filter }, { refetchInterval: 3000, placeholderData: (p) => p });
  const kb = useApiQuery<{ effective_mode: string; chunks_indexed: number }>(["knowledge", "status"], "/knowledge/status");

  const counts = status.data?.counts ?? {};
  const stageCounts: Record<string, number> = {};
  for (const r of runs.data ?? []) {
    if (["queued", "running", "awaiting_approval"].includes(r.status) && r.current_stage) stageCounts[r.current_stage] = (stageCounts[r.current_stage] ?? 0) + 1;
  }
  const provider = status.data?.provider;

  return (
    <>
      <PageHeader
        title="Agent Control Center"
        description="LangGraph investigations: triage, diagnosis, telemetry analysis, planning, critique and scheduling, each paused for an engineer's approval."
        actions={OPERATORS.includes(role) && <Button size="sm" onClick={() => setStartOpen(true)}><Play /> Start investigation</Button>}
      />
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
        <MetricTile label="Language model" value={provider ? (provider.available ? "Claude" : "Demo mode") : "–"} hint={provider?.available ? provider.model : "Templated wording; no model calls"} />
        <MetricTile label="Running" value={(counts.running ?? 0) + (counts.queued ?? 0)} />
        <MetricTile label="Awaiting approval" value={counts.awaiting_approval ?? 0} hint="Needs an engineer" />
        <MetricTile label="Approved" value={counts.completed ?? 0} hint={`${counts.rejected ?? 0} rejected · ${counts.failed ?? 0} failed`} />
        <MetricTile label="Knowledge search" value={kb.data ? titleCase(kb.data.effective_mode.replace("_rerank", " + rerank")) : "–"} hint={kb.data ? `${kb.data.chunks_indexed} passages` : undefined} />
      </div>
      <Panel title="Workflow" description={`Numbers show active runs at each stage. Auto-start for ${(status.data?.auto_trigger_severities ?? []).join(" and ") || "–"} alerts.`}>
        {graph.data ? <WorkflowGraphView graph={graph.data} counts={stageCounts} /> : <Skeleton className="h-48 w-full" />}
      </Panel>
      <Panel
        title="Investigations"
        action={
          <Tabs value={filter} onValueChange={setFilter}>
            <TabsList className="h-7">
              <TabsTrigger value="all" className="px-2 text-xs">All</TabsTrigger>
              <TabsTrigger value="active" className="px-2 text-xs">Active</TabsTrigger>
              <TabsTrigger value="awaiting_approval" className="px-2 text-xs">{EXECUTION_STATUS.awaiting_approval.label}</TabsTrigger>
              <TabsTrigger value="completed" className="px-2 text-xs">Approved</TabsTrigger>
            </TabsList>
          </Tabs>
        }
        bodyClassName="p-0"
      >
        {runs.isPending ? <div className="p-4"><Skeleton className="h-48 w-full" /></div>
          : runs.error ? <ErrorState error={runs.error} onRetry={() => runs.refetch()} />
          : runs.data.length === 0 ? <EmptyState icon={Bot} title="No investigations yet" description="They start automatically for high and critical alerts, or from an alert, the copilot or the button above." />
          : <ExecutionsTable rows={runs.data} />}
      </Panel>
      {!provider?.available && (
        <p className="flex items-start gap-2 text-xs text-muted-foreground">
          <Cpu className="mt-0.5 size-3.5 shrink-0" />
          Demo mode: every finding, score, citation and schedule comes from real data and retrieval; only the narrative sentences are templated.
          Set LLM_PROVIDER=anthropic with Anthropic credentials to have Claude write them (billed per request).
        </p>
      )}
      <StartDialog open={startOpen} onOpenChange={setStartOpen} />
    </>
  );
}

export function DiagnosisView() {
  const runs = useApiQuery<ExecutionSummary[]>(["agents", "executions", "all"], "/agents/executions", undefined, { refetchInterval: 5000 });
  const rows = (runs.data ?? []).filter((r) => r.top_hypothesis);
  const confident = rows.filter((r) => !r.low_confidence);
  return (
    <>
      <PageHeader title="Fault Diagnosis" description="Root-cause hypotheses from each investigation, ranked by telemetry evidence and the manual sections that support them." />
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <MetricTile label="Diagnoses" value={rows.length} />
        <MetricTile label="Passed the critic" value={confident.length} hint={`${rows.length - confident.length} sent to engineers as low confidence`} />
        <MetricTile label="Awaiting approval" value={rows.filter((r) => r.status === "awaiting_approval").length} />
        <MetricTile label="Mean confidence" value={rows.length ? `${Math.round((rows.reduce((s, r) => s + (r.confidence ?? 0), 0) / rows.length) * 100)}%` : "–"} />
      </div>
      <Panel title="Diagnoses" description="Open one to see the evidence, the critic's checks and the proposed work order" bodyClassName="p-0">
        {runs.isPending ? <div className="p-4"><Skeleton className="h-48 w-full" /></div>
          : runs.error ? <ErrorState error={runs.error} onRetry={() => runs.refetch()} />
          : rows.length === 0 ? <EmptyState icon={Bot} title="No diagnoses yet" description="Diagnoses are produced by investigations in the Agent Control Center." />
          : <ExecutionsTable rows={rows} compact />}
      </Panel>
    </>
  );
}
