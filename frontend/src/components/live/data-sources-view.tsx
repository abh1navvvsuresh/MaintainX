"use client";

import { useQuery } from "@tanstack/react-query";
import { Database } from "lucide-react";
import Link from "next/link";

import { EmptyState, ErrorState, PageHeader, Panel } from "@/components/common/states";
import { SourceBadge } from "@/components/common/status";
import { MetricTile } from "@/components/intelligence/shared";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { api } from "@/lib/api";
import { formatDateTime, formatNumber, formatRelative } from "@/lib/format";

export function DataSourcesView() {
  const sources = useQuery({
    queryKey: ["telemetry", "sources"],
    queryFn: ({ signal }) => api.dataSources(signal),
    refetchInterval: 10_000,
  });
  const data = sources.data;
  const datasets = Object.entries(data?.datasets ?? {});

  return (
    <>
      <PageHeader title="Data Sources" description="Where telemetry comes from, how it reaches the platform and which benchmark datasets are installed." />
      {sources.isPending ? (
        <Skeleton className="h-80 w-full" />
      ) : sources.error || !data ? (
        <div className="surface-panel"><ErrorState error={sources.error} onRetry={() => sources.refetch()} /></div>
      ) : (
        <>
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <MetricTile label="Stream transport" value={data.stream.backend === "redis-streams" ? "Redis Streams" : data.stream.backend === "memory" ? "In-process queue" : "Disabled"} hint={data.stream.backend === "memory" ? "Set REDIS_URL to use Redis Streams" : undefined} />
            <MetricTile label="Simulator" value={data.stream.running ? "Running" : "Paused"} hint={<Link href="/live" className="text-primary hover:underline">Open Live Monitoring</Link>} />
            <MetricTile label="Last event ingested" value={data.stream.last_event_at ? formatRelative(data.stream.last_event_at) : "–"} />
            <MetricTile label="Stored readings" value={formatNumber(data.sources.reduce((sum, s) => sum + s.readings, 0))} />
          </div>

          <Panel title="Telemetry by source" description="Every reading is tagged with its origin" bodyClassName="p-0">
            <Table className="text-[13px]">
              <TableHeader>
                <TableRow className="hover:bg-transparent">
                  <TableHead className="pl-4">Source</TableHead>
                  <TableHead className="text-right">Readings</TableHead>
                  <TableHead className="text-right">Machines</TableHead>
                  <TableHead>First reading</TableHead>
                  <TableHead className="pr-4">Latest reading</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {data.sources.map((source) => (
                  <TableRow key={source.source}>
                    <TableCell className="pl-4"><SourceBadge sources={[source.source]} /></TableCell>
                    <TableCell className="text-right tabular">{formatNumber(source.readings)}</TableCell>
                    <TableCell className="text-right tabular">{source.machines}</TableCell>
                    <TableCell className="text-muted-foreground">{formatDateTime(source.first_at)}</TableCell>
                    <TableCell className="pr-4 text-muted-foreground">{formatDateTime(source.last_at)}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </Panel>

          <Panel title="Benchmark datasets" description="Downloaded by the training pipeline and verified by checksum" bodyClassName="p-0">
            {datasets.length === 0 ? (
              <EmptyState icon={Database} title="No datasets downloaded" description="Run python -m app.ml.pipeline all to download and train." />
            ) : (
              <Table className="text-[13px]">
                <TableHeader>
                  <TableRow className="hover:bg-transparent">
                    <TableHead className="pl-4">Dataset</TableHead>
                    <TableHead>Publisher</TableHead>
                    <TableHead className="text-right">Size</TableHead>
                    <TableHead>Version (SHA-256)</TableHead>
                    <TableHead className="pr-4">Downloaded</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {datasets.map(([key, dataset]) => (
                    <TableRow key={key}>
                      <TableCell className="pl-4 font-medium">{dataset.title}</TableCell>
                      <TableCell className="text-muted-foreground">{dataset.publisher}</TableCell>
                      <TableCell className="text-right tabular">{(dataset.bytes / 1_048_576).toFixed(1)} MB</TableCell>
                      <TableCell className="font-mono text-xs text-muted-foreground">{dataset.sha256.slice(0, 12)}</TableCell>
                      <TableCell className="pr-4 text-muted-foreground">{formatDateTime(dataset.downloaded_at)}</TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            )}
          </Panel>
        </>
      )}
    </>
  );
}
