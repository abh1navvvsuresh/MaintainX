"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { Suspense } from "react";

import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { NAVIGATION, type NavItem } from "@/lib/navigation";
import { cn } from "@/lib/utils";

export function BrandMark({ collapsed = false }: { collapsed?: boolean }) {
  return (
    <Link href="/dashboard" className="flex items-center gap-2.5 outline-none">
      <span className="relative flex size-7 shrink-0 items-center justify-center rounded-md border border-primary/40 bg-primary/10">
        <svg viewBox="0 0 24 24" className="size-4 text-primary" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
          <path d="M3 13h4l2-6 4 12 2-6h6" />
        </svg>
      </span>
      {!collapsed && (
        <span className="text-[13px] font-semibold tracking-[0.14em] text-foreground">
          MAINTAINX <span className="text-primary">AI</span>
        </span>
      )}
    </Link>
  );
}

function NavLink({
  item,
  active,
  collapsed,
  onNavigate,
}: {
  item: NavItem;
  active: boolean;
  collapsed: boolean;
  onNavigate?: () => void;
}) {
  const link = (
    <Link
      href={item.href}
      onClick={onNavigate}
      aria-current={active ? "page" : undefined}
      className={cn(
        "group relative flex h-8 items-center gap-2.5 rounded-md px-2 text-[13px] outline-none transition-colors",
        "focus-visible:ring-2 focus-visible:ring-ring/60",
        active
          ? "bg-sidebar-accent text-sidebar-accent-foreground"
          : "text-sidebar-foreground/75 hover:bg-sidebar-accent/60 hover:text-sidebar-accent-foreground",
        collapsed && "justify-center px-0",
      )}
    >
      {active && <span className="absolute inset-y-1.5 left-0 w-0.5 rounded-full bg-primary" />}
      <item.icon className={cn("size-4 shrink-0", active ? "text-primary" : "opacity-80")} />
      {!collapsed && <span className="truncate">{item.title}</span>}
    </Link>
  );
  if (!collapsed) return link;
  return (
    <Tooltip>
      <TooltipTrigger asChild>{link}</TooltipTrigger>
      <TooltipContent side="right">{item.title}</TooltipContent>
    </Tooltip>
  );
}

function NavSections({ collapsed, onNavigate }: { collapsed: boolean; onNavigate?: () => void }) {
  const pathname = usePathname();
  return <NavList pathname={pathname} collapsed={collapsed} onNavigate={onNavigate} />;
}

function NavList({
  pathname,
  collapsed,
  onNavigate,
}: {
  pathname: string | null;
  collapsed: boolean;
  onNavigate?: () => void;
}) {
  // Machine detail pages live under Fleet Overview.
  const current = pathname?.startsWith("/machines") ? "/fleet" : pathname;
  return (
    <nav className="flex flex-col gap-5 px-2 py-3" aria-label="Primary">
      {NAVIGATION.map((section) => (
        <div key={section.title}>
          {!collapsed && (
            <p className="mb-1.5 px-2 text-[10.5px] font-medium uppercase tracking-[0.12em] text-sidebar-foreground/40">
              {section.title}
            </p>
          )}
          <div className="flex flex-col gap-0.5">
            {section.items.map((item) => (
              <NavLink
                key={item.href}
                item={item}
                collapsed={collapsed}
                onNavigate={onNavigate}
                active={current === item.href || !!current?.startsWith(`${item.href}/`)}
              />
            ))}
          </div>
        </div>
      ))}
    </nav>
  );
}

export function SidebarContent({
  collapsed = false,
  onNavigate,
}: {
  collapsed?: boolean;
  onNavigate?: () => void;
}) {
  return (
    <div className="flex h-full flex-col bg-sidebar text-sidebar-foreground">
      <div className={cn("flex h-14 shrink-0 items-center border-b border-sidebar-border px-4", collapsed && "justify-center px-0")}>
        <BrandMark collapsed={collapsed} />
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto [scrollbar-width:thin]">
        {/* usePathname suspends while Next.js prerenders routes with dynamic params. */}
        <Suspense fallback={<NavList pathname={null} collapsed={collapsed} />}>
          <NavSections collapsed={collapsed} onNavigate={onNavigate} />
        </Suspense>
      </div>
      {!collapsed && (
        <div className="shrink-0 border-t border-sidebar-border px-4 py-3 text-[11px] leading-relaxed text-sidebar-foreground/45">
          Demo environment · equipment data is simulated or replayed from public benchmarks
        </div>
      )}
    </div>
  );
}
