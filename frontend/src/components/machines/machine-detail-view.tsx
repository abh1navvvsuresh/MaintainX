"use client";

import { useQuery } from "@tanstack/react-query";
import { ArrowLeft, Brain, Gauge, History, Thermometer, Waves, Wind, Zap } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";

import { EmptyState, ErrorState, Panel } from "@/components/common/states";
import { CriticalityBadge, SourceBadge, StatusBadge } from "@/components/common/status";
import { TimeSeriesChart } from "@/components/charts/time-series-chart";
import { MachineActivity } from "@/components/agents/activity";
import { ShapBars } from "@/components/intelligence/shared";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { api, ApiError } from "@/lib/api";
import { formatCurrency, formatDate, formatNumber, formatRelative, titleCase } from "@/lib/format";
import type { SensorSnapshot } from "@/types/api";

const SENSORS = [
  { key: "temperature_c", label: "Temperature", unit: "°C", digits: 1, icon: Thermometer },
  { key: "vibration_mm_s", label: "Vibration", unit: "mm/s", digits: 2, icon: Waves },
  { key: "pressure_bar", label: "Pressure", unit: "bar", digits: 2, icon: Gauge },
  { key: "speed_rpm", label: "Speed", unit: "rpm", digits: 0, icon: Wind },
  { key: "load_pct", label: "Load", unit: "%", digits: 1, icon: Zap },
] as const satisfies readonly { key: keyof SensorSnapshot; [k: string]: unknown }[];

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div>
      <dt className="text-xs text-muted-foreground">{label}</dt>
      <dd className="mt-0.5 text-[13px]">{children}</dd>
    </div>
  );
}

export function MachineDetailView() {
  const { code } = useParams<{ code: string }>();
  const [hours, setHours] = useState("24");

  const machine = useQuery({
    queryKey: ["machines", "detail", code],
    queryFn: ({ signal }) => api.machine(code, signal),
  });
  const telemetry = useQuery({
    queryKey: ["machines", "telemetry", code, Number(hours)],
    queryFn: ({ signal }) => api.machineTelemetry(code, Number(hours), signal),
    placeholderData: (previous) => previous,
    enabled: machine.isSuccess,
  });

  const predictions = useQuery({
    queryKey: ["ml", "predictions", code, 400],
    queryFn: ({ signal }) => api.machinePredictions(code, 400, signal),
    enabled: machine.isSuccess && !!machine.data.prediction,
  });
  const anomalies = useQuery({
    queryKey: ["ml", "anomalies", 30, code],
    queryFn: ({ signal }) => api.anomalies({ days: 30, machine: code }, signal),
    enabled: machine.isSuccess,
  });

  if (machine.isPending) {
    return (
      <div className="space-y-4">
        <Skeleton className="h-16 w-full" />
        <Skeleton className="h-64 w-full" />
      </div>
    );
  }
  if (machine.error) {
    const notFound = machine.error instanceof ApiError && machine.error.status === 404;
    return (
      <div className="surface-panel">
        {notFound ? (
          <EmptyState icon={History} title="Machine not found" description={`No machine with ID "${code}" exists in this organization.`} action={<Link href="/fleet" className="text-sm text-primary hover:underline">Back to fleet</Link>} />
        ) : (
          <ErrorState error={machine.error} onRetry={() => machine.refetch()} />
        )}
      </div>
    );
  }

  const m = machine.data;
  const reading = m.latest_reading;
  const points = telemetry.data?.points ?? [];
  // Only show channels this machine actually reports (benchmark engines have no vibration or load).
  const measured = SENSORS.filter((sensor) => reading?.[sensor.key] != null || points.some((point) => point[sensor.key] != null));

  return (
    <>
      <div>
        <Link href="/fleet" className="inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground">
          <ArrowLeft className="size-3" /> Fleet Overview
        </Link>
        <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-2">
          <h1 className="text-xl font-semibold tracking-tight">
            <span className="mr-2.5 font-mono text-base font-medium text-primary">{m.code}</span>
            {m.name}
          </h1>
          <StatusBadge status={m.status} />
          <CriticalityBadge value={m.criticality} />
        </div>
        <p className="mt-1 text-sm text-muted-foreground">
          {m.equipment_label} · {m.manufacturer} {m.model} · {m.facility.name}, {m.location}
        </p>
      </div>

      <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-5">
        {measured.map((sensor) => (
          <div key={sensor.key} className="surface-panel p-4">
            <div className="flex items-center justify-between text-xs text-muted-foreground">
              {sensor.label}
              <sensor.icon className="size-4" />
            </div>
            <p className="mt-3 text-2xl font-semibold leading-none tracking-tight tabular">
              {formatNumber(reading?.[sensor.key], sensor.digits)}
              <span className="ml-1 text-sm font-normal text-muted-foreground">{sensor.unit}</span>
            </p>
          </div>
        ))}
      </div>
      <p className="-mt-2 flex items-center gap-2 text-xs text-muted-foreground">
        Latest reading {formatRelative(reading?.ts)}
        {reading && <SourceBadge sources={[reading.source]} />}
      </p>

      <div className="grid gap-3 xl:grid-cols-3">
        <Panel
          className="xl:col-span-2"
          title="Sensor history"
          description="One chart per sensor, each on its own scale"
          action={
            <>
              {telemetry.data && <SourceBadge sources={telemetry.data.source_labels} />}
              <Tabs value={hours} onValueChange={setHours}>
                <TabsList className="h-7">
                  <TabsTrigger value="6" className="px-2 text-xs">6 h</TabsTrigger>
                  <TabsTrigger value="24" className="px-2 text-xs">24 h</TabsTrigger>
                  <TabsTrigger value="48" className="px-2 text-xs">48 h</TabsTrigger>
                </TabsList>
              </Tabs>
            </>
          }
        >
          {telemetry.isPending ? (
            <Skeleton className="h-80 w-full" />
          ) : telemetry.error ? (
            <ErrorState error={telemetry.error} onRetry={() => telemetry.refetch()} />
          ) : points.length === 0 ? (
            <EmptyState icon={Waves} title="No telemetry in this range" description="This machine has not reported any sensor readings in the selected period." />
          ) : (
            <div className="grid gap-x-6 gap-y-5 md:grid-cols-2">
              {measured.slice(0, 4).map((sensor) => (
                <div key={sensor.key}>
                  <p className="mb-1 text-xs text-muted-foreground">
                    {sensor.label} <span className="text-muted-foreground/60">({sensor.unit})</span>
                  </p>
                  <TimeSeriesChart
                    height={150}
                    label={sensor.label}
                    unit={sensor.unit}
                    digits={sensor.digits}
                    showDate={Number(hours) > 24}
                    data={points.map((point) => ({ ts: new Date(point.ts).getTime(), value: point[sensor.key] }))}
                  />
                </div>
              ))}
            </div>
          )}
        </Panel>

        <div className="space-y-3">
          <Panel title="Equipment information">
            <dl className="grid grid-cols-2 gap-x-4 gap-y-3">
              <Field label="Manufacturer">{m.manufacturer}</Field>
              <Field label="Model">{m.model}</Field>
              <Field label="Serial number"><span className="font-mono text-xs">{m.serial_number ?? "–"}</span></Field>
              <Field label="Installed">{formatDate(m.installed_on)}</Field>
              <Field label="Facility">{m.facility.name}</Field>
              <Field label="Location">{m.location}</Field>
              <Field label="Service interval">{m.maintenance_interval_days} days</Field>
              <Field label="Next service">{formatDate(m.next_maintenance_due)}</Field>
            </dl>
          </Panel>
          <Panel
            title="Prediction"
            description={m.prediction ? `${m.prediction.model_name} ${m.prediction.model_version} · scored ${formatRelative(m.prediction.ts)}` : "Remaining useful life, failure risk and SHAP drivers"}
          >
            {m.prediction ? (
              <>
                <dl className="grid grid-cols-3 gap-3">
                  <Field label="Predicted RUL"><span className="text-lg font-semibold tabular">{m.prediction.rul_hours == null ? "–" : `${Math.round(m.prediction.rul_hours)} h`}</span></Field>
                  <Field label="Failure risk"><span className="text-lg font-semibold tabular">{m.prediction.failure_probability == null ? "–" : `${Math.round(m.prediction.failure_probability * 100)}%`}</span></Field>
                  <Field label="Health"><span className="text-lg font-semibold tabular">{m.prediction.health_score == null ? "–" : Math.round(m.prediction.health_score)}</span></Field>
                </dl>
                {predictions.data?.explanation?.benchmark?.source === "simulator" && (
                  <p className="mt-2 text-[11px] leading-relaxed text-muted-foreground">
                    Model trained on simulator data. Simulator ground truth when scored: {predictions.data.explanation.benchmark.true_rul_hours} h
                    {" "}(predictions are capped at {predictions.data.explanation.benchmark.rul_cap_hours} h).
                  </p>
                )}
                {predictions.data?.explanation?.benchmark?.dataset_unit != null && (
                  <p className="mt-2 text-[11px] leading-relaxed text-muted-foreground">
                    Replays C-MAPSS test engine {predictions.data.explanation.benchmark.dataset_unit}; the benchmark&apos;s true
                    remaining life is {predictions.data.explanation.benchmark.true_rul_cycles} cycles (1 cycle = 1 h here).
                  </p>
                )}
                {predictions.data && predictions.data.points.length > 1 && (
                  <div className="mt-4">
                    <p className="mb-1 text-xs text-muted-foreground">Predicted RUL over time (h)</p>
                    <TimeSeriesChart height={120} label="Predicted RUL" unit="h" digits={0} showDate data={predictions.data.points.map((p) => ({ ts: new Date(p.ts).getTime(), value: p.rul_hours }))} />
                  </div>
                )}
                {predictions.data?.explanation && (
                  <div className="mt-4 border-t border-border pt-3">
                    <p className="mb-2 text-xs font-medium">Why this prediction (SHAP)</p>
                    <ShapBars explanation={predictions.data.explanation} compact />
                  </div>
                )}
              </>
            ) : (
              <EmptyState icon={Brain} className="py-2" title="Not scored" description="No prediction stored yet. Simulated machines are scored while the simulation runs (Live Monitoring), once the simulator models are trained." />
            )}
          </Panel>
          {anomalies.data && anomalies.data.length > 0 && (
            <Panel title="Anomalies, last 30 days" description={`${anomalies.data.length} cycles above the detector threshold`} bodyClassName="p-0">
              <ul className="max-h-56 divide-y divide-border overflow-y-auto">
                {anomalies.data.slice(0, 20).map((anomaly) => (
                  <li key={anomaly.id} className="px-4 py-2 text-xs">
                    <span className="text-muted-foreground">{formatRelative(anomaly.ts)} · score {anomaly.score.toFixed(3)}</span>
                    <span className="block">{anomaly.description}</span>
                  </li>
                ))}
              </ul>
            </Panel>
          )}
        </div>
      </div>

      <div className="grid gap-3 xl:grid-cols-3">
        <Panel title="Components" description={`${m.components.length} tracked`} bodyClassName="p-0">
          <Table className="text-[13px]">
            <TableHeader>
              <TableRow className="hover:bg-transparent">
                <TableHead className="pl-4">Component</TableHead>
                <TableHead>Part no.</TableHead>
                <TableHead className="pr-4 text-right">Rated life</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {m.components.map((component) => (
                <TableRow key={component.id}>
                  <TableCell className="pl-4">{component.name}</TableCell>
                  <TableCell className="font-mono text-xs text-muted-foreground">{component.part_number ?? "–"}</TableCell>
                  <TableCell className="pr-4 text-right tabular text-muted-foreground">
                    {component.expected_life_hours ? `${formatNumber(component.expected_life_hours)} h` : "–"}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </Panel>

        <Panel
          className="xl:col-span-2"
          title="Maintenance history"
          description={`${m.maintenance_history.length} records`}
          action={<SourceBadge sources={[...new Set(m.maintenance_history.map((r) => r.source))]} />}
          bodyClassName="p-0"
        >
          {m.maintenance_history.length === 0 ? (
            <EmptyState icon={History} title="No maintenance recorded" />
          ) : (
            <Table className="text-[13px]">
              <TableHeader>
                <TableRow className="hover:bg-transparent">
                  <TableHead className="pl-4">Date</TableHead>
                  <TableHead>Type</TableHead>
                  <TableHead>Summary</TableHead>
                  <TableHead className="text-right">Downtime</TableHead>
                  <TableHead className="pr-4 text-right">Cost</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {m.maintenance_history.map((record) => (
                  <TableRow key={record.id}>
                    <TableCell className="whitespace-nowrap pl-4 text-muted-foreground">{formatDate(record.performed_at)}</TableCell>
                    <TableCell>{titleCase(record.kind)}</TableCell>
                    <TableCell className="max-w-md whitespace-normal">{record.summary}</TableCell>
                    <TableCell className="text-right tabular">{record.downtime_hours == null ? "–" : `${record.downtime_hours} h`}</TableCell>
                    <TableCell className="pr-4 text-right tabular">{formatCurrency(record.cost)}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </Panel>
      </div>
      <MachineActivity code={m.code} />
    </>
  );
}
