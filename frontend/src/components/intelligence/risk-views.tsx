"use client";

import { useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { EmptyState, ErrorState, PageHeader, Panel } from "@/components/common/states";
import { CriticalityBadge, SourceBadge } from "@/components/common/status";
import { SegmentedBar } from "@/components/charts/bars";
import { TimeSeriesChart } from "@/components/charts/time-series-chart";
import { BenchmarkNote, MachineLink, MetricTile, NoModels, ProbabilityBar, RISK_META, RiskBadge } from "@/components/intelligence/shared";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { api } from "@/lib/api";
import { formatRelative } from "@/lib/format";
import type { MlOverview, RiskLevel, RiskRow } from "@/types/api";
import { Radar } from "lucide-react";

const REPLAY_SOURCE = ["dataset:cmapss-fd001", "simulated"];
const REPLAY_NOTE = "Turbofans replay real C-MAPSS test engines (one flight cycle = one hour). Other machines are scored by models trained on simulator data while the simulation runs.";

function useRisk() {
  const risk = useQuery({ queryKey: ["ml", "risk"], queryFn: ({ signal }) => api.risk(signal) });
  const overview = useQuery({ queryKey: ["ml", "overview"], queryFn: ({ signal }) => api.mlOverview(signal) });
  return { risk, overview };
}

function Coverage({ overview }: { overview: MlOverview }) {
  if (!overview.unscored_reason) return null;
  return (
    <BenchmarkNote>
      <strong className="font-medium text-foreground">
        {overview.machines_scored} of {overview.machines_total} machines are scored.
      </strong>{" "}
      {overview.unscored_reason}
    </BenchmarkNote>
  );
}

export function RiskTable({ rows, limit }: { rows: RiskRow[]; limit?: number }) {
  return (
    <Table className="text-[13px]">
      <TableHeader>
        <TableRow className="hover:bg-transparent">
          <TableHead className="pl-4">Machine</TableHead>
          <TableHead>Risk</TableHead>
          <TableHead>Failure probability</TableHead>
          <TableHead className="text-right">RUL</TableHead>
          <TableHead className="text-right">Health</TableHead>
          {!limit && <TableHead>Criticality</TableHead>}
          {!limit && <TableHead>Model</TableHead>}
          <TableHead className="pr-4 text-right">Scored</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {rows.slice(0, limit).map((row) => (
          <TableRow key={row.machine_code}>
            <TableCell className="pl-4">
              <MachineLink code={row.machine_code} />
              <span className="ml-2.5">{row.machine_name}</span>
            </TableCell>
            <TableCell><RiskBadge level={row.risk_level} /></TableCell>
            <TableCell><ProbabilityBar value={row.failure_probability} level={row.risk_level} /></TableCell>
            <TableCell className="text-right tabular">{row.rul_hours == null ? "–" : `${Math.round(row.rul_hours)} h`}</TableCell>
            <TableCell className="text-right tabular">{row.health_score?.toFixed(0) ?? "–"}</TableCell>
            {!limit && <TableCell><CriticalityBadge value={row.criticality} /></TableCell>}
            {!limit && <TableCell className="font-mono text-xs text-muted-foreground">{row.model_name}</TableCell>}
            <TableCell className="pr-4 text-right text-muted-foreground">{formatRelative(row.scored_at)}</TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}

export function RiskTrendChart({ height = 220 }: { height?: number }) {
  const [hours, setHours] = useState("72");
  const trend = useQuery({
    queryKey: ["ml", "risk-trend", Number(hours)],
    queryFn: ({ signal }) => api.riskTrend(Number(hours), signal),
    placeholderData: (previous) => previous,
  });
  return (
    <Panel
      title="Failure prediction trend"
      description="Mean predicted failure probability across scored machines"
      action={
        <Tabs value={hours} onValueChange={setHours}>
          <TabsList className="h-7">
            <TabsTrigger value="24" className="px-2 text-xs">24 h</TabsTrigger>
            <TabsTrigger value="72" className="px-2 text-xs">3 d</TabsTrigger>
            <TabsTrigger value="168" className="px-2 text-xs">7 d</TabsTrigger>
          </TabsList>
        </Tabs>
      }
    >
      {trend.isPending ? (
        <Skeleton className="w-full" style={{ height }} />
      ) : trend.error ? (
        <ErrorState error={trend.error} onRetry={() => trend.refetch()} />
      ) : (
        <TimeSeriesChart
          height={height}
          label="Mean failure probability"
          unit="%"
          digits={1}
          showDate={Number(hours) > 24}
          data={trend.data.points.map((p) => ({ ts: new Date(p.ts).getTime(), value: p.mean_failure_probability * 100 }))}
        />
      )}
    </Panel>
  );
}

export function FailurePredictionsView() {
  const { risk, overview } = useRisk();
  const rows = risk.data ?? [];
  return (
    <>
      <PageHeader title="Failure Predictions" description="Machines ranked by the probability of failing within 30 operating cycles." actions={rows.length > 0 && <SourceBadge sources={REPLAY_SOURCE} />} />
      {risk.isPending ? (
        <Skeleton className="h-80 w-full" />
      ) : risk.error ? (
        <div className="surface-panel"><ErrorState error={risk.error} onRetry={() => risk.refetch()} /></div>
      ) : rows.length === 0 ? (
        <div className="surface-panel"><NoModels what="Failure predictions" /></div>
      ) : (
        <>
          {overview.data && <Coverage overview={overview.data} />}
          <div className="grid gap-3 xl:grid-cols-3">
            <Panel title="Risk distribution" description="Scored machines by risk level">
              {overview.data && (
                <SegmentedBar items={overview.data.risk_counts} colorFor={(key) => RISK_META[key as RiskLevel].color} />
              )}
              <p className="mt-4 text-[11px] leading-relaxed text-muted-foreground">
                Bands by failure probability: critical ≥ 70%, high ≥ 40%, medium ≥ 15%.
              </p>
            </Panel>
            <div className="xl:col-span-2"><RiskTrendChart /></div>
          </div>
          <Panel title="Risk ranking" description={REPLAY_NOTE} bodyClassName="p-0">
            <RiskTable rows={rows} />
          </Panel>
        </>
      )}
    </>
  );
}

function RulTrajectory({ row }: { row: RiskRow }) {
  const history = useQuery({
    queryKey: ["ml", "predictions", row.machine_code, 400],
    queryFn: ({ signal }) => api.machinePredictions(row.machine_code, 400, signal),
  });
  const benchmark = history.data?.explanation?.benchmark;
  const truth = benchmark?.true_rul_cycles ?? benchmark?.true_rul_hours;
  return (
    <div className="surface-panel p-4">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <MachineLink code={row.machine_code} />
          <p className="truncate text-sm font-medium">{row.machine_name}</p>
        </div>
        <RiskBadge level={row.risk_level} />
      </div>
      <div className="mt-3 flex items-baseline gap-4">
        <p className="text-2xl font-semibold leading-none tracking-tight tabular">
          {row.rul_hours == null ? "–" : Math.round(row.rul_hours)}
          <span className="ml-1 text-sm font-normal text-muted-foreground">h left (predicted)</span>
        </p>
        {truth != null && (
          <p className="text-xs text-muted-foreground" title="Ground truth from the benchmark's RUL file or the simulator. Predictions are capped.">
            {benchmark?.source === "simulator" ? "Simulator truth" : "Benchmark truth"}: <span className="tabular text-foreground">{truth}</span>
          </p>
        )}
      </div>
      <div className="mt-3">
        {history.isPending ? (
          <Skeleton className="h-[130px] w-full" />
        ) : history.error ? (
          <ErrorState error={history.error} onRetry={() => history.refetch()} />
        ) : (
          <TimeSeriesChart
            height={130}
            label="Predicted RUL"
            unit="h"
            digits={0}
            showDate
            data={history.data.points.map((p) => ({ ts: new Date(p.ts).getTime(), value: p.rul_hours }))}
          />
        )}
      </div>
    </div>
  );
}

export function PredictiveAnalyticsView() {
  const { risk, overview } = useRisk();
  const rows = risk.data ?? [];
  const soonest = [...rows].sort((a, b) => (a.rul_hours ?? 1e9) - (b.rul_hours ?? 1e9));
  return (
    <>
      <PageHeader title="Predictive Analytics" description="Remaining useful life forecasts and how each prediction has moved over the machine's history." actions={rows.length > 0 && <SourceBadge sources={REPLAY_SOURCE} />} />
      {risk.isPending ? (
        <Skeleton className="h-80 w-full" />
      ) : risk.error ? (
        <div className="surface-panel"><ErrorState error={risk.error} onRetry={() => risk.refetch()} /></div>
      ) : rows.length === 0 ? (
        <div className="surface-panel"><NoModels what="Remaining-life forecasts" /></div>
      ) : (
        <>
          {overview.data && <Coverage overview={overview.data} />}
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <MetricTile label="Machines scored" value={`${rows.length} / ${overview.data?.machines_total ?? "–"}`} />
            <MetricTile label="Shortest predicted RUL" value={`${Math.round(soonest[0].rul_hours ?? 0)} h`} hint={soonest[0].machine_code} />
            <MetricTile label="Predicted to fail within 24 h" value={rows.filter((r) => (r.rul_hours ?? 1e9) <= 24).length} />
            <MetricTile label="Mean health score" value={(rows.reduce((sum, r) => sum + (r.health_score ?? 0), 0) / rows.length).toFixed(0)} hint="Predicted RUL as % of the 125-cycle cap" />
          </div>
          <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
            {soonest.map((row) => <RulTrajectory key={row.machine_code} row={row} />)}
          </div>
          <p className="text-xs text-muted-foreground">{REPLAY_NOTE} Model: {rows[0].model_name} {rows[0].model_version}.</p>
        </>
      )}
    </>
  );
}

export function AnomaliesView() {
  const [days, setDays] = useState("7");
  const anomalies = useQuery({
    queryKey: ["ml", "anomalies", Number(days)],
    queryFn: ({ signal }) => api.anomalies({ days: Number(days) }, signal),
    placeholderData: (previous) => previous,
  });
  const overview = useQuery({ queryKey: ["ml", "overview"], queryFn: ({ signal }) => api.mlOverview(signal) });
  const rows = anomalies.data ?? [];
  const byMachine = Object.entries(
    rows.reduce<Record<string, number>>((acc, row) => ({ ...acc, [row.machine_code]: (acc[row.machine_code] ?? 0) + 1 }), {}),
  ).sort((a, b) => b[1] - a[1]);

  return (
    <>
      <PageHeader
        title="Anomaly Detection"
        description="Cycles where the Isolation Forest scored telemetry above its healthy-baseline threshold."
        actions={
          <Tabs value={days} onValueChange={setDays}>
            <TabsList className="h-7">
              <TabsTrigger value="1" className="px-2 text-xs">24 h</TabsTrigger>
              <TabsTrigger value="7" className="px-2 text-xs">7 d</TabsTrigger>
              <TabsTrigger value="30" className="px-2 text-xs">30 d</TabsTrigger>
            </TabsList>
          </Tabs>
        }
      />
      {anomalies.isPending ? (
        <Skeleton className="h-80 w-full" />
      ) : anomalies.error ? (
        <div className="surface-panel"><ErrorState error={anomalies.error} onRetry={() => anomalies.refetch()} /></div>
      ) : overview.data?.models_registered === 0 ? (
        <div className="surface-panel"><NoModels what="Anomalies" /></div>
      ) : (
        <>
          {overview.data && <Coverage overview={overview.data} />}
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <MetricTile label="Anomalies in period" value={rows.length} />
            <MetricTile label="Machines affected" value={byMachine.length} />
            <MetricTile label="Most affected" value={byMachine[0]?.[0] ?? "–"} hint={byMachine[0] ? `${byMachine[0][1]} anomalous cycles` : undefined} />
            <MetricTile label="Alert threshold" value={rows[0]?.threshold?.toFixed(3) ?? "–"} hint="99th percentile of healthy scores" />
          </div>
          <Panel title="Anomalous cycles" description="Most recent first" bodyClassName="p-0">
            {rows.length === 0 ? (
              <EmptyState icon={Radar} title="No anomalies in this period" description="Try a longer period." />
            ) : (
              <Table className="text-[13px]">
                <TableHeader>
                  <TableRow className="hover:bg-transparent">
                    <TableHead className="pl-4">Machine</TableHead>
                    <TableHead>When</TableHead>
                    <TableHead>Score</TableHead>
                    <TableHead>Largest deviation</TableHead>
                    <TableHead className="pr-4">Detector</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {rows.slice(0, 100).map((row) => (
                    <TableRow key={row.id}>
                      <TableCell className="pl-4">
                        <MachineLink code={row.machine_code} />
                        <span className="ml-2.5">{row.machine_name}</span>
                      </TableCell>
                      <TableCell className="whitespace-nowrap text-muted-foreground">{formatRelative(row.ts)}</TableCell>
                      <TableCell className="tabular">
                        {row.score.toFixed(3)}
                        {row.threshold != null && <span className="ml-1.5 text-xs text-muted-foreground">{(row.score / row.threshold).toFixed(2)}× threshold</span>}
                      </TableCell>
                      <TableCell className="max-w-md whitespace-normal">{row.description}</TableCell>
                      <TableCell className="pr-4 font-mono text-xs text-muted-foreground">{row.model_name}</TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            )}
          </Panel>
          {rows.length > 100 && <p className="text-xs text-muted-foreground">Showing the 100 most recent of {rows.length}.</p>}
        </>
      )}
    </>
  );
}
