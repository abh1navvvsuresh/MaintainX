"use client";

import { Download, FileBarChart, FlaskConical, Printer } from "lucide-react";
import { useState } from "react";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

import { ErrorState, PageHeader, Panel } from "@/components/common/states";
import { RankedBars, SegmentedBar } from "@/components/charts/bars";
import { BenchmarkNote, MachineLink, MetricTile } from "@/components/intelligence/shared";
import { Button } from "@/components/ui/button";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { useApiQuery } from "@/hooks/use-api";
import { formatCurrency, formatDateTime, formatNumber, titleCase } from "@/lib/format";
import type { CountItem } from "@/types/api";
import type { AnalyticsSummary, KeyValue } from "@/types/ops";

export type AnalyticsSection = "downtime" | "failures" | "costs" | "reports";

const TITLES: Record<AnalyticsSection, [string, string]> = {
  downtime: ["Downtime Analytics", "Downtime by month, facility and machine, with reliability figures."],
  failures: ["Failure Analysis", "Corrective repairs by component and equipment type, and how well alerts and diagnoses performed."],
  costs: ["Maintenance Cost Analysis", "Maintenance spend by type, equipment and month."],
  reports: ["Operational Reports", "CSV exports and a printable summary report."],
};
const KIND_COLORS: Record<string, string> = { preventive: "var(--chart-1)", inspection: "var(--chart-3)", corrective: "var(--chart-4)" };
const pct = (v: number | null | undefined) => (v == null ? "–" : `${Math.round(v * 100)}%`);
const toCounts = (items: KeyValue[], label = titleCase): CountItem[] => items.map((i) => ({ key: i.key, label: label(i.key), count: Math.round(i.value * 10) / 10 }));

function MonthBars({ data, unit, color = "var(--chart-1)" }: { data: KeyValue[]; unit: string; color?: string }) {
  if (!data.length) return <p className="text-[13px] text-muted-foreground">No data in this period.</p>;
  return (
    <div className="h-56" role="img" aria-label={`Monthly ${unit}`}>
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={data.map((d) => ({ month: d.key, value: d.value }))} margin={{ top: 6, right: 8, bottom: 0, left: 0 }}>
          <CartesianGrid stroke="var(--chart-grid)" vertical={false} />
          <XAxis dataKey="month" tick={{ fill: "var(--chart-axis)", fontSize: 11 }} tickLine={false} axisLine={{ stroke: "var(--chart-grid)" }}
                 tickFormatter={(m: string) => new Date(`${m}-01`).toLocaleDateString("en-GB", { month: "short", year: "2-digit" })} />
          <YAxis width={48} tick={{ fill: "var(--chart-axis)", fontSize: 11 }} tickLine={false} axisLine={false}
                 tickFormatter={(v: number) => (v >= 1000 ? `${Math.round(v / 1000)}k` : String(v))} />
          <Tooltip cursor={{ fill: "var(--muted)", opacity: 0.4 }} isAnimationActive={false}
                   content={({ active, payload }) => active && payload?.[0] ? (
                     <div className="rounded-md border border-border bg-popover px-2.5 py-1.5 text-xs shadow-lg">
                       <p className="text-muted-foreground">{payload[0].payload.month}</p>
                       <p className="font-medium tabular">{unit === "₹" ? formatCurrency(payload[0].value as number) : `${formatNumber(payload[0].value as number, 1)} ${unit}`}</p>
                     </div>) : null} />
          <Bar dataKey="value" fill={color} radius={[4, 4, 0, 0]} maxBarSize={36} isAnimationActive={false} />
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}

function Report({ s }: { s: AnalyticsSummary }) {
  return (
    <div className="space-y-3 print:space-y-2">
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <MetricTile label="Machines" value={s.machines} />
        <MetricTile label="Availability" value={pct(s.reliability.availability)} hint="1 − downtime / machine-hours" />
        <MetricTile label="MTBF" value={s.reliability.mtbf_hours ? `${formatNumber(s.reliability.mtbf_hours)} h` : "–"} />
        <MetricTile label="MTTR" value={s.reliability.mttr_hours ? `${s.reliability.mttr_hours} h` : "–"} />
        <MetricTile label="Corrective repairs" value={s.failures.count} />
        <MetricTile label="Downtime" value={`${formatNumber(s.downtime.total_hours)} h`} />
        <MetricTile label="Maintenance spend" value={formatCurrency(s.costs.total)} />
        <MetricTile label="Downtime avoided (estimate)" value={`${s.downtime_avoided.hours} h`} hint={`${s.downtime_avoided.work_orders} AI work orders`} />
      </div>
      <Panel title="AI quality" description="Measured where there is data; blank where there is not yet enough">
        <Table className="text-[13px]">
          <TableBody>
            <TableRow><TableCell className="pl-0 text-muted-foreground">Remaining-life model, NASA C-MAPSS test RMSE (benchmark)</TableCell><TableCell className="text-right tabular">{s.models.benchmark_rul ? `${s.models.benchmark_rul.rmse.toFixed(2)} cycles` : "–"}</TableCell></TableRow>
            <TableRow><TableCell className="pl-0 text-muted-foreground">Simulator remaining-life model, live error vs simulator truth</TableCell><TableCell className="text-right tabular">{s.models.live_simulated_rul_mae_hours != null ? `${s.models.live_simulated_rul_mae_hours} h MAE (${s.models.live_predictions_compared})` : "–"}</TableCell></TableRow>
            <TableRow><TableCell className="pl-0 text-muted-foreground">Knowledge retrieval hit rate at 5 ({s.retrieval?.questions ?? 0} questions)</TableCell><TableCell className="text-right tabular">{pct(s.retrieval?.hit_at_5)}</TableCell></TableRow>
            <TableRow><TableCell className="pl-0 text-muted-foreground">Alert precision ({s.alerts.precision_basis})</TableCell><TableCell className="text-right tabular">{pct(s.alerts.precision)}</TableCell></TableRow>
            <TableRow><TableCell className="pl-0 text-muted-foreground">Diagnosis accuracy ({s.agents.accuracy_basis})</TableCell><TableCell className="text-right tabular">{pct(s.agents.diagnosis_accuracy)}</TableCell></TableRow>
            <TableRow><TableCell className="pl-0 text-muted-foreground">Investigations approved by engineers ({s.agents.runs} runs)</TableCell><TableCell className="text-right tabular">{pct(s.agents.approval_rate)}</TableCell></TableRow>
          </TableBody>
        </Table>
      </Panel>
      <p className="text-[11px] leading-relaxed text-muted-foreground">
        Data sources in this period: {s.data_sources.join(", ") || "none"}. {s.reliability.basis} {s.downtime_avoided.basis} Generated {formatDateTime(s.generated_at)} for the last {s.window_days} days.
      </p>
    </div>
  );
}

export function AnalyticsView({ section }: { section: AnalyticsSection }) {
  const [days, setDays] = useState("365");
  const summary = useApiQuery<AnalyticsSummary>(["analytics", days], "/analytics/summary", { days }, { placeholderData: (p) => p });
  const [title, description] = TITLES[section];
  const s = summary.data;
  const simulated = s?.data_sources.includes("simulated");

  return (
    <>
      <PageHeader title={title} description={description}
        actions={
          <div className="flex items-center gap-2 print:hidden">
            {section === "reports" && <Button size="sm" variant="outline" onClick={() => window.print()}><Printer /> Print or save as PDF</Button>}
            <Select value={days} onValueChange={setDays}>
              <SelectTrigger size="sm" className="w-40" aria-label="Period"><SelectValue /></SelectTrigger>
              <SelectContent><SelectItem value="90">Last 90 days</SelectItem><SelectItem value="365">Last 12 months</SelectItem><SelectItem value="730">Last 24 months</SelectItem></SelectContent>
            </Select>
          </div>
        } />
      {!s ? (summary.error ? <div className="surface-panel"><ErrorState error={summary.error} onRetry={() => summary.refetch()} /></div> : <Skeleton className="h-96 w-full" />) : (
        <>
          {simulated && (
            <BenchmarkNote>
              Most maintenance history in this demo is <strong className="font-medium text-foreground">simulated seed data</strong>; records written by completed work orders are real activity in this system.
              Costs are demonstration prices. Downtime avoided is an estimate and labelled as one.
            </BenchmarkNote>
          )}
          {section === "downtime" && (
            <>
              <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
                <MetricTile label="Total downtime" value={`${formatNumber(s.downtime.total_hours)} h`} />
                <MetricTile label="Fleet availability" value={pct(s.reliability.availability)} />
                <MetricTile label="MTTR" value={s.reliability.mttr_hours ? `${s.reliability.mttr_hours} h` : "–"} hint="Mean downtime per corrective repair" />
                <MetricTile label="MTBF" value={s.reliability.mtbf_hours ? `${formatNumber(s.reliability.mtbf_hours)} h` : "–"} hint="Machine-hours per corrective repair" />
                <MetricTile label="Downtime avoided" value={`${s.downtime_avoided.hours} h`} hint="Estimate from AI work orders" />
              </div>
              <div className="grid gap-3 xl:grid-cols-3">
                <Panel className="xl:col-span-2" title="Downtime by month" description="Hours of downtime recorded by maintenance jobs"><MonthBars data={s.downtime.by_month} unit="h" /></Panel>
                <Panel title="By type of work"><SegmentedBar items={toCounts(s.downtime.by_kind)} colorFor={(k) => KIND_COLORS[k] ?? "var(--chart-5)"} />
                  <div className="mt-5 border-t border-border pt-4"><p className="mb-3 text-xs text-muted-foreground">By facility (hours)</p><RankedBars items={toCounts(s.downtime.by_facility, (k) => k)} color="var(--chart-5)" /></div>
                </Panel>
              </div>
              <Panel title="Machines by downtime" bodyClassName="p-0">
                <Table className="text-[13px]">
                  <TableHeader><TableRow className="hover:bg-transparent"><TableHead className="pl-4">Machine</TableHead><TableHead>Type</TableHead><TableHead className="text-right">Downtime</TableHead><TableHead className="text-right">Failures</TableHead><TableHead className="text-right">MTBF</TableHead><TableHead className="pr-4 text-right">Cost</TableHead></TableRow></TableHeader>
                  <TableBody>{s.by_machine.slice(0, 12).map((m) => (
                    <TableRow key={m.code}><TableCell className="pl-4"><MachineLink code={m.code} /><span className="ml-2">{m.name}</span></TableCell><TableCell className="text-muted-foreground">{m.equipment_label}</TableCell>
                      <TableCell className="text-right tabular">{m.downtime_hours} h</TableCell><TableCell className="text-right tabular">{m.failures}</TableCell>
                      <TableCell className="text-right tabular text-muted-foreground">{m.mtbf_hours ? `${formatNumber(m.mtbf_hours)} h` : "–"}</TableCell><TableCell className="pr-4 text-right tabular">{formatCurrency(m.cost)}</TableCell></TableRow>
                  ))}</TableBody>
                </Table>
              </Panel>
            </>
          )}
          {section === "failures" && (
            <>
              <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
                <MetricTile label="Corrective repairs" value={s.failures.count} />
                <MetricTile label="Alerts raised" value={s.alerts.count} hint={`${s.alerts.open} still active`} />
                <MetricTile label="Alert precision" value={pct(s.alerts.precision)} hint={s.alerts.precision_basis} />
                <MetricTile label="Diagnosis accuracy" value={pct(s.agents.diagnosis_accuracy)} hint={s.agents.accuracy_basis} />
              </div>
              <div className="grid gap-3 xl:grid-cols-3">
                <Panel title="Failures by component"><RankedBars items={toCounts(s.failures.by_component)} color="var(--chart-4)" /></Panel>
                <Panel title="Failures by equipment type"><RankedBars items={toCounts(s.failures.by_equipment, (k) => k)} color="var(--chart-4)" /></Panel>
                <Panel title="Alerts by category">{s.alerts.by_category.length ? <RankedBars items={toCounts(s.alerts.by_category)} color="var(--chart-2)" /> : <p className="text-[13px] text-muted-foreground">No alerts in this period.</p>}</Panel>
              </div>
              <Panel title="Corrective repairs by month"><MonthBars data={s.failures.by_month} unit="repairs" color="var(--chart-4)" /></Panel>
              <Panel title="Investigations" description={`${s.agents.runs} runs · ${s.agents.low_confidence_runs} passed to engineers as low confidence`}>
                <div className="grid grid-cols-2 gap-3 lg:grid-cols-3">
                  <MetricTile label="Approved by engineers" value={pct(s.agents.approval_rate)} />
                  <MetricTile label="Time to decision" value={s.agents.mean_minutes_to_decision != null ? `${s.agents.mean_minutes_to_decision} min` : "–"} hint="Start to engineer decision" />
                  <MetricTile label="Time to acknowledge alerts" value={s.alerts.mean_minutes_to_acknowledge != null ? `${s.alerts.mean_minutes_to_acknowledge} min` : "–"} />
                </div>
              </Panel>
            </>
          )}
          {section === "costs" && (
            <>
              <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
                <MetricTile label="Total spend" value={formatCurrency(s.costs.total)} />
                <MetricTile label="Corrective share" value={pct(s.costs.corrective_share)} hint="Unplanned repairs as a share of spend" />
                <MetricTile label="Per machine" value={formatCurrency(s.costs.total / Math.max(1, s.machines))} />
                <MetricTile label="Per corrective repair" value={formatCurrency(s.failures.count ? (s.costs.by_kind.find((k) => k.key === "corrective")?.value ?? 0) / s.failures.count : null)} />
              </div>
              <div className="grid gap-3 xl:grid-cols-3">
                <Panel className="xl:col-span-2" title="Spend by month"><MonthBars data={s.costs.by_month} unit="₹" color="var(--chart-2)" /></Panel>
                <Panel title="By type of work"><SegmentedBar items={toCounts(s.costs.by_kind)} colorFor={(k) => KIND_COLORS[k] ?? "var(--chart-5)"} /></Panel>
              </div>
              <Panel title="Spend by equipment type"><RankedBars items={toCounts(s.costs.by_equipment, (k) => k).map((i) => ({ ...i, count: Math.round(i.count / 1000) }))} color="var(--chart-2)" />
                <p className="mt-2 text-[11px] text-muted-foreground">Thousands of rupees.</p></Panel>
            </>
          )}
          {section === "reports" && (
            <>
              <Panel title="CSV exports" description={`Last ${days} days. Spreadsheet formulas in text are neutralised.`} className="print:hidden">
                <div className="flex flex-wrap gap-2">
                  {[["maintenance_records", "Maintenance records"], ["work_orders", "Work orders"], ["alerts", "Alerts"], ["downtime_by_machine", "Downtime by machine"]].map(([key, label]) => (
                    <Button key={key} variant="outline" size="sm" asChild><a href={`/api/v1/analytics/export/${key}.csv?days=${days}`} download><Download /> {label}</a></Button>
                  ))}
                </div>
              </Panel>
              <Panel title={<span className="flex items-center gap-2"><FileBarChart className="size-4 text-primary" /> Maintenance summary report</span>} description={`Last ${days} days`}>
                <Report s={s} />
              </Panel>
              <p className="flex items-center gap-1.5 text-[11px] text-muted-foreground print:hidden"><FlaskConical className="size-3" /> The printed report carries the same data-source note as this page.</p>
            </>
          )}
        </>
      )}
    </>
  );
}
