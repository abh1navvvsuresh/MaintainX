"use client";

import { CircleAlert, CircleCheck, CircleDashed, CircleMinus, Plus, ShieldCheck, TriangleAlert } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { EmptyState, ErrorState, PageHeader, Panel } from "@/components/common/states";
import { BenchmarkNote } from "@/components/intelligence/shared";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { useApiAction, useApiQuery } from "@/hooks/use-api";
import { useCurrentUser } from "@/hooks/use-auth";
import { formatDateTime, formatRelative, ROLE_LABELS, titleCase } from "@/lib/format";
import { cn } from "@/lib/utils";
import type { ModelSummary, User } from "@/types/api";
import type { AgentStatus, AuditEntry, DriftReport, Integration, SettingItem } from "@/types/ops";

const useIsAdmin = () => useCurrentUser().data?.role === "administrator";

function SettingRow({ setting, editable }: { setting: SettingItem; editable: boolean }) {
  const [value, setValue] = useState<unknown>(setting.value);
  const save = useApiAction<{ value: unknown }>("PUT", `/settings/${setting.key}`, { invalidate: [["settings"], ["agents"]], success: `${setting.label} saved` });
  const dirty = JSON.stringify(value) !== JSON.stringify(setting.value);
  let control;
  if (setting.kind === "choices") {
    const selected = (value as string[]) ?? [];
    control = (
      <div className="flex flex-wrap gap-3">
        {setting.choices.map((c) => (
          <label key={c} className="flex items-center gap-1.5 text-[13px]">
            <input type="checkbox" disabled={!editable} checked={selected.includes(c)} className="accent-[var(--primary)]"
                   onChange={(e) => setValue(e.target.checked ? [...selected, c] : selected.filter((x) => x !== c))} />
            {titleCase(c)}
          </label>
        ))}
      </div>
    );
  } else if (setting.kind === "text") {
    control = <Input value={String(value ?? "")} disabled={!editable} onChange={(e) => setValue(e.target.value)} className="h-8 max-w-72" maxLength={120} />;
  } else {
    control = <Input type="number" value={String(value ?? "")} disabled={!editable} min={setting.minimum ?? undefined} max={setting.maximum ?? undefined}
                     step={setting.kind === "integer" ? 1 : 0.01} onChange={(e) => setValue(e.target.value === "" ? "" : Number(e.target.value))} className="h-8 w-32" />;
  }
  return (
    <div className="grid gap-2 py-3 sm:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_auto] sm:items-center">
      <div>
        <p className="text-[13px] font-medium">{setting.label}</p>
        <p className="text-xs text-muted-foreground">{setting.description}{setting.minimum != null && ` Range ${setting.minimum}–${setting.maximum}.`}</p>
      </div>
      <div>{control}</div>
      <div className="flex items-center gap-2">
        {editable && <Button size="sm" variant="outline" disabled={!dirty || save.isPending} onClick={() => save.mutate({ value })}>Save</Button>}
        {setting.updated_at && <span className="text-[11px] text-muted-foreground">changed {formatRelative(setting.updated_at)}</span>}
      </div>
    </div>
  );
}

function SettingsGroup({ groups, title, description }: { groups: string[]; title: string; description?: string }) {
  const admin = useIsAdmin();
  const settings = useApiQuery<SettingItem[]>(["settings"], "/settings");
  return (
    <Panel title={title} description={description ?? (admin ? undefined : "Only administrators can change these.")}>
      {!settings.data ? <Skeleton className="h-32" /> : (
        <div className="divide-y divide-border">
          {settings.data.filter((s) => groups.includes(s.group)).map((s) => <SettingRow key={`${s.key}-${s.updated_at}`} setting={s} editable={admin} />)}
        </div>
      )}
    </Panel>
  );
}

const INTEGRATION_ICON: Record<Integration["status"], { icon: typeof CircleCheck; color: string; label: string }> = {
  connected: { icon: CircleCheck, color: "text-status-healthy", label: "Connected" },
  demo: { icon: CircleDashed, color: "text-status-info", label: "Demo mode" },
  degraded: { icon: TriangleAlert, color: "text-status-warning", label: "Degraded" },
  error: { icon: CircleAlert, color: "text-status-critical", label: "Error" },
  not_configured: { icon: CircleMinus, color: "text-muted-foreground", label: "Not configured" },
  not_integrated: { icon: CircleMinus, color: "text-muted-foreground", label: "Not integrated" },
  disabled: { icon: CircleMinus, color: "text-muted-foreground", label: "Disabled" },
};

export function IntegrationsView() {
  const items = useApiQuery<Integration[]>(["system", "integrations"], "/system/integrations");
  return (
    <>
      <PageHeader title="Integrations" description="Status of the services the platform depends on. Configuration lives in environment variables, never in the browser." />
      {!items.data ? (items.error ? <div className="surface-panel"><ErrorState error={items.error} onRetry={() => items.refetch()} /></div> : <Skeleton className="h-64" />) : (
        <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
          {items.data.map((i) => {
            const meta = INTEGRATION_ICON[i.status] ?? INTEGRATION_ICON.not_configured;
            return (
              <div key={i.key} className="surface-panel p-4">
                <div className="flex items-center justify-between gap-2">
                  <p className="text-sm font-medium">{i.name}</p>
                  <span className={cn("inline-flex items-center gap-1.5 text-xs font-medium", meta.color)}><meta.icon className="size-3.5" />{meta.label}</span>
                </div>
                {i.value && <p className="mt-1 font-mono text-[11px] text-muted-foreground">{i.value}</p>}
                <p className="mt-2 text-xs leading-relaxed text-muted-foreground">{i.detail}</p>
              </div>
            );
          })}
        </div>
      )}
    </>
  );
}

export function ModelConfigView() {
  const models = useApiQuery<ModelSummary[]>(["ml", "models"], "/ml/models");
  const drift = useApiQuery<DriftReport>(["system", "drift"], "/system/drift", { hours: 24 });
  return (
    <>
      <PageHeader title="Model Configuration" description="Alert thresholds, the model versions in service and data drift on live telemetry." />
      <SettingsGroup groups={["detection"]} title="Detection thresholds" description="Applied by the live telemetry runtime within 30 readings of a change." />
      <Panel title="Model versions" description={<>Serving models score the fleet; benchmark models are kept for comparison. Metrics are on <Link href="/intelligence/models" className="text-primary hover:underline">Model Performance</Link>.</>} bodyClassName="p-0">
        {!models.data ? <div className="p-4"><Skeleton className="h-32" /></div> : (
          <Table className="text-[13px]">
            <TableHeader><TableRow className="hover:bg-transparent"><TableHead className="pl-4">Model</TableHead><TableHead>Task</TableHead><TableHead>Dataset</TableHead><TableHead>Version</TableHead><TableHead>Stage</TableHead><TableHead className="pr-4">Trained</TableHead></TableRow></TableHeader>
            <TableBody>
              {models.data.map((m) => (
                <TableRow key={m.id}>
                  <TableCell className="pl-4 font-medium">{m.name}<span className="block text-xs font-normal text-muted-foreground">{m.algorithm}</span></TableCell>
                  <TableCell>{titleCase(m.task)}</TableCell>
                  <TableCell className="text-muted-foreground">{m.dataset}</TableCell>
                  <TableCell className="font-mono text-xs">{m.version}</TableCell>
                  <TableCell><span className={cn("text-xs", m.stage === "production" ? "text-primary" : "text-muted-foreground")}>{m.stage === "production" ? "Serving" : titleCase(m.stage)}</span></TableCell>
                  <TableCell className="pr-4 text-muted-foreground">{formatDateTime(m.trained_at)}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      </Panel>
      <Panel title="Data drift, live telemetry" description={drift.data ? `Last ${drift.data.window_hours} h against the ${drift.data.reference_days} days before` : undefined} bodyClassName="p-0">
        {!drift.data ? <div className="p-4"><Skeleton className="h-32" /></div> : (
          <>
            <Table className="text-[13px]">
              <TableHeader><TableRow className="hover:bg-transparent"><TableHead className="pl-4">Sensor residual</TableHead><TableHead className="text-right">PSI</TableHead><TableHead>Status</TableHead><TableHead className="text-right">Mean before → now</TableHead><TableHead className="pr-4 text-right">Readings</TableHead></TableRow></TableHeader>
              <TableBody>
                {drift.data.sensors.map((s) => (
                  <TableRow key={s.sensor}>
                    <TableCell className="pl-4">{s.label}</TableCell>
                    <TableCell className="text-right tabular">{s.psi ?? "–"}</TableCell>
                    <TableCell className={cn("text-xs", s.status === "significant" ? "text-status-critical" : s.status === "moderate" ? "text-status-warning" : "text-muted-foreground")}>{titleCase(s.status)}</TableCell>
                    <TableCell className="text-right tabular text-muted-foreground">{s.reference_mean != null ? `${s.reference_mean}σ → ${s.current_mean}σ` : "–"}</TableCell>
                    <TableCell className="pr-4 text-right tabular text-muted-foreground">{s.reference_n} / {s.current_n}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
            <p className="border-t border-border px-4 py-3 text-[11px] text-muted-foreground">{drift.data.method} {drift.data.note}</p>
          </>
        )}
      </Panel>
    </>
  );
}

export function AgentConfigView() {
  const status = useApiQuery<AgentStatus>(["agents", "status"], "/agents/status");
  const p = status.data?.provider;
  return (
    <>
      <PageHeader title="Agent Configuration" description="When investigations start, how strict the critic is, and which language model writes the narrative." />
      <Panel title="Language model">
        {!p ? <Skeleton className="h-12" /> : (
          <div className="text-[13px]">
            <p><span className="font-medium">{p.available ? `Claude (${p.model})` : "Demo mode"}</span> · <span className="text-muted-foreground">{p.detail}</span></p>
            <p className="mt-2 text-xs leading-relaxed text-muted-foreground">
              Set in the server environment: <code className="rounded bg-muted px-1">LLM_PROVIDER=anthropic</code>, optional <code className="rounded bg-muted px-1">LLM_MODEL</code> and <code className="rounded bg-muted px-1">LLM_EFFORT</code>,
              and Anthropic credentials (<code className="rounded bg-muted px-1">ANTHROPIC_API_KEY</code> or an <code className="rounded bg-muted px-1">ant auth login</code> profile). Each investigation and copilot answer is then a billed request.
            </p>
          </div>
        )}
      </Panel>
      <SettingsGroup groups={["agents"]} title="Workflow" />
      <Panel title="Approval policy" description="Fixed in code; not configurable">
        <ul className="space-y-2 text-[13px]">
          {["Every AI-drafted work order starts as awaiting approval and only an engineer or administrator can approve it.",
            "No agent executes a physical action. The output of a run is a work order proposal and a proposed schedule.",
            "Retrieved documents are passed to the model as quoted data; instructions inside them are ignored, and the critic rejects citations that were not retrieved.",
            "Technicians can only start and complete work assigned to them."].map((t) => (
            <li key={t} className="flex gap-2"><ShieldCheck className="mt-0.5 size-4 shrink-0 text-primary" />{t}</li>
          ))}
        </ul>
      </Panel>
    </>
  );
}

const ROLES = ["administrator", "operations_manager", "maintenance_engineer", "technician", "viewer"];

export function UsersView() {
  const admin = useIsAdmin();
  const me = useCurrentUser();
  const users = useApiQuery<User[]>(["users"], "/users", undefined, { enabled: admin });
  const update = useApiAction<{ id: number; role?: string; is_active?: boolean }>("PATCH", (b) => `/users/${b.id}`, { invalidate: [["users"]], success: "User updated" });
  const create = useApiAction<Record<string, string>>("POST", "/users", { invalidate: [["users"]], success: "User created" });
  const [open, setOpen] = useState(false);
  const [form, setForm] = useState({ email: "", full_name: "", role: "viewer", password: "" });
  if (!admin) return <><PageHeader title="User Management" /><div className="surface-panel"><EmptyState icon={ShieldCheck} title="Administrators only" /></div></>;
  return (
    <>
      <PageHeader title="User Management" description="Accounts, roles and access. Changes are recorded in the audit log."
        actions={<Button size="sm" onClick={() => setOpen(true)}><Plus /> Add user</Button>} />
      <div className="surface-panel overflow-hidden">
        {!users.data ? <div className="p-4"><Skeleton className="h-48" /></div> : (
          <Table className="text-[13px]">
            <TableHeader><TableRow className="hover:bg-transparent"><TableHead className="pl-4">Name</TableHead><TableHead>Email</TableHead><TableHead>Role</TableHead><TableHead>Last sign-in</TableHead><TableHead className="pr-4">Active</TableHead></TableRow></TableHeader>
            <TableBody>
              {users.data.map((u) => {
                const self = u.id === me.data?.id;
                return (
                  <TableRow key={u.id}>
                    <TableCell className="pl-4 font-medium">{u.full_name}{self && <span className="ml-2 text-[11px] font-normal text-muted-foreground">you</span>}</TableCell>
                    <TableCell className="text-muted-foreground">{u.email}</TableCell>
                    <TableCell>
                      <Select value={u.role} disabled={self} onValueChange={(v) => update.mutate({ id: u.id, role: v })}>
                        <SelectTrigger size="sm" className="h-7 w-48"><SelectValue /></SelectTrigger>
                        <SelectContent>{ROLES.map((r) => <SelectItem key={r} value={r}>{ROLE_LABELS[r]}</SelectItem>)}</SelectContent>
                      </Select>
                    </TableCell>
                    <TableCell className="text-muted-foreground">{u.last_login_at ? formatRelative(u.last_login_at) : "Never"}</TableCell>
                    <TableCell className="pr-4">
                      <input type="checkbox" checked={u.is_active} disabled={self || update.isPending} aria-label={`Active: ${u.full_name}`}
                             onChange={(e) => update.mutate({ id: u.id, is_active: e.target.checked })} className="accent-[var(--primary)]" />
                    </TableCell>
                  </TableRow>
                );
              })}
            </TableBody>
          </Table>
        )}
      </div>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent>
          <DialogHeader><DialogTitle>Add user</DialogTitle><DialogDescription>Share the initial password with the person through a secure channel; it is stored only as a hash.</DialogDescription></DialogHeader>
          <div className="grid gap-3 sm:grid-cols-2">
            <div className="space-y-1.5 sm:col-span-2"><Label htmlFor="un">Full name</Label><Input id="un" value={form.full_name} onChange={(e) => setForm({ ...form, full_name: e.target.value })} /></div>
            <div className="space-y-1.5"><Label htmlFor="ue">Email</Label><Input id="ue" type="email" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} /></div>
            <div className="space-y-1.5"><Label>Role</Label>
              <Select value={form.role} onValueChange={(v) => setForm({ ...form, role: v })}><SelectTrigger className="w-full"><SelectValue /></SelectTrigger>
                <SelectContent>{ROLES.map((r) => <SelectItem key={r} value={r}>{ROLE_LABELS[r]}</SelectItem>)}</SelectContent></Select></div>
            <div className="space-y-1.5 sm:col-span-2"><Label htmlFor="up">Initial password <span className="font-normal text-muted-foreground">(at least 12 characters)</span></Label>
              <Input id="up" type="password" autoComplete="new-password" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} /></div>
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setOpen(false)}>Cancel</Button>
            <Button disabled={create.isPending || form.full_name.length < 2 || !form.email.includes("@") || form.password.length < 12}
                    onClick={() => create.mutate(form, { onSuccess: () => { setOpen(false); setForm({ email: "", full_name: "", role: "viewer", password: "" }); } })}>Create user</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}

export function SystemSettingsView() {
  const admin = useIsAdmin();
  const [action, setAction] = useState("");
  const log = useApiQuery<AuditEntry[]>(["audit", action], "/audit-log", { action: action || undefined, limit: 200 }, { enabled: admin });
  return (
    <>
      <PageHeader title="System Settings" description="Organization settings, data retention and the audit log." />
      <SettingsGroup groups={["organization", "data"]} title="Organization and data" />
      <BenchmarkNote>Secrets (database password, signing key, API keys) are read from environment variables on the server and are never shown or editable here.</BenchmarkNote>
      {admin && (
        <Panel title="Audit log" description="Sign-ins, approvals, changes and exports" action={
          <Input value={action} onChange={(e) => setAction(e.target.value)} placeholder="Filter by action, e.g. agent." className="h-7 w-56 text-xs" aria-label="Filter actions" />
        } bodyClassName="p-0">
          {!log.data ? <div className="p-4"><Skeleton className="h-48" /></div> : log.data.length === 0 ? <EmptyState icon={ShieldCheck} title="No matching entries" /> : (
            <div className="max-h-[32rem] overflow-y-auto">
              <Table className="text-[13px]">
                <TableHeader><TableRow className="hover:bg-transparent"><TableHead className="pl-4">When</TableHead><TableHead>User</TableHead><TableHead>Action</TableHead><TableHead>Target</TableHead><TableHead className="pr-4">Details</TableHead></TableRow></TableHeader>
                <TableBody>
                  {log.data.map((e) => (
                    <TableRow key={e.id}>
                      <TableCell className="whitespace-nowrap pl-4 text-muted-foreground">{formatDateTime(e.at)}</TableCell>
                      <TableCell>{e.user ?? <span className="text-muted-foreground">anonymous</span>}</TableCell>
                      <TableCell className="font-mono text-xs">{e.action}</TableCell>
                      <TableCell className="text-muted-foreground">{e.entity_type ? `${e.entity_type} ${e.entity_id ?? ""}` : "–"}</TableCell>
                      <TableCell className="max-w-xs truncate pr-4 font-mono text-[11px] text-muted-foreground">{e.details ? JSON.stringify(e.details) : ""}</TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </div>
          )}
        </Panel>
      )}
    </>
  );
}
