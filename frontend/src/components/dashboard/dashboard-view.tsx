"use client";

import { useQuery } from "@tanstack/react-query";
import {
  AlertTriangle,
  Boxes,
  Brain,
  CalendarClock,
  CircleCheck,
  ClipboardList,
  HeartPulse,
  Timer,
  TrendingDown,
  Wallet,
} from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { EmptyState, ErrorState, PageHeader, Panel } from "@/components/common/states";
import { SourceBadge, statusMeta } from "@/components/common/status";
import { RankedBars, SegmentedBar } from "@/components/charts/bars";
import { TimeSeriesChart } from "@/components/charts/time-series-chart";
import { GuidedDemo, RecentDiagnoses } from "@/components/agents/activity";
import { StatTile } from "@/components/dashboard/stat-tile";
import { RiskTable, RiskTrendChart } from "@/components/intelligence/risk-views";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { api } from "@/lib/api";
import {
  formatCurrency,
  formatDate,
  formatDueIn,
  formatNumber,
  formatRelative,
  titleCase,
} from "@/lib/format";
import { cn } from "@/lib/utils";

const WINDOWS = [
  { value: "7", label: "Last 7 days" },
  { value: "30", label: "Last 30 days" },
  { value: "90", label: "Last 90 days" },
  { value: "365", label: "Last 12 months" },
];

const ACTIVITY_METRICS = {
  load: { label: "Average load", unit: "%", key: "avg_load_pct", digits: 1 },
  vibration: { label: "Average vibration", unit: "mm/s", key: "avg_vibration_mm_s", digits: 2 },
  readings: { label: "Readings received", unit: "per hour", key: "readings", digits: 0 },
} as const;
type ActivityMetric = keyof typeof ACTIVITY_METRICS;

const KIND_COLORS: Record<string, string> = {
  preventive: "var(--chart-1)",
  inspection: "var(--chart-3)",
  corrective: "var(--chart-4)",
};

export function DashboardView() {
  const [days, setDays] = useState("30");
  const [hours, setHours] = useState("24");
  const [metric, setMetric] = useState<ActivityMetric>("load");

  const summary = useQuery({
    queryKey: ["dashboard", "summary", Number(days)],
    queryFn: ({ signal }) => api.dashboardSummary(Number(days), signal),
    placeholderData: (previous) => previous,
  });
  const activity = useQuery({
    queryKey: ["dashboard", "activity", Number(hours)],
    queryFn: ({ signal }) => api.telemetryActivity(Number(hours), signal),
    placeholderData: (previous) => previous,
  });

  const risk = useQuery({ queryKey: ["ml", "risk"], queryFn: ({ signal }) => api.risk(signal) });

  const data = summary.data;
  const loading = summary.isPending;
  const running = data?.by_status.find((item) => item.key === "running")?.count ?? 0;
  const windowLabel = WINDOWS.find((w) => w.value === days)?.label.toLowerCase();
  const metricMeta = ACTIVITY_METRICS[metric];

  if (summary.error && !data) {
    return (
      <>
        <PageHeader title="Executive Dashboard" />
        <Panel>
          <ErrorState error={summary.error} onRetry={() => summary.refetch()} />
        </Panel>
      </>
    );
  }

  return (
    <>
      <PageHeader
        title="Executive Dashboard"
        description={
          data ? (
            <>
              Fleet status across {data.by_facility.length} facilities · updated{" "}
              {formatRelative(data.generated_at)}
            </>
          ) : (
            "Fleet status across all facilities"
          )
        }
        actions={
          <Select value={days} onValueChange={setDays}>
            <SelectTrigger size="sm" className="w-40" aria-label="Maintenance reporting period">
              <SelectValue />
            </SelectTrigger>
            <SelectContent align="end">
              {WINDOWS.map((w) => (
                <SelectItem key={w.value} value={w.value}>
                  {w.label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        }
      />

      <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-5">
        <StatTile label="Registered machines" icon={Boxes} loading={loading} value={formatNumber(data?.total_machines)} hint={`${data?.by_equipment_type.length ?? 0} equipment types`} />
        <StatTile label="Running now" icon={CircleCheck} tone="healthy" loading={loading} value={formatNumber(running)} hint={data ? `${Math.round((running / Math.max(1, data.total_machines)) * 100)}% of fleet` : undefined} />
        <StatTile label="Overdue for service" icon={CalendarClock} tone={data?.overdue_maintenance ? "warning" : "default"} loading={loading} value={formatNumber(data?.overdue_maintenance)} hint="Past scheduled service date" />
        <StatTile label="Active alerts" icon={AlertTriangle} tone={data?.active_alerts ? "critical" : "default"} loading={loading} value={formatNumber(data?.active_alerts)} hint="Open or acknowledged" />
        <StatTile label="Pending work orders" icon={ClipboardList} loading={loading} value={formatNumber(data?.pending_work_orders)} hint="Not started or in progress" />
        <StatTile
          label="Fleet health score"
          icon={HeartPulse}
          loading={loading}
          value={formatNumber(data?.predictions.average_health_score, 1)}
          unit="/ 100"
          hint={`${data?.predictions.machines_scored ?? 0} of ${data?.total_machines ?? 0} machines scored`}
          pending={data && !data.predictions.models_available ? "No trained model yet" : undefined}
        />
        <StatTile
          label="Predicted failures, 24 h"
          icon={TrendingDown}
          loading={loading}
          value={formatNumber(data?.predictions.predicted_failures_24h)}
          tone={data?.predictions.predicted_failures_24h ? "critical" : "default"}
          hint="Predicted RUL of 24 h or less"
          pending={data && !data.predictions.models_available ? "No trained model yet" : undefined}
        />
        <StatTile label="Maintenance cost" icon={Wallet} loading={loading} value={formatCurrency(data?.maintenance.cost)} hint={`${windowLabel} · simulated records`} />
        <StatTile label="Recorded downtime" icon={Timer} loading={loading} value={formatNumber(data?.maintenance.downtime_hours)} unit="h" hint={`${windowLabel} · simulated records`} />
        <StatTile label="Maintenance jobs" icon={ClipboardList} loading={loading} value={formatNumber(data?.maintenance.records)} hint={windowLabel} />
      </div>

      <div className="grid gap-3 xl:grid-cols-3">
        <Panel
          className="xl:col-span-2"
          title="Sensor activity"
          description={`Fleet-wide hourly ${metricMeta.label.toLowerCase()}`}
          action={
            <>
              {activity.data && <SourceBadge sources={activity.data.sources} />}
              <Tabs value={metric} onValueChange={(value) => setMetric(value as ActivityMetric)}>
                <TabsList className="h-7">
                  <TabsTrigger value="load" className="px-2 text-xs">Load</TabsTrigger>
                  <TabsTrigger value="vibration" className="px-2 text-xs">Vibration</TabsTrigger>
                  <TabsTrigger value="readings" className="px-2 text-xs">Readings</TabsTrigger>
                </TabsList>
              </Tabs>
              <Select value={hours} onValueChange={setHours}>
                <SelectTrigger size="sm" className="w-24" aria-label="Time range">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent align="end">
                  <SelectItem value="12">12 hours</SelectItem>
                  <SelectItem value="24">24 hours</SelectItem>
                  <SelectItem value="48">48 hours</SelectItem>
                </SelectContent>
              </Select>
            </>
          }
        >
          {activity.isPending ? (
            <Skeleton className="h-[240px] w-full" />
          ) : activity.error ? (
            <ErrorState error={activity.error} onRetry={() => activity.refetch()} />
          ) : activity.data.buckets.length === 0 ? (
            <EmptyState icon={Timer} title="No telemetry in this range" description="Seed the demo data or start the telemetry simulator." />
          ) : (
            <TimeSeriesChart
              height={240}
              label={metricMeta.label}
              unit={metricMeta.unit}
              digits={metricMeta.digits}
              showDate={Number(hours) > 24}
              data={activity.data.buckets.map((bucket) => ({
                ts: new Date(bucket.bucket).getTime(),
                value: bucket[metricMeta.key],
              }))}
            />
          )}
        </Panel>

        <Panel title="Fleet status" description="Operational state of every registered machine">
          {loading || !data ? (
            <Skeleton className="h-28 w-full" />
          ) : (
            <>
              <SegmentedBar items={data.by_status} colorFor={(key) => statusMeta(key).color} />
              <div className="mt-5 border-t border-border pt-4">
                <p className="mb-3 text-xs text-muted-foreground">Machines by facility</p>
                <RankedBars items={data.by_facility} color="var(--chart-5)" />
              </div>
            </>
          )}
        </Panel>
      </div>

      <div className="grid gap-3 lg:grid-cols-2 xl:grid-cols-3">
        <Panel title="Equipment mix" description="Registered machines by type">
          {loading || !data ? <Skeleton className="h-48 w-full" /> : <RankedBars items={data.by_equipment_type} />}
        </Panel>

        <Panel
          title="Maintenance activity"
          description={`Jobs completed, ${windowLabel}`}
          action={data && <SourceBadge sources={data.maintenance.data_sources} />}
        >
          {loading || !data ? (
            <Skeleton className="h-48 w-full" />
          ) : data.maintenance.records === 0 ? (
            <EmptyState icon={ClipboardList} title="No maintenance in this period" description="Choose a longer reporting period." />
          ) : (
            <>
              <SegmentedBar items={data.maintenance.by_kind} colorFor={(key) => KIND_COLORS[key] ?? "var(--chart-5)"} />
              <ul className="mt-5 divide-y divide-border border-t border-border">
                {data.recent_maintenance.slice(0, 4).map((record) => (
                  <li key={`${record.machine_code}-${record.performed_at}`} className="flex items-start gap-3 py-2.5 text-[13px]">
                    <Link href={`/machines/${record.machine_code}`} className="w-12 shrink-0 font-mono text-xs leading-5 text-primary hover:underline">
                      {record.machine_code}
                    </Link>
                    <span className="min-w-0 flex-1">
                      <span className="line-clamp-1">{record.summary}</span>
                      <span className="text-xs text-muted-foreground">
                        {titleCase(record.kind)} · {formatDate(record.performed_at)}
                      </span>
                    </span>
                  </li>
                ))}
              </ul>
            </>
          )}
        </Panel>

        <Panel title="Upcoming maintenance" description="By scheduled service date" className="lg:col-span-2 xl:col-span-1" bodyClassName="p-0">
          {loading || !data ? (
            <div className="p-4"><Skeleton className="h-48 w-full" /></div>
          ) : (
            <ul className="divide-y divide-border">
              {data.upcoming_maintenance.map((item) => (
                <li key={item.machine_code}>
                  <Link href={`/machines/${item.machine_code}`} className="flex items-center gap-3 px-4 py-2.5 text-[13px] transition-colors hover:bg-muted/40">
                    <span className="w-12 shrink-0 font-mono text-xs text-primary">{item.machine_code}</span>
                    <span className="min-w-0 flex-1">
                      <span className="block truncate">{item.machine_name}</span>
                      <span className="block truncate text-xs text-muted-foreground">
                        {item.equipment_label} · {item.facility_code}
                      </span>
                    </span>
                    <span className="shrink-0 text-right">
                      <span className={cn("block text-xs font-medium tabular", item.days_until < 0 ? "text-status-critical" : item.days_until <= 7 ? "text-status-warning" : "text-foreground")}>
                        {formatDueIn(item.days_until)}
                      </span>
                      <span className="block text-[11px] text-muted-foreground">{formatDate(item.due)}</span>
                    </span>
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </Panel>
      </div>

      {data?.predictions.models_available && risk.data && risk.data.length > 0 && (
        <div className="grid gap-3 xl:grid-cols-5">
          <Panel
            className="xl:col-span-3"
            title="Machine risk ranking"
            description="Highest predicted failure probability first"
            action={<Link href="/intelligence/failures" className="text-xs text-primary hover:underline">View all</Link>}
            bodyClassName="p-0"
          >
            <RiskTable rows={risk.data} limit={5} />
          </Panel>
          <div className="xl:col-span-2"><RiskTrendChart height={196} /></div>
        </div>
      )}

      {data && !data.predictions.models_available && (
        <Panel title="Predictive intelligence" description="Risk ranking, failure prediction trend and AI diagnoses">
          <EmptyState
            icon={Brain}
            className="py-4"
            title="No prediction models are trained yet"
            description="Machine risk ranking and the failure prediction trend appear here once the models are trained and scoring telemetry (python -m app.ml.pipeline all). Nothing is shown until real model outputs exist."
          />
        </Panel>
      )}
      <RecentDiagnoses />
      <GuidedDemo />
    </>
  );
}
