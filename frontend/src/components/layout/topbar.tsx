"use client";

import { useQuery } from "@tanstack/react-query";
import { Bell, ChevronRight, LogOut, Menu, PanelLeft, Search } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { Suspense } from "react";

import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { useLogout } from "@/hooks/use-auth";
import { api } from "@/lib/api";
import { ROLE_LABELS } from "@/lib/format";
import { findNavItem } from "@/lib/navigation";
import { useUiStore } from "@/stores/ui";
import type { User } from "@/types/api";

function Breadcrumbs() {
  const pathname = usePathname();
  const crumbs: { label: string; href?: string }[] = [];
  if (pathname.startsWith("/machines/")) {
    crumbs.push({ label: "Overview" }, { label: "Fleet Overview", href: "/fleet" });
    crumbs.push({ label: decodeURIComponent(pathname.split("/")[2] ?? "").toUpperCase() });
  } else {
    const match = findNavItem(pathname);
    if (match) crumbs.push({ label: match.section.title }, { label: match.item.title });
  }
  return (
    <nav aria-label="Breadcrumb" className="hidden min-w-0 items-center gap-1.5 text-[13px] md:flex">
      {crumbs.map((crumb, index) => {
        const last = index === crumbs.length - 1;
        return (
          <span key={crumb.label} className="flex min-w-0 items-center gap-1.5">
            {index > 0 && <ChevronRight className="size-3.5 shrink-0 text-muted-foreground/50" />}
            {crumb.href ? (
              <Link href={crumb.href} className="truncate text-muted-foreground hover:text-foreground">
                {crumb.label}
              </Link>
            ) : (
              <span className={last ? "truncate font-medium text-foreground" : "truncate text-muted-foreground"}>
                {crumb.label}
              </span>
            )}
          </span>
        );
      })}
    </nav>
  );
}

function Notifications() {
  // Shares the dashboard query, so the badge is the real open-alert count.
  const { data } = useQuery({
    queryKey: ["dashboard", "summary", 30],
    queryFn: ({ signal }) => api.dashboardSummary(30, signal),
  });
  const alerts = data?.active_alerts ?? 0;
  const overdue = data?.overdue_maintenance ?? 0;
  const total = alerts + overdue;
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="ghost" size="icon" className="relative" aria-label={`Notifications (${total})`}>
          <Bell />
          {total > 0 && (
            <span className="absolute right-1 top-1 flex min-w-3.5 items-center justify-center rounded-full bg-status-warning px-1 text-[9px] font-semibold leading-3.5 text-black">
              {total}
            </span>
          )}
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-72">
        <DropdownMenuLabel>Notifications</DropdownMenuLabel>
        <DropdownMenuSeparator />
        <div className="space-y-2 px-2 py-1.5 text-[13px]">
          <p className="flex justify-between">
            <span className="text-muted-foreground">Active alerts</span>
            <span className="tabular font-medium">{alerts}</span>
          </p>
          <p className="flex justify-between">
            <span className="text-muted-foreground">Machines overdue for service</span>
            <span className="tabular font-medium">{overdue}</span>
          </p>
          <p className="flex gap-3 pt-1 text-xs">
            <Link href="/alerts" className="text-primary hover:underline">Alert Inbox</Link>
            <Link href="/agents" className="text-primary hover:underline">Investigations</Link>
          </p>
        </div>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

function UserMenu({ user }: { user: User }) {
  const logout = useLogout();
  const initials = user.full_name
    .split(" ")
    .map((part) => part[0])
    .slice(0, 2)
    .join("");
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <button className="flex items-center gap-2 rounded-md py-1 pl-1 pr-2 outline-none hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring/60">
          <Avatar className="size-7">
            <AvatarFallback className="bg-primary/15 text-[11px] font-semibold text-primary">{initials}</AvatarFallback>
          </Avatar>
          <span className="hidden text-left leading-tight lg:block">
            <span className="block text-[13px] font-medium">{user.full_name}</span>
            <span className="block text-[11px] text-muted-foreground">{ROLE_LABELS[user.role]}</span>
          </span>
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-60">
        <DropdownMenuLabel className="font-normal">
          <span className="block text-sm font-medium text-foreground">{user.full_name}</span>
          <span className="block truncate text-xs text-muted-foreground">{user.email}</span>
          <span className="mt-1 block text-xs text-muted-foreground">{user.organization_name}</span>
        </DropdownMenuLabel>
        <DropdownMenuSeparator />
        <DropdownMenuItem onSelect={() => logout.mutate()} disabled={logout.isPending}>
          <LogOut /> Sign out
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

export function Topbar({ user }: { user: User }) {
  const { toggleSidebar, setMobileNavOpen, setCommandOpen } = useUiStore();
  return (
    <header className="sticky top-0 z-30 flex h-14 shrink-0 items-center gap-3 border-b border-border bg-background/80 px-4 backdrop-blur-md">
      <Button variant="ghost" size="icon" className="lg:hidden" onClick={() => setMobileNavOpen(true)} aria-label="Open navigation">
        <Menu />
      </Button>
      <Button variant="ghost" size="icon" className="hidden lg:inline-flex" onClick={toggleSidebar} aria-label="Toggle sidebar">
        <PanelLeft />
      </Button>
      <Suspense fallback={null}>
        <Breadcrumbs />
      </Suspense>
      <div className="ml-auto flex items-center gap-1.5">
        <button
          onClick={() => setCommandOpen(true)}
          className="flex h-8 w-9 items-center justify-center gap-2 rounded-md border border-border bg-muted/40 text-[13px] text-muted-foreground outline-none transition-colors hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring/60 sm:w-64 sm:justify-start sm:px-2.5"
          aria-label="Search machines and pages"
        >
          <Search className="size-3.5" />
          <span className="hidden sm:inline">Search machines, pages…</span>
          <kbd className="ml-auto hidden rounded border border-border bg-background px-1.5 font-mono text-[10px] sm:inline">Ctrl K</kbd>
        </button>
        <Notifications />
        <UserMenu user={user} />
      </div>
    </header>
  );
}
