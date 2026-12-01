"use client";

import { useQuery } from "@tanstack/react-query";
import { ArrowDown, ArrowUp, ChevronLeft, ChevronRight, LayoutGrid, List, Search, SearchX, X } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { EmptyState, ErrorState, PageHeader } from "@/components/common/states";
import { CriticalityBadge, SourceBadge, StatusBadge } from "@/components/common/status";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { api } from "@/lib/api";
import { DASH, formatDate, formatNumber } from "@/lib/format";
import { cn } from "@/lib/utils";
import type { Machine } from "@/types/api";

const ALL = "all";
const PAGE_SIZE = 12;

const STATUS_OPTIONS = [
  { value: "running", label: "Running" },
  { value: "idle", label: "Idle" },
  { value: "maintenance", label: "Under maintenance" },
  { value: "offline", label: "Offline" },
];
const RISK_OPTIONS = [
  { value: "critical", label: "Critical risk" },
  { value: "high", label: "High risk" },
  { value: "medium", label: "Medium risk" },
  { value: "low", label: "Low risk" },
];
const CRITICALITY_OPTIONS = [
  { value: "high", label: "High criticality" },
  { value: "medium", label: "Medium criticality" },
  { value: "low", label: "Low criticality" },
];

function useDebounced<T>(value: T, delay = 250): T {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setDebounced(value), delay);
    return () => clearTimeout(timer);
  }, [value, delay]);
  return debounced;
}

function FilterSelect({
  value,
  onChange,
  placeholder,
  options,
  className,
}: {
  value: string;
  onChange: (value: string) => void;
  placeholder: string;
  options: { value: string; label: string }[];
  className?: string;
}) {
  return (
    <Select value={value} onValueChange={onChange}>
      <SelectTrigger size="sm" className={cn("w-full sm:w-44", className)} aria-label={placeholder}>
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        <SelectItem value={ALL}>{placeholder}</SelectItem>
        {options.map((option) => (
          <SelectItem key={option.value} value={option.value}>
            {option.label}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}

function ModelValue({ value, suffix = "" }: { value: number | null | undefined; suffix?: string }) {
  if (value == null) {
    return (
      <Tooltip>
        <TooltipTrigger asChild>
          <span className="cursor-default text-muted-foreground/50">{DASH}</span>
        </TooltipTrigger>
        <TooltipContent>Not scored: no trained model applies to this machine&apos;s telemetry yet</TooltipContent>
      </Tooltip>
    );
  }
  return <span className="tabular">{value}{suffix}</span>;
}

function SortHeader({
  label,
  column,
  sort,
  order,
  onSort,
  className,
}: {
  label: string;
  column: string;
  sort: string;
  order: "asc" | "desc";
  onSort: (column: string) => void;
  className?: string;
}) {
  const active = sort === column;
  return (
    <TableHead className={className} aria-sort={active ? (order === "asc" ? "ascending" : "descending") : "none"}>
      <button onClick={() => onSort(column)} className={cn("-ml-1 inline-flex items-center gap-1 rounded px-1 py-0.5 hover:text-foreground", active && "text-foreground")}>
        {label}
        {active && (order === "asc" ? <ArrowUp className="size-3" /> : <ArrowDown className="size-3" />)}
      </button>
    </TableHead>
  );
}

function MachineCard({ machine }: { machine: Machine }) {
  const reading = machine.latest_reading;
  const sensors = [
    { label: "Temp", value: formatNumber(reading?.temperature_c, 1), unit: "°C" },
    { label: "Vibration", value: formatNumber(reading?.vibration_mm_s, 2), unit: "mm/s" },
    { label: "Pressure", value: formatNumber(reading?.pressure_bar, 1), unit: "bar" },
    { label: "Speed", value: formatNumber(reading?.speed_rpm == null ? null : Math.round(reading.speed_rpm)), unit: "rpm" },
  ];
  return (
    <Link href={`/machines/${machine.code}`} className="surface-panel group block p-4 outline-none transition-colors hover:border-primary/40 focus-visible:ring-2 focus-visible:ring-ring/60">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="font-mono text-xs text-primary">{machine.code}</p>
          <p className="mt-0.5 truncate text-sm font-medium">{machine.name}</p>
          <p className="truncate text-xs text-muted-foreground">
            {machine.equipment_label} · {machine.manufacturer} {machine.model}
          </p>
        </div>
        <CriticalityBadge value={machine.criticality} />
      </div>
      <div className="mt-3 flex items-center justify-between text-xs">
        <StatusBadge status={machine.status} />
        <span className="truncate pl-3 text-muted-foreground">{machine.facility.code} · {machine.location}</span>
      </div>
      <dl className="mt-3 grid grid-cols-4 gap-2 border-t border-border pt-3">
        {sensors.map((sensor) => (
          <div key={sensor.label}>
            <dt className="text-[10.5px] uppercase tracking-wide text-muted-foreground">{sensor.label}</dt>
            <dd className="mt-0.5 text-[13px] font-medium tabular">
              {sensor.value}
              <span className="ml-0.5 text-[10px] font-normal text-muted-foreground">{sensor.unit}</span>
            </dd>
          </div>
        ))}
      </dl>
      <p className="mt-3 flex justify-between text-[11px] text-muted-foreground">
        <span>Next service {formatDate(machine.next_maintenance_due)}</span>
        <span>Health {machine.prediction?.health_score ?? DASH}</span>
      </p>
    </Link>
  );
}

export function FleetView() {
  const router = useRouter();
  const [search, setSearch] = useState("");
  const [equipmentType, setEquipmentType] = useState(ALL);
  const [status, setStatus] = useState(ALL);
  const [facility, setFacility] = useState(ALL);
  const [criticality, setCriticality] = useState(ALL);
  const [risk, setRisk] = useState(ALL);
  const [sort, setSort] = useState("code");
  const [order, setOrder] = useState<"asc" | "desc">("asc");
  const [page, setPage] = useState(1);
  const [view, setView] = useState<"table" | "grid">("table");
  const debouncedSearch = useDebounced(search);

  const params = {
    search: debouncedSearch || undefined,
    equipment_type: equipmentType === ALL ? undefined : equipmentType,
    status: status === ALL ? undefined : status,
    facility_id: facility === ALL ? undefined : Number(facility),
    criticality: criticality === ALL ? undefined : criticality,
    risk: risk === ALL ? undefined : risk,
    sort,
    order,
    page,
    page_size: PAGE_SIZE,
  };

  const machines = useQuery({
    queryKey: ["machines", "list", params],
    queryFn: ({ signal }) => api.machines(params, signal),
    placeholderData: (previous) => previous,
  });
  const facilities = useQuery({ queryKey: ["facilities"], queryFn: ({ signal }) => api.facilities(signal), staleTime: Infinity });
  const equipmentTypes = useQuery({ queryKey: ["equipment-types"], queryFn: ({ signal }) => api.equipmentTypes(signal), staleTime: Infinity });

  // Any filter change returns to the first page.
  const withReset = <T,>(setter: (value: T) => void) => (value: T) => {
    setter(value);
    setPage(1);
  };
  const onSort = (column: string) => {
    if (sort === column) setOrder(order === "asc" ? "desc" : "asc");
    else {
      setSort(column);
      setOrder("asc");
    }
    setPage(1);
  };
  const filtersActive = !!search || [equipmentType, status, facility, criticality, risk].some((value) => value !== ALL);
  const clearFilters = () => {
    setSearch("");
    setEquipmentType(ALL);
    setStatus(ALL);
    setFacility(ALL);
    setCriticality(ALL);
    setRisk(ALL);
    setPage(1);
  };

  const data = machines.data;
  const pageCount = data ? Math.max(1, Math.ceil(data.total / PAGE_SIZE)) : 1;
  const sources = [...new Set((data?.items ?? []).flatMap((m) => (m.latest_reading ? [m.latest_reading.source] : [])))];
  const sortProps = { sort, order, onSort };

  return (
    <>
      <PageHeader
        title="Fleet Overview"
        description={data ? `${data.total} machine${data.total === 1 ? "" : "s"}${filtersActive ? " match the current filters" : " registered"}` : "All registered machines"}
        actions={
          <>
            <SourceBadge sources={sources} />
            <div className="flex rounded-md border border-border p-0.5" role="group" aria-label="View">
              <Button variant={view === "table" ? "secondary" : "ghost"} size="icon-sm" onClick={() => setView("table")} aria-label="Table view" aria-pressed={view === "table"}>
                <List />
              </Button>
              <Button variant={view === "grid" ? "secondary" : "ghost"} size="icon-sm" onClick={() => setView("grid")} aria-label="Grid view" aria-pressed={view === "grid"}>
                <LayoutGrid />
              </Button>
            </div>
          </>
        }
      />

      <div className="flex flex-wrap items-center gap-2">
        <div className="relative w-full sm:w-64">
          <Search className="pointer-events-none absolute left-2.5 top-1/2 size-3.5 -translate-y-1/2 text-muted-foreground" />
          <Input
            value={search}
            onChange={(event) => withReset(setSearch)(event.target.value)}
            placeholder="Search ID, name, model, location"
            className="h-7 pl-8 text-[13px]"
            aria-label="Search machines"
          />
        </div>
        <FilterSelect value={equipmentType} onChange={withReset(setEquipmentType)} placeholder="All equipment types" options={(equipmentTypes.data ?? []).map((t) => ({ value: t.key, label: t.label }))} />
        <FilterSelect value={status} onChange={withReset(setStatus)} placeholder="All statuses" options={STATUS_OPTIONS} />
        <FilterSelect value={facility} onChange={withReset(setFacility)} placeholder="All facilities" options={(facilities.data ?? []).map((f) => ({ value: String(f.id), label: f.name }))} className="sm:w-52" />
        <FilterSelect value={criticality} onChange={withReset(setCriticality)} placeholder="Any criticality" options={CRITICALITY_OPTIONS} />
        <FilterSelect value={risk} onChange={withReset(setRisk)} placeholder="Any predicted risk" options={RISK_OPTIONS} />
        {filtersActive && (
          <Button variant="ghost" size="sm" onClick={clearFilters}>
            <X /> Clear
          </Button>
        )}
      </div>

      {machines.error && !data ? (
        <div className="surface-panel"><ErrorState error={machines.error} onRetry={() => machines.refetch()} /></div>
      ) : machines.isPending ? (
        <div className="surface-panel space-y-2 p-4">
          {Array.from({ length: 8 }, (_, i) => <Skeleton key={i} className="h-9 w-full" />)}
        </div>
      ) : data && data.items.length === 0 ? (
        <div className="surface-panel">
          <EmptyState icon={SearchX} title="No machines match these filters" description="Try a different search term or clear the filters." action={<Button variant="outline" size="sm" onClick={clearFilters}>Clear filters</Button>} />
        </div>
      ) : data && view === "grid" ? (
        <div className={cn("grid gap-3 sm:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4", machines.isPlaceholderData && "opacity-60")}>
          {data.items.map((machine) => <MachineCard key={machine.id} machine={machine} />)}
        </div>
      ) : data ? (
        <div className={cn("surface-panel overflow-hidden", machines.isPlaceholderData && "opacity-60")}>
          <Table className="text-[13px]">
            <TableHeader>
              <TableRow className="hover:bg-transparent">
                <SortHeader label="ID" column="code" {...sortProps} />
                <SortHeader label="Machine" column="name" {...sortProps} />
                <SortHeader label="Type" column="equipment_type" {...sortProps} />
                <SortHeader label="Location" column="location" {...sortProps} />
                <SortHeader label="Status" column="status" {...sortProps} />
                <TableHead className="text-right">Health</TableHead>
                <TableHead className="text-right">Failure risk</TableHead>
                <TableHead className="text-right">RUL</TableHead>
                <TableHead className="text-right">Temp °C</TableHead>
                <TableHead className="text-right">Vib mm/s</TableHead>
                <TableHead className="text-right">Press bar</TableHead>
                <TableHead className="text-right">Speed rpm</TableHead>
                <TableHead>Last service</TableHead>
                <SortHeader label="Next service" column="next_maintenance_due" {...sortProps} />
              </TableRow>
            </TableHeader>
            <TableBody>
              {data.items.map((machine) => {
                const reading = machine.latest_reading;
                const prediction = machine.prediction;
                const overdue = machine.next_maintenance_due != null && new Date(machine.next_maintenance_due) < new Date(new Date().toDateString());
                return (
                  <TableRow key={machine.id} className="cursor-pointer" onClick={() => router.push(`/machines/${machine.code}`)}>
                    <TableCell>
                      <Link href={`/machines/${machine.code}`} className="font-mono text-xs text-primary hover:underline" onClick={(event) => event.stopPropagation()}>
                        {machine.code}
                      </Link>
                    </TableCell>
                    <TableCell>
                      <span className="block max-w-56 truncate font-medium">{machine.name}</span>
                      <span className="block max-w-56 truncate text-xs text-muted-foreground">{machine.manufacturer} {machine.model}</span>
                    </TableCell>
                    <TableCell className="text-muted-foreground">{machine.equipment_label}</TableCell>
                    <TableCell>
                      <span className="block">{machine.location}</span>
                      <span className="block text-xs text-muted-foreground">{machine.facility.code}</span>
                    </TableCell>
                    <TableCell><StatusBadge status={machine.status} /></TableCell>
                    <TableCell className="text-right"><ModelValue value={prediction?.health_score == null ? null : Math.round(prediction.health_score)} /></TableCell>
                    <TableCell className="text-right"><ModelValue value={prediction?.failure_probability == null ? null : Math.round(prediction.failure_probability * 100)} suffix="%" /></TableCell>
                    <TableCell className="text-right"><ModelValue value={prediction?.rul_hours == null ? null : Math.round(prediction.rul_hours)} suffix=" h" /></TableCell>
                    <TableCell className="text-right tabular">{formatNumber(reading?.temperature_c, 1)}</TableCell>
                    <TableCell className="text-right tabular">{formatNumber(reading?.vibration_mm_s, 2)}</TableCell>
                    <TableCell className="text-right tabular">{formatNumber(reading?.pressure_bar, 1)}</TableCell>
                    <TableCell className="text-right tabular">{formatNumber(reading?.speed_rpm == null ? null : Math.round(reading.speed_rpm))}</TableCell>
                    <TableCell className="whitespace-nowrap text-muted-foreground">{formatDate(machine.last_maintenance_at)}</TableCell>
                    <TableCell className={cn("whitespace-nowrap", overdue ? "text-status-critical" : "text-muted-foreground")}>
                      {formatDate(machine.next_maintenance_due)}
                      {overdue && <span className="ml-1.5 text-[11px]">overdue</span>}
                    </TableCell>
                  </TableRow>
                );
              })}
            </TableBody>
          </Table>
        </div>
      ) : null}

      {data && data.total > 0 && (
        <div className="flex items-center justify-between text-xs text-muted-foreground">
          <span className="tabular">
            {(data.page - 1) * PAGE_SIZE + 1}–{Math.min(data.page * PAGE_SIZE, data.total)} of {data.total}
          </span>
          <div className="flex items-center gap-2">
            <span className="tabular">Page {data.page} of {pageCount}</span>
            <Button variant="outline" size="icon-sm" disabled={page <= 1} onClick={() => setPage(page - 1)} aria-label="Previous page">
              <ChevronLeft />
            </Button>
            <Button variant="outline" size="icon-sm" disabled={page >= pageCount} onClick={() => setPage(page + 1)} aria-label="Next page">
              <ChevronRight />
            </Button>
          </div>
        </div>
      )}
    </>
  );
}
