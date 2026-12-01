"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Activity, Pause, Play, RotateCcw, TriangleAlert, Wifi, WifiOff, Zap } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { toast } from "sonner";

import { EmptyState, ErrorState, PageHeader, Panel } from "@/components/common/states";
import { SourceBadge, statusMeta } from "@/components/common/status";
import { TimeSeriesChart } from "@/components/charts/time-series-chart";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { useRole } from "@/hooks/use-auth";
import { type LivePoint, useTelemetrySocket } from "@/hooks/use-telemetry-socket";
import { api } from "@/lib/api";
import { formatNumber, formatTime } from "@/lib/format";
import { cn } from "@/lib/utils";
import type { SimulatorMachine, SimulatorStatus } from "@/types/api";

const CHANNELS = [
  { key: "temperature_c", label: "Temperature", unit: "°C", digits: 1 },
  { key: "vibration_mm_s", label: "Vibration", unit: "mm/s", digits: 2 },
  { key: "pressure_bar", label: "Pressure", unit: "bar", digits: 2 },
  { key: "speed_rpm", label: "Speed", unit: "rpm", digits: 0 },
] as const;
const SPEEDS = [
  { value: "2", label: "0.5× (2 s per reading)" },
  { value: "1", label: "1× (1 s per reading)" },
  { value: "0.5", label: "2× (0.5 s per reading)" },
  { value: "0.25", label: "4× (0.25 s per reading)" },
];
const OPERATOR_ROLES = ["administrator", "operations_manager", "maintenance_engineer"];
const SIM_KEY = ["telemetry", "simulator"] as const;

function MachineRow({ machine, latest, selected, onSelect }: { machine: SimulatorMachine; latest?: LivePoint; selected: boolean; onSelect: () => void }) {
  const meta = statusMeta(machine.status);
  return (
    <button
      onClick={onSelect}
      aria-pressed={selected}
      className={cn(
        "flex w-full items-center gap-3 border-l-2 px-3 py-2 text-left text-[13px] outline-none transition-colors hover:bg-muted/40 focus-visible:bg-muted/40",
        selected ? "border-primary bg-muted/50" : "border-transparent",
      )}
    >
      <span className="size-1.5 shrink-0 rounded-full" style={{ background: meta.color }} title={meta.label} />
      <span className="w-12 shrink-0 font-mono text-xs text-primary">{machine.code}</span>
      <span className="min-w-0 flex-1 truncate">{machine.name}</span>
      {machine.fault && <Zap className="size-3.5 shrink-0 text-status-warning" aria-label={`Fault injected: ${machine.fault.label}`} />}
      {latest?.anomaly && <TriangleAlert className="size-3.5 shrink-0 text-status-critical" aria-label="Anomalous" />}
    </button>
  );
}

function Controls({ machine, canOperate, status }: { machine: SimulatorMachine; canOperate: boolean; status: SimulatorStatus }) {
  const queryClient = useQueryClient();
  const [fault, setFault] = useState(status.faults[0].key);
  const [severity, setSeverity] = useState(0.7);
  const [load, setLoad] = useState("");
  const [offset, setOffset] = useState("0");
  const onDone = (data: SimulatorStatus) => queryClient.setQueryData(SIM_KEY, data);
  const onError = (error: Error) => toast.error(error.message);

  const inject = useMutation({ mutationFn: () => api.injectFault(machine.code, fault, severity), onSuccess: (data) => { onDone(data); toast.success(`Fault injected into ${machine.code}`); }, onError });
  const clear = useMutation({ mutationFn: () => api.clearFault(machine.code), onSuccess: onDone, onError });
  const params = useMutation({
    mutationFn: () => api.setSimulatorParams(machine.code, { load_setpoint: load === "" ? null : Number(load), temperature_offset: Number(offset) || 0 }),
    onSuccess: (data) => { onDone(data); toast.success("Operating parameters applied"); },
    onError,
  });
  const selectedFault = status.faults.find((f) => f.key === fault);
  const stopped = machine.failed || machine.status === "offline" || machine.status === "maintenance";

  return (
    <div className="space-y-5">
      <div>
        <p className="text-xs font-medium">Inject a fault</p>
        {machine.fault ? (
          <div className="mt-2 rounded-md border border-status-warning/30 bg-status-warning/[0.07] p-3 text-xs">
            <p className="font-medium text-foreground">{machine.fault.label}</p>
            <p className="mt-0.5 text-muted-foreground">
              Severity {Math.round(machine.fault.severity * 100)}% · effect at {Math.round((machine.fault.strength / machine.fault.severity) * 100)}% of full strength
            </p>
            <Button variant="outline" size="sm" className="mt-2.5" disabled={!canOperate || clear.isPending} onClick={() => clear.mutate()}>
              Clear fault
            </Button>
          </div>
        ) : (
          <div className="mt-2 space-y-3">
            <Select value={fault} onValueChange={setFault} disabled={!canOperate || stopped}>
              <SelectTrigger size="sm" className="w-full" aria-label="Fault type"><SelectValue /></SelectTrigger>
              <SelectContent>
                {status.faults.map((f) => <SelectItem key={f.key} value={f.key}>{f.label}</SelectItem>)}
              </SelectContent>
            </Select>
            <p className="text-[11px] leading-relaxed text-muted-foreground">{selectedFault?.description}</p>
            <div>
              <div className="flex justify-between text-[11px] text-muted-foreground">
                <Label htmlFor="severity" className="text-[11px] font-normal">Severity</Label>
                <span className="tabular">{Math.round(severity * 100)}%</span>
              </div>
              <input id="severity" type="range" min={0.1} max={1} step={0.05} value={severity} disabled={!canOperate || stopped} onChange={(e) => setSeverity(Number(e.target.value))} className="mt-1 w-full accent-[var(--primary)]" />
            </div>
            <Button size="sm" className="w-full" disabled={!canOperate || stopped || inject.isPending} onClick={() => inject.mutate()}>
              <Zap /> Inject fault
            </Button>
            {stopped && <p className="text-[11px] text-muted-foreground">This machine is not operating, so faults cannot be injected.</p>}
          </div>
        )}
      </div>

      <div className="border-t border-border pt-4">
        <p className="text-xs font-medium">Operating parameters</p>
        <div className="mt-2 grid grid-cols-2 gap-2">
          <div>
            <Label htmlFor="load" className="text-[11px] font-normal text-muted-foreground">Load setpoint (%)</Label>
            <Input id="load" type="number" min={0} max={110} placeholder="Auto" value={load} onChange={(e) => setLoad(e.target.value)} disabled={!canOperate} className="mt-1 h-7 text-[13px]" />
          </div>
          <div>
            <Label htmlFor="offset" className="text-[11px] font-normal text-muted-foreground">Ambient offset (°C)</Label>
            <Input id="offset" type="number" min={-30} max={60} value={offset} onChange={(e) => setOffset(e.target.value)} disabled={!canOperate} className="mt-1 h-7 text-[13px]" />
          </div>
        </div>
        <Button variant="outline" size="sm" className="mt-2 w-full" disabled={!canOperate || params.isPending} onClick={() => params.mutate()}>
          Apply
        </Button>
      </div>

      <div className="border-t border-border pt-4">
        <p className="text-xs font-medium">Simulator ground truth</p>
        <p className="mt-0.5 text-[11px] leading-relaxed text-muted-foreground">Known only because this is a simulation. A real plant never sees these.</p>
        <dl className="mt-2 grid grid-cols-2 gap-2 text-[13px]">
          <div><dt className="text-[11px] text-muted-foreground">True wear</dt><dd className="tabular font-medium">{(machine.true_wear * 100).toFixed(1)}%</dd></div>
          <div><dt className="text-[11px] text-muted-foreground">True remaining life</dt><dd className="tabular font-medium">{machine.true_rul_hours == null ? "–" : machine.true_rul_hours > 999 ? "> 999 h" : `${machine.true_rul_hours} h`}</dd></div>
        </dl>
      </div>
      {!canOperate && <p className="text-[11px] text-muted-foreground">Your role can watch the feed but not change the simulation.</p>}
    </div>
  );
}

export function LiveView() {
  const queryClient = useQueryClient();
  const role = useRole();
  const { buffers, connection, events, lastTick } = useTelemetrySocket();
  const [selectedCode, setSelectedCode] = useState<string | null>(null);

  const simulator = useQuery({
    queryKey: SIM_KEY,
    queryFn: ({ signal }) => api.simulator(signal),
    refetchInterval: (query) => (query.state.data?.running ? 2000 : 10000),
  });
  const action = useMutation({
    mutationFn: (name: "start" | "pause" | "reset") => api.simulatorAction(name),
    onSuccess: (data) => queryClient.setQueryData(SIM_KEY, data),
    onError: (error: Error) => toast.error(error.message),
  });
  const speed = useMutation({
    mutationFn: (seconds: number) => api.simulatorConfig(seconds),
    onSuccess: (data) => queryClient.setQueryData(SIM_KEY, data),
    onError: (error: Error) => toast.error(error.message),
  });

  const status = simulator.data;
  const canOperate = OPERATOR_ROLES.includes(role);
  const machine = status?.machines.find((m) => m.code === selectedCode) ?? status?.machines.find((m) => m.status === "running") ?? status?.machines[0];
  const series = machine ? (buffers.current.get(machine.code) ?? []) : [];
  const latest = series.at(-1);

  if (simulator.error && !status) {
    return (
      <>
        <PageHeader title="Live Monitoring" />
        <div className="surface-panel"><ErrorState error={simulator.error} onRetry={() => simulator.refetch()} /></div>
      </>
    );
  }

  return (
    <>
      <PageHeader
        title="Live Monitoring"
        description="Streaming sensor readings from the telemetry simulator. One reading represents ten minutes of operation."
        actions={
          <>
            <SourceBadge sources={["simulated"]} />
            <span className={cn("inline-flex items-center gap-1.5 text-xs", connection === "open" ? "text-status-healthy" : "text-muted-foreground")}>
              {connection === "open" ? <Wifi className="size-3.5" /> : <WifiOff className="size-3.5" />}
              {connection === "open" ? "Live feed connected" : connection === "connecting" ? "Connecting…" : "Feed disconnected, retrying"}
            </span>
          </>
        }
      />

      <div className="surface-panel flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-2.5">
        {status?.running ? (
          <Button size="sm" variant="secondary" disabled={!canOperate || action.isPending} onClick={() => action.mutate("pause")}><Pause /> Pause</Button>
        ) : (
          <Button size="sm" disabled={!canOperate || action.isPending || !status} onClick={() => action.mutate("start")}><Play /> Start simulation</Button>
        )}
        <Button size="sm" variant="outline" disabled={!canOperate || action.isPending || !status} onClick={() => action.mutate("reset")}><RotateCcw /> Reset</Button>
        <Select value={String(status?.tick_seconds ?? 1)} onValueChange={(value) => speed.mutate(Number(value))} disabled={!canOperate || !status}>
          <SelectTrigger size="sm" className="w-52" aria-label="Simulation speed"><SelectValue /></SelectTrigger>
          <SelectContent>
            {SPEEDS.map((s) => <SelectItem key={s.value} value={s.value}>{s.label}</SelectItem>)}
          </SelectContent>
        </Select>
        <dl className="ml-auto flex flex-wrap items-center gap-x-5 gap-y-1 text-xs text-muted-foreground">
          <div className="flex gap-1.5"><dt>State</dt><dd className={cn("font-medium", status?.running ? "text-status-healthy" : "text-foreground")}>{status ? (status.running ? "Running" : "Paused") : "–"}</dd></div>
          <div className="flex gap-1.5"><dt>Readings</dt><dd className="font-medium tabular text-foreground">{formatNumber(lastTick ?? status?.ticks)}</dd></div>
          <div className="flex gap-1.5"><dt>Stream</dt><dd className="font-medium text-foreground">{status?.bus_backend === "redis-streams" ? "Redis Streams" : status ? "In-process queue" : "–"}</dd></div>
          <div className="flex gap-1.5" title={status?.scorer_status}><dt>Detection</dt><dd className="font-medium text-foreground">{status ? (status.model_scoring ? "Rules + models" : "Rules only") : "–"}</dd></div>
        </dl>
      </div>
      {status && !status.model_scoring && (
        <p className="-mt-2 text-xs text-muted-foreground">
          Model scoring is off ({status.scorer_status}). Threshold rules still detect faults; no remaining-life estimate is shown.
        </p>
      )}

      {!status ? (
        <Skeleton className="h-96 w-full" />
      ) : (
        <div className="grid gap-3 xl:grid-cols-[15rem_minmax(0,1fr)_18rem]">
          <Panel title="Machines" description={`${status.machines.length} simulated`} bodyClassName="p-0">
            <div className="max-h-[34rem] overflow-y-auto py-1 [scrollbar-width:thin]">
              {status.machines.map((m) => (
                <MachineRow key={m.code} machine={m} latest={buffers.current.get(m.code)?.at(-1)} selected={m.code === machine?.code} onSelect={() => setSelectedCode(m.code)} />
              ))}
            </div>
          </Panel>

          <div className="min-w-0 space-y-3">
            {machine && (
              <Panel
                title={<span className="flex items-center gap-2.5"><Link href={`/machines/${machine.code}`} className="font-mono text-xs text-primary hover:underline">{machine.code}</Link>{machine.name}</span>}
                description={`${machine.equipment_label} · ${statusMeta(machine.status).label}${machine.failed ? " (failed)" : ""}`}
                action={latest?.anomaly ? <span className="inline-flex items-center gap-1 text-xs text-status-critical"><TriangleAlert className="size-3.5" /> Anomalous</span> : undefined}
              >
                {series.length < 2 ? (
                  <EmptyState icon={Activity} title={status.running ? "Waiting for readings…" : "Simulation is paused"} description={status.running ? "Charts fill in as readings arrive." : "Start the simulation to stream readings for this machine."} />
                ) : (
                  <>
                    <dl className="mb-4 grid grid-cols-3 gap-2 sm:grid-cols-6">
                      {CHANNELS.map((c) => (
                        <div key={c.key}><dt className="text-[11px] text-muted-foreground">{c.label}</dt><dd className="text-[15px] font-semibold tabular">{formatNumber(latest?.[c.key], c.digits)} <span className="text-[11px] font-normal text-muted-foreground">{c.unit}</span></dd></div>
                      ))}
                      <div><dt className="text-[11px] text-muted-foreground">Predicted RUL</dt><dd className="text-[15px] font-semibold tabular">{latest?.rul_hours == null ? "–" : `${latest.rul_hours.toFixed(0)} h`}</dd></div>
                      <div><dt className="text-[11px] text-muted-foreground">Failure risk</dt><dd className="text-[15px] font-semibold tabular">{latest?.failure_probability == null ? "–" : `${Math.round(latest.failure_probability * 100)}%`}</dd></div>
                    </dl>
                    <div className="grid gap-x-6 gap-y-4 md:grid-cols-2">
                      {CHANNELS.map((c) => (
                        <div key={c.key}>
                          <p className="mb-1 text-xs text-muted-foreground">{c.label} <span className="text-muted-foreground/60">({c.unit})</span></p>
                          <TimeSeriesChart height={140} label={c.label} unit={c.unit} digits={c.digits} seconds data={series.map((p) => ({ ts: p.ts, value: p.stopped ? null : p[c.key] }))} />
                        </div>
                      ))}
                    </div>
                  </>
                )}
              </Panel>
            )}
            <Panel title="Live events" description="Alerts raised while this page is open" bodyClassName="p-0">
              {events.length === 0 ? (
                <EmptyState icon={TriangleAlert} className="py-5" title="No alerts yet" description="Inject a fault to see detection raise an alert within a few readings." />
              ) : (
                <ul className="max-h-56 divide-y divide-border overflow-y-auto">
                  {events.map((event) => (
                    <li key={event.id} className="flex items-start gap-3 px-4 py-2 text-[13px]">
                      <span className={cn("mt-1.5 size-1.5 shrink-0 rounded-full", event.severity === "critical" ? "bg-status-critical" : event.severity === "high" ? "bg-status-warning" : "bg-status-info")} />
                      <span className="min-w-0 flex-1">
                        <span className="block">{event.title} <span className="ml-1 text-[11px] uppercase tracking-wide text-muted-foreground">{event.severity}</span></span>
                        <span className="block text-xs text-muted-foreground">{event.description}</span>
                      </span>
                      <span className="shrink-0 text-xs tabular text-muted-foreground">{formatTime(new Date(event.ts).toISOString())}</span>
                    </li>
                  ))}
                </ul>
              )}
            </Panel>
          </div>

          <Panel title="Controls" description={machine ? `Applies to ${machine.code}` : undefined}>
            {machine && <Controls key={machine.code} machine={machine} canOperate={canOperate} status={status} />}
          </Panel>
        </div>
      )}
    </>
  );
}
