"use client";

import { CalendarDays, ChevronLeft, ChevronRight, Cpu, History, Package, Pencil, Plus, Users } from "lucide-react";
import Link from "next/link";
import { useMemo, useState } from "react";

import { EmptyState, ErrorState, PageHeader } from "@/components/common/states";
import { CriticalityBadge, StatusBadge } from "@/components/common/status";
import { MachineLink, MetricTile } from "@/components/intelligence/shared";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { useApiAction, useApiQuery } from "@/hooks/use-api";
import { useHydrated } from "@/hooks/use-hydrated";
import { useCurrentUser } from "@/hooks/use-auth";
import { formatCurrency, formatDate, formatNumber, titleCase } from "@/lib/format";
import { cn } from "@/lib/utils";
import type { Facility, Machine, Page } from "@/types/api";
import type { CalendarEvent, ComponentItem, RepairRecord, SparePartItem, Technician } from "@/types/ops";

const MANAGERS = ["administrator", "operations_manager"];
const useIsManager = () => MANAGERS.includes(useCurrentUser().data?.role ?? "");

function Loading({ error, retry }: { error: unknown; retry: () => void }) {
  return error ? <div className="surface-panel"><ErrorState error={error} onRetry={retry} /></div> : <Skeleton className="h-72 w-full" />;
}

// ---------------------------------------------------------------- calendar

export function CalendarView() {
  // The current month is read only after hydration: prerendering must not depend on the clock.
  const hydrated = useHydrated();
  const [offset, setOffset] = useState(0);
  if (!hydrated) return <Skeleton className="h-96 w-full" />;
  const now = new Date();
  const month = new Date(now.getFullYear(), now.getMonth() + offset, 1);
  return <CalendarMonth month={month} setMonth={(d) => setOffset((d.getFullYear() - now.getFullYear()) * 12 + d.getMonth() - now.getMonth())} />;
}

function CalendarMonth({ month, setMonth }: { month: Date; setMonth: (d: Date) => void }) {
  const start = new Date(month.getFullYear(), month.getMonth(), 1 - ((month.getDay() + 6) % 7));
  const end = new Date(start); end.setDate(start.getDate() + 42);
  const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  const events = useApiQuery<CalendarEvent[]>(["maintenance", "calendar", iso(start)], "/maintenance/calendar", { start: iso(start), end: iso(end) }, { placeholderData: (p) => p });
  const byDay = useMemo(() => {
    const map: Record<string, CalendarEvent[]> = {};
    for (const e of events.data ?? []) {
      const key = e.kind === "work_order" ? iso(new Date(e.date)) : e.date.slice(0, 10);
      (map[key] ??= []).push(e);
    }
    return map;
  }, [events.data]);
  const days = Array.from({ length: 42 }, (_, i) => { const d = new Date(start); d.setDate(start.getDate() + i); return d; });
  const today = iso(new Date());

  return (
    <>
      <PageHeader title="Maintenance Calendar" description="Approved and proposed work orders, and schedule-based service due dates."
        actions={
          <div className="flex items-center gap-2">
            <Button variant="outline" size="icon-sm" aria-label="Previous month" onClick={() => setMonth(new Date(month.getFullYear(), month.getMonth() - 1, 1))}><ChevronLeft /></Button>
            <span className="w-36 text-center text-sm font-medium">{month.toLocaleDateString("en-GB", { month: "long", year: "numeric" })}</span>
            <Button variant="outline" size="icon-sm" aria-label="Next month" onClick={() => setMonth(new Date(month.getFullYear(), month.getMonth() + 1, 1))}><ChevronRight /></Button>
          </div>
        } />
      <div className="flex flex-wrap gap-4 text-xs text-muted-foreground">
        <span className="flex items-center gap-1.5"><span className="size-2 rounded-sm bg-[var(--chart-1)]" /> Work order</span>
        <span className="flex items-center gap-1.5"><span className="size-2 rounded-sm bg-[var(--status-warning)]" /> Awaiting approval</span>
        <span className="flex items-center gap-1.5"><span className="size-2 rounded-sm border border-border" /> Service due (by interval)</span>
      </div>
      {events.error ? <Loading error={events.error} retry={() => events.refetch()} /> : (
        <div className="surface-panel overflow-x-auto">
          <div className="grid min-w-[44rem] grid-cols-7 border-b border-border text-[11px] uppercase tracking-wide text-muted-foreground">
            {["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"].map((d) => <div key={d} className="px-2 py-1.5">{d}</div>)}
          </div>
          <div className="grid min-w-[44rem] grid-cols-7">
            {days.map((d) => {
              const key = iso(d);
              const inMonth = d.getMonth() === month.getMonth();
              return (
                <div key={key} className={cn("min-h-24 border-b border-r border-border p-1.5", !inMonth && "bg-muted/20")}>
                  <p className={cn("mb-1 text-[11px] tabular", key === today ? "font-semibold text-primary" : inMonth ? "text-muted-foreground" : "text-muted-foreground/40")}>{d.getDate()}</p>
                  <ul className="space-y-1">
                    {(byDay[key] ?? []).slice(0, 4).map((e) => (
                      <li key={`${e.kind}-${e.id}`}>
                        <Link href={e.kind === "work_order" ? `/work-orders/${e.id}` : `/machines/${e.machine_code}`}
                              className={cn("block truncate rounded px-1.5 py-0.5 text-[11px]",
                                e.kind === "service_due" ? "border border-border text-muted-foreground hover:text-foreground"
                                  : e.approval_status === "pending_approval" ? "bg-status-warning/15 text-status-warning" : "bg-primary/15 text-primary")}
                              title={`${e.code} ${e.machine_name}`}>
                          {e.kind === "work_order" ? `${new Date(e.date).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" })} ${e.machine_code}` : `${e.machine_code} service`}
                        </Link>
                      </li>
                    ))}
                    {(byDay[key]?.length ?? 0) > 4 && <li className="px-1.5 text-[10.5px] text-muted-foreground">+{byDay[key].length - 4} more</li>}
                  </ul>
                </div>
              );
            })}
          </div>
        </div>
      )}
      {events.data?.length === 0 && <EmptyState icon={CalendarDays} title="Nothing scheduled in these weeks" />}
    </>
  );
}

// ---------------------------------------------------------------- repair history

export function RepairsView() {
  const [kind, setKind] = useState("all");
  const [machine, setMachine] = useState("");
  const [page, setPage] = useState(1);
  const records = useApiQuery<{ total: number; page: number; page_size: number; items: RepairRecord[] }>(
    ["maintenance", "records", kind, machine, page], "/maintenance/records",
    { kind: kind === "all" ? undefined : kind, machine: machine || undefined, page, page_size: 20, days: 3650 }, { placeholderData: (p) => p });
  const pages = records.data ? Math.max(1, Math.ceil(records.data.total / 20)) : 1;
  return (
    <>
      <PageHeader title="Repair History" description="Every maintenance job with its outcome, replaced components and downtime." />
      <div className="flex flex-wrap items-center gap-2">
        <Input value={machine} onChange={(e) => { setMachine(e.target.value.toUpperCase()); setPage(1); }} placeholder="Machine ID, e.g. P-104" className="h-7 w-44 text-[13px]" aria-label="Machine" />
        <Select value={kind} onValueChange={(v) => { setKind(v); setPage(1); }}>
          <SelectTrigger size="sm" className="w-40" aria-label="Type"><SelectValue /></SelectTrigger>
          <SelectContent>{["all", "corrective", "preventive", "inspection"].map((k) => <SelectItem key={k} value={k}>{k === "all" ? "All types" : titleCase(k)}</SelectItem>)}</SelectContent>
        </Select>
      </div>
      {!records.data ? <Loading error={records.error} retry={() => records.refetch()} /> : records.data.items.length === 0 ? (
        <div className="surface-panel"><EmptyState icon={History} title="No repairs match" /></div>
      ) : (
        <div className="surface-panel overflow-hidden">
          <Table className="text-[13px]">
            <TableHeader><TableRow className="hover:bg-transparent">
              <TableHead className="pl-4">Date</TableHead><TableHead>Machine</TableHead><TableHead>Type</TableHead><TableHead>Summary</TableHead>
              <TableHead>Technician</TableHead><TableHead className="text-right">Downtime</TableHead><TableHead className="text-right">Cost</TableHead><TableHead className="pr-4">Source</TableHead>
            </TableRow></TableHeader>
            <TableBody>
              {records.data.items.map((r) => (
                <TableRow key={r.id}>
                  <TableCell className="whitespace-nowrap pl-4 text-muted-foreground">{formatDate(r.performed_at)}</TableCell>
                  <TableCell><MachineLink code={r.machine_code} /></TableCell>
                  <TableCell>{titleCase(r.kind)}</TableCell>
                  <TableCell className="max-w-md whitespace-normal">
                    {r.summary}
                    {r.work_order_id && <Link href={`/work-orders/${r.work_order_id}`} className="ml-2 font-mono text-[11px] text-primary hover:underline">{r.work_order_code}</Link>}
                    {r.observations && <span className="block text-xs text-muted-foreground">{r.observations}</span>}
                  </TableCell>
                  <TableCell className="text-muted-foreground">{r.technician ?? "–"}</TableCell>
                  <TableCell className="text-right tabular">{r.downtime_hours ?? "–"} h</TableCell>
                  <TableCell className="text-right tabular">{formatCurrency(r.cost)}</TableCell>
                  <TableCell className="pr-4 text-xs text-muted-foreground">{r.source === "work_order" ? "Work order" : titleCase(r.source)}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      )}
      {records.data && records.data.total > 20 && (
        <div className="flex items-center justify-end gap-2 text-xs text-muted-foreground">
          Page {page} of {pages}
          <Button variant="outline" size="icon-sm" disabled={page <= 1} onClick={() => setPage(page - 1)} aria-label="Previous page"><ChevronLeft /></Button>
          <Button variant="outline" size="icon-sm" disabled={page >= pages} onClick={() => setPage(page + 1)} aria-label="Next page"><ChevronRight /></Button>
        </div>
      )}
    </>
  );
}

// ---------------------------------------------------------------- technicians

export function TechniciansView() {
  const manager = useIsManager();
  const techs = useApiQuery<Technician[]>(["maintenance", "technicians"], "/maintenance/technicians");
  const facilities = useApiQuery<Facility[]>(["facilities"], "/facilities", undefined, { staleTime: Infinity });
  const update = useApiAction<{ id: number; is_available?: boolean; shift?: string }>("PATCH", (b) => `/maintenance/technicians/${b.id}`,
    { invalidate: [["maintenance", "technicians"]], success: "Technician updated" });
  const create = useApiAction<Record<string, unknown>>("POST", "/maintenance/technicians", { invalidate: [["maintenance", "technicians"]], success: "Technician added" });
  const [open, setOpen] = useState(false);
  const [form, setForm] = useState({ full_name: "", specialty: "", shift: "day", facility_id: "" });
  if (!techs.data) return <Loading error={techs.error} retry={() => techs.refetch()} />;
  const rows = techs.data;
  return (
    <>
      <PageHeader title="Technician Management" description="Skills, shifts, availability and current workload. The scheduler agent uses these to assign work."
        actions={manager && <Button size="sm" onClick={() => setOpen(true)}><Plus /> Add technician</Button>} />
      <div className="grid grid-cols-3 gap-3">
        <MetricTile label="Technicians" value={rows.length} />
        <MetricTile label="Available now" value={rows.filter((t) => t.is_available).length} />
        <MetricTile label="Open work orders" value={rows.reduce((s, t) => s + t.open_work_orders, 0)} />
      </div>
      <div className="surface-panel overflow-hidden">
        {rows.length === 0 ? <EmptyState icon={Users} title="No technicians" /> : (
          <Table className="text-[13px]">
            <TableHeader><TableRow className="hover:bg-transparent">
              <TableHead className="pl-4">Name</TableHead><TableHead>Specialty</TableHead><TableHead>Facility</TableHead><TableHead>Shift</TableHead>
              <TableHead className="text-right">Open work</TableHead><TableHead className="text-right">Scheduled hours</TableHead><TableHead className="text-right">Done (30 d)</TableHead><TableHead className="pr-4">Available</TableHead>
            </TableRow></TableHeader>
            <TableBody>
              {rows.map((t) => (
                <TableRow key={t.id}>
                  <TableCell className="pl-4 font-medium">{t.full_name}{t.has_login && <span className="ml-2 text-[11px] font-normal text-muted-foreground">has login</span>}</TableCell>
                  <TableCell>{t.specialty}</TableCell>
                  <TableCell className="text-muted-foreground">{t.facility ?? "–"}</TableCell>
                  <TableCell>
                    {manager ? (
                      <Select value={t.shift} onValueChange={(v) => update.mutate({ id: t.id, shift: v })}>
                        <SelectTrigger size="sm" className="h-7 w-24"><SelectValue /></SelectTrigger>
                        <SelectContent><SelectItem value="day">Day</SelectItem><SelectItem value="night">Night</SelectItem></SelectContent>
                      </Select>
                    ) : titleCase(t.shift)}
                  </TableCell>
                  <TableCell className="text-right tabular">{t.open_work_orders}</TableCell>
                  <TableCell className="text-right tabular">{t.scheduled_hours}</TableCell>
                  <TableCell className="text-right tabular">{t.completed_30d}</TableCell>
                  <TableCell className="pr-4">
                    <label className="flex items-center gap-2 text-xs">
                      <input type="checkbox" checked={t.is_available} disabled={!manager || update.isPending} onChange={(e) => update.mutate({ id: t.id, is_available: e.target.checked })} className="accent-[var(--primary)]" />
                      {t.is_available ? "Yes" : "No"}
                    </label>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      </div>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent>
          <DialogHeader><DialogTitle>Add technician</DialogTitle><DialogDescription>Technicians without a login can still be assigned work.</DialogDescription></DialogHeader>
          <div className="grid gap-3 sm:grid-cols-2">
            <div className="space-y-1.5 sm:col-span-2"><Label htmlFor="tn">Full name</Label><Input id="tn" value={form.full_name} onChange={(e) => setForm({ ...form, full_name: e.target.value })} /></div>
            <div className="space-y-1.5"><Label htmlFor="ts">Specialty</Label><Input id="ts" value={form.specialty} onChange={(e) => setForm({ ...form, specialty: e.target.value })} placeholder="Rotating equipment" /></div>
            <div className="space-y-1.5"><Label>Shift</Label>
              <Select value={form.shift} onValueChange={(v) => setForm({ ...form, shift: v })}><SelectTrigger className="w-full"><SelectValue /></SelectTrigger>
                <SelectContent><SelectItem value="day">Day</SelectItem><SelectItem value="night">Night</SelectItem></SelectContent></Select></div>
            <div className="space-y-1.5 sm:col-span-2"><Label>Facility</Label>
              <Select value={form.facility_id} onValueChange={(v) => setForm({ ...form, facility_id: v })}><SelectTrigger className="w-full"><SelectValue placeholder="Select" /></SelectTrigger>
                <SelectContent>{(facilities.data ?? []).map((f) => <SelectItem key={f.id} value={String(f.id)}>{f.name}</SelectItem>)}</SelectContent></Select></div>
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setOpen(false)}>Cancel</Button>
            <Button disabled={form.full_name.length < 2 || form.specialty.length < 2 || create.isPending}
                    onClick={() => create.mutate({ ...form, facility_id: form.facility_id ? Number(form.facility_id) : null }, { onSuccess: () => setOpen(false) })}>Add</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}

// ---------------------------------------------------------------- parts

export function PartsView() {
  const manager = useIsManager();
  const parts = useApiQuery<SparePartItem[]>(["maintenance", "parts"], "/maintenance/parts");
  const [adjusting, setAdjusting] = useState<SparePartItem | null>(null);
  const [delta, setDelta] = useState("1");
  const [reason, setReason] = useState("Delivery received");
  const adjust = useApiAction<{ id: number; delta: number; reason: string }>("POST", (b) => `/maintenance/parts/${b.id}/adjust`,
    { invalidate: [["maintenance", "parts"]], success: "Stock updated" });
  if (!parts.data) return <Loading error={parts.error} retry={() => parts.refetch()} />;
  const rows = parts.data;
  const value = rows.reduce((s, p) => s + (p.unit_cost ?? 0) * p.quantity_on_hand, 0);
  return (
    <>
      <PageHeader title="Spare Parts Inventory" description="Stock on hand, reorder points and parts reserved by open work orders." />
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <MetricTile label="Part numbers" value={rows.length} />
        <MetricTile label="At or below reorder level" value={rows.filter((p) => p.low_stock).length} />
        <MetricTile label="Out of stock" value={rows.filter((p) => p.quantity_on_hand === 0).length} />
        <MetricTile label="Stock value" value={formatCurrency(value)} hint="At unit cost (demo prices)" />
      </div>
      <div className="surface-panel overflow-hidden">
        {rows.length === 0 ? <EmptyState icon={Package} title="No parts" /> : (
          <Table className="text-[13px]">
            <TableHeader><TableRow className="hover:bg-transparent">
              <TableHead className="pl-4">Part</TableHead><TableHead>Fits</TableHead><TableHead className="text-right">On hand</TableHead><TableHead className="text-right">Reserved</TableHead>
              <TableHead className="text-right">Reorder at</TableHead><TableHead className="text-right">Lead time</TableHead><TableHead className="text-right">Unit cost</TableHead><TableHead className="pr-4" />
            </TableRow></TableHeader>
            <TableBody>
              {rows.map((p) => (
                <TableRow key={p.id}>
                  <TableCell className="pl-4"><span className="font-mono text-xs">{p.part_number}</span><span className="block">{p.name}</span></TableCell>
                  <TableCell className="max-w-56 whitespace-normal text-xs text-muted-foreground">{p.compatible.join(", ")}</TableCell>
                  <TableCell className={cn("text-right font-medium tabular", p.quantity_on_hand === 0 ? "text-status-critical" : p.low_stock && "text-status-warning")}>{p.quantity_on_hand}</TableCell>
                  <TableCell className="text-right tabular text-muted-foreground">{p.reserved || "–"}</TableCell>
                  <TableCell className="text-right tabular text-muted-foreground">{p.reorder_level}</TableCell>
                  <TableCell className="text-right tabular text-muted-foreground">{p.lead_time_days ?? "–"} d</TableCell>
                  <TableCell className="text-right tabular">{formatCurrency(p.unit_cost)}</TableCell>
                  <TableCell className="pr-4 text-right">{manager && <Button variant="ghost" size="sm" onClick={() => setAdjusting(p)}>Adjust</Button>}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      </div>
      <Dialog open={!!adjusting} onOpenChange={(o) => !o && setAdjusting(null)}>
        <DialogContent>
          <DialogHeader><DialogTitle>Adjust stock: {adjusting?.part_number}</DialogTitle><DialogDescription>On hand now: {adjusting?.quantity_on_hand}. Use a negative number to remove stock.</DialogDescription></DialogHeader>
          <div className="grid gap-3 sm:grid-cols-2">
            <div className="space-y-1.5"><Label htmlFor="delta">Change</Label><Input id="delta" type="number" value={delta} onChange={(e) => setDelta(e.target.value)} /></div>
            <div className="space-y-1.5"><Label htmlFor="reason">Reason</Label><Input id="reason" value={reason} onChange={(e) => setReason(e.target.value)} /></div>
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setAdjusting(null)}>Cancel</Button>
            <Button disabled={!Number(delta) || reason.length < 2 || adjust.isPending}
                    onClick={() => adjusting && adjust.mutate({ id: adjusting.id, delta: Number(delta), reason }, { onSuccess: () => setAdjusting(null) })}>Apply</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}

// ---------------------------------------------------------------- components

export function ComponentsView() {
  const [filter, setFilter] = useState("");
  const components = useApiQuery<ComponentItem[]>(["maintenance", "components"], "/maintenance/components");
  if (!components.data) return <Loading error={components.error} retry={() => components.refetch()} />;
  const rows = components.data.filter((c) => !filter || `${c.machine_code} ${c.name} ${c.category}`.toLowerCase().includes(filter.toLowerCase()))
    .sort((a, b) => (b.life_used ?? 0) - (a.life_used ?? 0));
  return (
    <>
      <PageHeader title="Components" description="Every tracked component, sorted by how much of its rated life has been used." />
      <Input value={filter} onChange={(e) => setFilter(e.target.value)} placeholder="Filter by machine or component" className="h-7 w-64 text-[13px]" aria-label="Filter" />
      <div className="surface-panel overflow-hidden">
        {rows.length === 0 ? <EmptyState icon={Cpu} title="No components match" /> : (
          <Table className="text-[13px]">
            <TableHeader><TableRow className="hover:bg-transparent">
              <TableHead className="pl-4">Machine</TableHead><TableHead>Component</TableHead><TableHead>Part no.</TableHead>
              <TableHead className="text-right">Hours in service</TableHead><TableHead className="text-right">Rated life</TableHead><TableHead className="pr-4">Life used</TableHead>
            </TableRow></TableHeader>
            <TableBody>
              {rows.map((c) => (
                <TableRow key={c.id}>
                  <TableCell className="pl-4"><MachineLink code={c.machine_code} /><span className="ml-2 hidden text-muted-foreground xl:inline">{c.machine_name}</span></TableCell>
                  <TableCell>{c.name}</TableCell>
                  <TableCell className="font-mono text-xs text-muted-foreground">{c.part_number ?? "–"}</TableCell>
                  <TableCell className="text-right tabular">{formatNumber(c.hours_in_service)}<span className="block text-[10.5px] text-muted-foreground">since {c.since}</span></TableCell>
                  <TableCell className="text-right tabular text-muted-foreground">{formatNumber(c.expected_life_hours)}</TableCell>
                  <TableCell className="pr-4">
                    {c.life_used == null ? "–" : (
                      <span className="flex items-center gap-2">
                        <span className="block h-1.5 w-24 rounded-sm bg-muted/70"><span className="block h-full rounded-sm" style={{ width: `${Math.min(100, c.life_used * 100)}%`, background: c.life_used >= 1 ? "var(--status-critical)" : c.life_used >= 0.8 ? "var(--status-warning)" : "var(--chart-1)" }} /></span>
                        <span className="tabular text-xs">{Math.round(c.life_used * 100)}%</span>
                      </span>
                    )}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      </div>
      <p className="text-xs text-muted-foreground">Hours are calendar hours since installation or the last recorded replacement; operating hours are not metered, so this overstates use for idle machines.</p>
    </>
  );
}

// ---------------------------------------------------------------- asset registry

export function AssetsView() {
  const manager = useIsManager();
  const machines = useApiQuery<Page<Machine>>(["machines", "registry"], "/machines", { page_size: 100 });
  const facilities = useApiQuery<Facility[]>(["facilities"], "/facilities", undefined, { staleTime: Infinity });
  const types = useApiQuery<{ key: string; label: string }[]>(["equipment-types"], "/equipment-types", undefined, { staleTime: Infinity });
  const [editing, setEditing] = useState<Machine | null>(null);
  const [creating, setCreating] = useState(false);
  const [form, setForm] = useState<Record<string, string>>({});
  const update = useApiAction<Record<string, unknown>>("PATCH", () => `/maintenance/machines/${editing?.code}`, { invalidate: [["machines"], ["dashboard"]], success: "Machine updated" });
  const create = useApiAction<Record<string, unknown>>("POST", "/machines", { invalidate: [["machines"], ["dashboard"]], success: "Machine registered" });
  const set = (k: string) => (v: string) => setForm((f) => ({ ...f, [k]: v }));
  if (!machines.data) return <Loading error={machines.error} retry={() => machines.refetch()} />;

  const openEdit = (m: Machine) => {
    setEditing(m);
    setForm({ name: m.name, location: m.location, criticality: m.criticality, status: m.status });
  };
  return (
    <>
      <PageHeader title="Asset Registry" description="Register machines and maintain their metadata."
        actions={manager && <Button size="sm" onClick={() => { setForm({ criticality: "medium", status: "idle" }); setCreating(true); }}><Plus /> Register machine</Button>} />
      <div className="surface-panel overflow-hidden">
        <Table className="text-[13px]">
          <TableHeader><TableRow className="hover:bg-transparent">
            <TableHead className="pl-4">ID</TableHead><TableHead>Name</TableHead><TableHead>Type</TableHead><TableHead>Make and model</TableHead>
            <TableHead>Facility · location</TableHead><TableHead>Status</TableHead><TableHead>Criticality</TableHead><TableHead className="pr-4" />
          </TableRow></TableHeader>
          <TableBody>
            {machines.data.items.map((m) => (
              <TableRow key={m.id}>
                <TableCell className="pl-4"><MachineLink code={m.code} /></TableCell>
                <TableCell>{m.name}</TableCell>
                <TableCell className="text-muted-foreground">{m.equipment_label}</TableCell>
                <TableCell className="text-muted-foreground">{m.manufacturer} {m.model}</TableCell>
                <TableCell className="text-muted-foreground">{m.facility.code} · {m.location}</TableCell>
                <TableCell><StatusBadge status={m.status} /></TableCell>
                <TableCell><CriticalityBadge value={m.criticality} /></TableCell>
                <TableCell className="pr-4 text-right">{manager && <Button variant="ghost" size="icon-sm" aria-label={`Edit ${m.code}`} onClick={() => openEdit(m)}><Pencil /></Button>}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>
      <Dialog open={!!editing || creating} onOpenChange={(o) => { if (!o) { setEditing(null); setCreating(false); } }}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{creating ? "Register machine" : `Edit ${editing?.code}`}</DialogTitle>
            <DialogDescription>{creating ? "New machines have no telemetry or predictions until data arrives." : "Changes are recorded in the audit log."}</DialogDescription>
          </DialogHeader>
          <div className="grid gap-3 sm:grid-cols-2">
            {creating && <>
              <div className="space-y-1.5"><Label htmlFor="mc">Machine ID</Label><Input id="mc" value={form.code ?? ""} onChange={(e) => set("code")(e.target.value.toUpperCase())} placeholder="P-120" /></div>
              <div className="space-y-1.5"><Label>Type</Label>
                <Select value={form.equipment_type ?? ""} onValueChange={set("equipment_type")}><SelectTrigger className="w-full"><SelectValue placeholder="Select" /></SelectTrigger>
                  <SelectContent>{(types.data ?? []).map((t) => <SelectItem key={t.key} value={t.key}>{t.label}</SelectItem>)}</SelectContent></Select></div>
              <div className="space-y-1.5"><Label htmlFor="mm">Manufacturer</Label><Input id="mm" value={form.manufacturer ?? ""} onChange={(e) => set("manufacturer")(e.target.value)} /></div>
              <div className="space-y-1.5"><Label htmlFor="mo">Model</Label><Input id="mo" value={form.model ?? ""} onChange={(e) => set("model")(e.target.value)} /></div>
              <div className="space-y-1.5 sm:col-span-2"><Label>Facility</Label>
                <Select value={form.facility_id ?? ""} onValueChange={set("facility_id")}><SelectTrigger className="w-full"><SelectValue placeholder="Select" /></SelectTrigger>
                  <SelectContent>{(facilities.data ?? []).map((f) => <SelectItem key={f.id} value={String(f.id)}>{f.name}</SelectItem>)}</SelectContent></Select></div>
            </>}
            <div className="space-y-1.5"><Label htmlFor="mn">Name</Label><Input id="mn" value={form.name ?? ""} onChange={(e) => set("name")(e.target.value)} /></div>
            <div className="space-y-1.5"><Label htmlFor="ml">Location</Label><Input id="ml" value={form.location ?? ""} onChange={(e) => set("location")(e.target.value)} /></div>
            <div className="space-y-1.5"><Label>Criticality</Label>
              <Select value={form.criticality} onValueChange={set("criticality")}><SelectTrigger className="w-full"><SelectValue /></SelectTrigger>
                <SelectContent>{["low", "medium", "high"].map((c) => <SelectItem key={c} value={c}>{titleCase(c)}</SelectItem>)}</SelectContent></Select></div>
            <div className="space-y-1.5"><Label>Status</Label>
              <Select value={form.status} onValueChange={set("status")}><SelectTrigger className="w-full"><SelectValue /></SelectTrigger>
                <SelectContent>{["running", "idle", "maintenance", "offline"].map((c) => <SelectItem key={c} value={c}>{titleCase(c)}</SelectItem>)}</SelectContent></Select></div>
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => { setEditing(null); setCreating(false); }}>Cancel</Button>
            {creating ? (
              <Button disabled={create.isPending || !form.code || !form.equipment_type || !form.facility_id || !form.name || !form.manufacturer || !form.model || !form.location}
                      onClick={() => create.mutate({ ...form, facility_id: Number(form.facility_id) }, { onSuccess: () => setCreating(false) })}>Register</Button>
            ) : (
              <Button disabled={update.isPending} onClick={() => update.mutate({ name: form.name, location: form.location, criticality: form.criticality, status: form.status }, { onSuccess: () => setEditing(null) })}>Save</Button>
            )}
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}
