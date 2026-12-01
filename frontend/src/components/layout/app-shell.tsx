"use client";

import { useRouter } from "next/navigation";
import { type ReactNode, useEffect } from "react";

import { ErrorState } from "@/components/common/states";
import { CommandPalette } from "@/components/layout/command-palette";
import { SidebarContent } from "@/components/layout/sidebar";
import { Topbar } from "@/components/layout/topbar";
import { Sheet, SheetContent, SheetDescription, SheetTitle } from "@/components/ui/sheet";
import { useCurrentUser } from "@/hooks/use-auth";
import { ApiError } from "@/lib/api";
import { cn } from "@/lib/utils";
import { useUiStore } from "@/stores/ui";

function FullScreenMessage({ children }: { children: ReactNode }) {
  return <div className="flex min-h-screen items-center justify-center">{children}</div>;
}

/** Authenticated application frame: sidebar, top bar and the routed page. */
export function AppShell({ children }: { children: ReactNode }) {
  const router = useRouter();
  const { data: user, error, isPending, refetch } = useCurrentUser();
  const { sidebarCollapsed, mobileNavOpen, setMobileNavOpen } = useUiStore();
  const unauthenticated = error instanceof ApiError && error.status === 401;

  useEffect(() => {
    if (unauthenticated) router.replace("/login");
  }, [unauthenticated, router]);

  if (error && !unauthenticated) {
    return (
      <FullScreenMessage>
        <ErrorState error={error} onRetry={() => refetch()} />
      </FullScreenMessage>
    );
  }

  // The routed page always stays in the tree (Next.js prerenders and prefetches it);
  // until the session is confirmed it sits behind an opaque cover. The API enforces
  // access on every request, so nothing is exposed while the check is in flight.
  const checking = isPending || unauthenticated || !user;

  return (
    <div className="flex min-h-screen">
      {checking && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-background">
          <div className="flex items-center gap-3 text-sm text-muted-foreground">
            <span className="size-4 animate-spin rounded-full border-2 border-primary/30 border-t-primary" />
            {unauthenticated ? "Redirecting to sign in…" : "Loading workspace…"}
          </div>
        </div>
      )}
      <aside
        className={cn(
          "sticky top-0 hidden h-screen shrink-0 border-r border-sidebar-border transition-[width] duration-200 lg:block",
          sidebarCollapsed ? "w-14" : "w-60",
        )}
      >
        <SidebarContent collapsed={sidebarCollapsed} />
      </aside>

      <Sheet open={mobileNavOpen} onOpenChange={setMobileNavOpen}>
        <SheetContent side="left" className="w-64 gap-0 border-sidebar-border p-0" showCloseButton={false}>
          <SheetTitle className="sr-only">Navigation</SheetTitle>
          <SheetDescription className="sr-only">Primary navigation</SheetDescription>
          <SidebarContent onNavigate={() => setMobileNavOpen(false)} />
        </SheetContent>
      </Sheet>

      <div className="flex min-w-0 flex-1 flex-col">
        {user ? <Topbar user={user} /> : <div className="h-14 shrink-0 border-b border-border" />}
        <main className="mx-auto w-full max-w-[1600px] flex-1 space-y-5 px-4 py-5 md:px-6">{children}</main>
      </div>
      <CommandPalette />
    </div>
  );
}
