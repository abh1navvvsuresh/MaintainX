"use client";

import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import {
  CartesianGrid,
  ReferenceLine,
  ResponsiveContainer,
  Scatter,
  ScatterChart,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { ErrorState, PageHeader, Panel } from "@/components/common/states";
import { BenchmarkNote, MetricTile, NoModels } from "@/components/intelligence/shared";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { api } from "@/lib/api";
import { formatDateTime, formatNumber, titleCase } from "@/lib/format";
import { cn } from "@/lib/utils";
import type { ModelSummary } from "@/types/api";

function StageTag({ stage }: { stage: ModelSummary["stage"] }) {
  return (
    <span
      className={cn(
        "inline-flex h-5 items-center rounded border px-1.5 text-[11px] font-medium",
        stage === "production" ? "border-primary/40 text-primary" : "border-border text-muted-foreground",
      )}
      title={stage === "production" ? "Scores the fleet" : "Trained for comparison only"}
    >
      {stage === "production" ? "Serving" : titleCase(stage)}
    </span>
  );
}

function Provenance({ model }: { model: ModelSummary }) {
  return (
    <p className="mt-3 text-[11px] leading-relaxed text-muted-foreground">
      {model.protocol} Dataset version <span className="font-mono">{model.dataset_version}</span>
      {model.mlflow_run_id && <> · MLflow run <span className="font-mono">{model.mlflow_run_id.slice(0, 8)}</span></>}
      {" "}· trained {formatDateTime(model.trained_at)}
    </p>
  );
}

function PredictedVsActual({ modelId }: { modelId: number }) {
  const detail = useQuery({ queryKey: ["ml", "model", modelId], queryFn: ({ signal }) => api.model(modelId, signal) });
  if (detail.isPending) return <Skeleton className="h-72 w-full" />;
  if (detail.error) return <ErrorState error={detail.error} onRetry={() => detail.refetch()} />;
  const points = detail.data.evaluation.test_points ?? [];
  return (
    <div className="h-72" role="img" aria-label="Predicted versus actual remaining useful life on the test engines">
      <ResponsiveContainer width="100%" height="100%">
        <ScatterChart margin={{ top: 8, right: 12, bottom: 18, left: 0 }}>
          <CartesianGrid stroke="var(--chart-grid)" />
          <XAxis type="number" dataKey="actual" domain={[0, 130]} tickCount={6} tick={{ fill: "var(--chart-axis)", fontSize: 11 }} tickLine={false} axisLine={{ stroke: "var(--chart-grid)" }} label={{ value: "Actual RUL (cycles)", position: "insideBottom", offset: -10, fill: "var(--chart-axis)", fontSize: 11 }} />
          <YAxis type="number" dataKey="predicted" domain={[0, 130]} tickCount={6} width={40} tick={{ fill: "var(--chart-axis)", fontSize: 11 }} tickLine={false} axisLine={false} label={{ value: "Predicted", angle: -90, position: "insideLeft", offset: 12, fill: "var(--chart-axis)", fontSize: 11 }} />
          <ReferenceLine segment={[{ x: 0, y: 0 }, { x: 125, y: 125 }]} stroke="var(--chart-axis)" strokeDasharray="4 4" />
          <Tooltip
            cursor={{ stroke: "var(--chart-axis)", strokeDasharray: "3 3" }}
            content={({ active, payload }) => {
              const point = payload?.[0]?.payload as { unit: number; actual: number; predicted: number } | undefined;
              if (!active || !point) return null;
              return (
                <div className="rounded-md border border-border bg-popover px-2.5 py-1.5 text-xs shadow-lg">
                  <p className="text-muted-foreground">Test engine {point.unit}</p>
                  <p className="mt-0.5 tabular">Actual {point.actual} · predicted {point.predicted.toFixed(1)}</p>
                  <p className="tabular text-muted-foreground">Error {(point.predicted - point.actual) >= 0 ? "+" : ""}{(point.predicted - point.actual).toFixed(1)} cycles</p>
                </div>
              );
            }}
          />
          <Scatter data={points} fill="var(--chart-1)" fillOpacity={0.85} stroke="var(--card)" strokeWidth={1} isAnimationActive={false} />
        </ScatterChart>
      </ResponsiveContainer>
    </div>
  );
}

function FaultPerClass({ modelId }: { modelId: number }) {
  const detail = useQuery({ queryKey: ["ml", "model", modelId], queryFn: ({ signal }) => api.model(modelId, signal) });
  const rows = detail.data?.evaluation.per_class;
  if (!rows) return null;
  return (
    <Table className="mt-4 text-[13px]">
      <TableHeader>
        <TableRow className="hover:bg-transparent">
          <TableHead>Failure category</TableHead>
          <TableHead className="text-right">Precision</TableHead>
          <TableHead className="text-right">Recall</TableHead>
          <TableHead className="text-right">F1</TableHead>
          <TableHead className="text-right">Test rows</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {rows.map((row) => (
          <TableRow key={row.label}>
            <TableCell>{row.label === "none" ? "No failure" : titleCase(row.label)}</TableCell>
            <TableCell className="text-right tabular">{row.precision.toFixed(2)}</TableCell>
            <TableCell className="text-right tabular">{row.recall.toFixed(2)}</TableCell>
            <TableCell className="text-right tabular">{row.f1.toFixed(2)}</TableCell>
            <TableCell className="text-right tabular text-muted-foreground">{formatNumber(row.support)}</TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}

export function ModelsView() {
  const models = useQuery({ queryKey: ["ml", "models"], queryFn: ({ signal }) => api.models(signal) });
  const [selected, setSelected] = useState<number | null>(null);

  const everything = models.data ?? [];
  // Benchmark models and simulator models are never mixed in one table.
  const all = everything.filter((m) => !m.dataset?.startsWith("simulator"));
  const simulated = everything.filter((m) => m.dataset?.startsWith("simulator"));
  const rul = all.filter((m) => m.task === "rul").sort((a, b) => (a.test_metrics?.rmse ?? 1e9) - (b.test_metrics?.rmse ?? 1e9));
  const failure = all.find((m) => m.task === "failure_classification");
  const anomaly = all.filter((m) => m.task === "anomaly");
  const fault = all.find((m) => m.task === "fault_classification");
  const active = rul.find((m) => m.id === selected) ?? rul[0];

  return (
    <>
      <PageHeader title="Model Performance" description="Every number on this page was measured on held-out data by the training pipeline." />
      {models.isPending ? (
        <Skeleton className="h-96 w-full" />
      ) : models.error ? (
        <div className="surface-panel"><ErrorState error={models.error} onRetry={() => models.refetch()} /></div>
      ) : everything.length === 0 ? (
        <div className="surface-panel"><NoModels what="Model metrics" /></div>
      ) : (
        <>
          <BenchmarkNote>
            These are <strong className="font-medium text-foreground">benchmark results</strong> on public datasets (NASA C-MAPSS FD001 and AI4I 2020), not
            measurements from a customer plant. They show how the models perform on data they have never seen.
          </BenchmarkNote>

          <div className="grid gap-3 xl:grid-cols-5">
            <Panel className="xl:col-span-3" title="Remaining useful life" description="Official C-MAPSS FD001 test split, 100 engines · lower is better" bodyClassName="p-0">
              <Table className="text-[13px]">
                <TableHeader>
                  <TableRow className="hover:bg-transparent">
                    <TableHead className="pl-4">Model</TableHead>
                    <TableHead>Role</TableHead>
                    <TableHead className="text-right">Test RMSE</TableHead>
                    <TableHead className="text-right">Test MAE</TableHead>
                    <TableHead className="text-right">NASA score</TableHead>
                    <TableHead className="pr-4 text-right">Val. RMSE</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {rul.map((model) => (
                    <TableRow key={model.id} data-state={model.id === active?.id ? "selected" : undefined} className="cursor-pointer" onClick={() => setSelected(model.id)}>
                      <TableCell className="pl-4">
                        <span className="block font-medium">{model.name}</span>
                        <span className="block text-xs text-muted-foreground">{model.algorithm}</span>
                      </TableCell>
                      <TableCell><StageTag stage={model.stage} /></TableCell>
                      <TableCell className="text-right font-medium tabular">{model.test_metrics?.rmse.toFixed(2)}</TableCell>
                      <TableCell className="text-right tabular">{model.test_metrics?.mae.toFixed(2)}</TableCell>
                      <TableCell className="text-right tabular">{formatNumber(Math.round(model.test_metrics?.nasa_score ?? 0))}</TableCell>
                      <TableCell className="pr-4 text-right tabular text-muted-foreground">{model.validation_metrics?.rmse.toFixed(2)}</TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
              {active && <div className="border-t border-border px-4 pb-4"><Provenance model={active} /></div>}
            </Panel>
            <Panel className="xl:col-span-2" title="Predicted vs actual" description={active ? `${active.name} · one point per test engine · dashed line is a perfect prediction` : undefined}>
              {active && <PredictedVsActual modelId={active.id} />}
            </Panel>
          </div>

          <div className="grid gap-3 lg:grid-cols-2">
            {failure && (
              <Panel title="Failure within 30 cycles" description={`${failure.name} · ${failure.algorithm}`} action={<StageTag stage={failure.stage} />}>
                <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                  <MetricTile label="AUROC" value={failure.test_metrics?.auroc.toFixed(3)} />
                  <MetricTile label="Precision" value={failure.test_metrics?.precision.toFixed(2)} />
                  <MetricTile label="Recall" value={failure.test_metrics?.recall.toFixed(2)} />
                  <MetricTile label="F1" value={failure.test_metrics?.f1.toFixed(2)} hint={`${failure.test_metrics?.positives} of ${failure.test_metrics?.n} engines positive`} />
                </div>
                <Provenance model={failure} />
              </Panel>
            )}
            {anomaly.length > 0 && (
              <Panel title="Anomaly detection" description="Healthy cycles vs cycles within 30 of failure, validation engines" bodyClassName="p-0">
                <Table className="text-[13px]">
                  <TableHeader>
                    <TableRow className="hover:bg-transparent">
                      <TableHead className="pl-4">Detector</TableHead>
                      <TableHead>Role</TableHead>
                      <TableHead className="text-right">AUROC</TableHead>
                      <TableHead className="text-right">Recall near failure</TableHead>
                      <TableHead className="pr-4 text-right">False alarms</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {anomaly.map((model) => (
                      <TableRow key={model.id}>
                        <TableCell className="pl-4 font-medium">{model.algorithm}</TableCell>
                        <TableCell><StageTag stage={model.stage} /></TableCell>
                        <TableCell className="text-right tabular">{model.validation_metrics?.auroc.toFixed(3)}</TableCell>
                        <TableCell className="text-right tabular">{Math.round((model.validation_metrics?.recall_near_failure ?? 0) * 100)}%</TableCell>
                        <TableCell className="pr-4 text-right tabular">{((model.validation_metrics?.false_alarm_rate_healthy ?? 0) * 100).toFixed(1)}%</TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
                <div className="border-t border-border px-4 pb-4"><Provenance model={anomaly[0]} /></div>
              </Panel>
            )}
          </div>

          {simulated.length > 0 && (
            <Panel
              title="Models for simulated equipment"
              description="Used live on the 18 simulated machines · trained and tested on simulator output only"
              bodyClassName="p-0"
            >
              <Table className="text-[13px]">
                <TableHeader>
                  <TableRow className="hover:bg-transparent">
                    <TableHead className="pl-4">Model</TableHead>
                    <TableHead>Role</TableHead>
                    <TableHead className="pr-4">Result on held-out simulated runs</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {simulated.map((model) => {
                    const t = model.test_metrics, v = model.validation_metrics;
                    return (
                      <TableRow key={model.id}>
                        <TableCell className="pl-4">
                          <span className="block font-medium">{model.name}</span>
                          <span className="block text-xs text-muted-foreground">{model.algorithm}</span>
                        </TableCell>
                        <TableCell><StageTag stage={model.stage} /></TableCell>
                        <TableCell className="pr-4 tabular">
                          {model.task === "rul" && t && <>RMSE {t.rmse.toFixed(2)} h · MAE {t.mae.toFixed(2)} h · {formatNumber(t.n)} readings</>}
                          {model.task === "failure_classification" && t && <>AUROC {t.auroc.toFixed(3)} · precision {t.precision.toFixed(2)} · recall {t.recall.toFixed(2)}</>}
                          {model.task === "anomaly" && v && <>AUROC {v.auroc.toFixed(3)} · recall {Math.round(v.recall_near_failure * 100)}% · false alarms {(v.false_alarm_rate_healthy * 100).toFixed(1)}%</>}
                        </TableCell>
                      </TableRow>
                    );
                  })}
                </TableBody>
              </Table>
              <p className="border-t border-border px-4 py-3 text-[11px] leading-relaxed text-muted-foreground">
                These numbers show how well the models recover the simulator&apos;s own degradation process. They are not evidence
                about real pumps, motors or compressors. {simulated[0].protocol}
              </p>
            </Panel>
          )}

          {fault && (
            <Panel title="Component failure category" description={`${fault.name} · ${fault.algorithm} · AI4I 2020 hold-out`} action={<StageTag stage={fault.stage} />}>
              <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                <MetricTile label="Macro F1" value={fault.test_metrics?.macro_f1.toFixed(3)} hint="Averaged over 5 classes" />
                <MetricTile label="Accuracy" value={`${((fault.test_metrics?.accuracy ?? 0) * 100).toFixed(1)}%`} hint="Inflated by the 97% no-failure class" />
                <MetricTile label="Test rows" value={formatNumber(fault.test_metrics?.n)} />
              </div>
              <FaultPerClass modelId={fault.id} />
              <Provenance model={fault} />
            </Panel>
          )}
        </>
      )}
    </>
  );
}
